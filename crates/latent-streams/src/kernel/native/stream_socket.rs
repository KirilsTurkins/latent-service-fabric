//! Original context loan over the one protected factory file. No socket FD.
//! The affine Scope/Request/IoLease stays in this physical transport owner.
use super::{
    interests::{Interests, Wakeups},
    stream_exchange::{Bank, Failure, Payload},
    stream_protocol as p,
};
use crate::{error, StreamError, StreamErrorCode};
use latent_capabilities::broker::network::nonblocking::{Events, Interest as PollInterest};
use latent_capabilities::broker::pools::{ProviderMetadata, StreamKernelOwnership};
use std::{
    future::{poll_fn, Future},
    io,
    net::SocketAddr,
    sync::{Arc, Mutex},
    task::Poll,
    time::Instant,
};
use tokio::io::Interest;

struct State {
    original: StreamKernelOwnership,
    identity: Option<p::Identity>,
    sequence: u64,
    phase: p::SocketPhase,
    purpose: p::Purpose,
    uncertain: bool,
}
pub(crate) struct Socket {
    state: Mutex<State>,
    interests: Interests,
    changed: Wakeups,
    family: p::Family,
    peer: SocketAddr,
    scope: p::Scope,
    expiry: u64,
    deadline: Instant,
    bank: Arc<Bank>,
    _metadata: ProviderMetadata,
}
// Derive the operation's absolute expiry from the original clock pair.
// A delayed dispatch cannot restart its timeout or extend the socket lease.
fn operation_expiry(
    expiry: u64,
    original: Instant,
    operation: Option<Instant>,
) -> Result<u64, StreamError> {
    let Some(earlier) = operation.filter(|deadline| *deadline < original) else {
        return Ok(expiry);
    };
    u64::try_from(original.duration_since(earlier).as_nanos())
        .ok()
        .and_then(|delta| expiry.checked_sub(delta))
        .filter(|value| *value != 0)
        .ok_or_else(|| error(StreamErrorCode::Timeout))
}

fn uncertain() -> StreamError {
    error(StreamErrorCode::Uncertain).uncertain(true)
}
fn failure(response: &p::Response, code: StreamErrorCode) -> StreamError {
    if matches!(
        code,
        StreamErrorCode::ConnectFailed | StreamErrorCode::IoFailed
    ) && response.status == p::Status::Failed
        && !response.may_have_applied
        && response.count == 0
        && i32::try_from(response.errno) == Ok(rustix::io::Errno::TIMEDOUT.raw_os_error())
    {
        return error(StreamErrorCode::Timeout);
    }
    let mut result = error(code).uncertain(response.may_have_applied);
    result.accepted_prefix_bytes = response.count;
    result
}
fn boundary(state: &mut State, _fault: Failure) -> StreamError {
    state.uncertain = true;
    uncertain() // Original private errno/framing text never becomes a public proof.
}
impl Socket {
    pub fn prepare(
        bank: Arc<Bank>,
        original: StreamKernelOwnership,
        peer: SocketAddr,
        deadline: Instant,
    ) -> Result<Arc<Self>, StreamError> {
        Self::prepare_for(
            bank,
            original,
            peer,
            deadline,
            p::Purpose::Tcp,
            u64::from(crate::connection::TCP_SOCKET_BUFFER_ALLOWANCE),
        )
    }
    pub fn prepare_dns(
        bank: Arc<Bank>,
        original: StreamKernelOwnership,
        peer: SocketAddr,
        deadline: Instant,
    ) -> Result<Arc<Self>, StreamError> {
        Self::prepare_for(
            bank,
            original,
            peer,
            deadline,
            p::Purpose::DnsUdp,
            64 * 1024,
        )
    }
    fn prepare_for(
        bank: Arc<Bank>,
        original: StreamKernelOwnership,
        peer: SocketAddr,
        deadline: Instant,
        purpose: p::Purpose,
        bytes: u64,
    ) -> Result<Arc<Self>, StreamError> {
        original.checkpoint()?;
        if original.maximum_bytes() != bytes {
            return Err(error(StreamErrorCode::Denied));
        }
        let family = if peer.is_ipv4() {
            p::Family::Ipv4
        } else {
            p::Family::Ipv6
        };
        let scope = p::Scope(*original.kernel_binding_words());
        // Bootstrap READY has completed; each original operation has its OWN
        // immutable monotonic deadline. No bootstrap timeout is renewed here.
        let now = rustix::time::clock_gettime(rustix::time::ClockId::Monotonic);
        let deadline = original.deadline().min(deadline);
        let remaining = deadline
            .checked_duration_since(Instant::now())
            .ok_or_else(|| error(StreamErrorCode::Timeout))?;
        let base = u64::try_from(now.tv_sec)
            .ok()
            .and_then(|v| v.checked_mul(1_000_000_000))
            .and_then(|v| v.checked_add(u64::try_from(now.tv_nsec).ok()?))
            .ok_or_else(|| error(StreamErrorCode::InvalidState))?;
        let expiry = u64::try_from(remaining.as_nanos())
            .ok()
            .and_then(|v| base.checked_add(v))
            .ok_or_else(|| error(StreamErrorCode::InvalidState))?;
        let metadata = bank.reserve_metadata(crate::connection_registry::arc_bytes::<Self>())?;
        Ok(Arc::new(Self {
            state: Mutex::new(State {
                original,
                identity: None,
                sequence: 1,
                phase: p::SocketPhase::Fresh,
                purpose,
                uncertain: false,
            }),
            interests: Interests::default(),
            changed: Wakeups::default(),
            family,
            peer,
            scope,
            expiry,
            deadline,
            bank,
            _metadata: metadata,
        }))
    }
    fn query(
        &self,
        state: &mut State,
        operation: p::Operation,
        payload: Payload<'_>,
        address: [u8; 16],
        port: u32,
        interest: u32,
        deadline: Option<Instant>,
    ) -> Result<Option<p::Response>, StreamError> {
        let cleanup = matches!(operation, p::Operation::Close | p::Operation::Retired);
        if state.uncertain && !cleanup {
            return Err(uncertain());
        }
        if !state.phase.allows(operation) {
            return Err(error(StreamErrorCode::InvalidState));
        }
        if !cleanup {
            state.original.checkpoint()?;
        }
        let identity = state
            .identity
            .ok_or_else(|| error(StreamErrorCode::InvalidState))?;
        let sequence = state.sequence.checked_add(1).ok_or_else(uncertain)?;
        let length = match &payload {
            Payload::Read(output) => output.len(),
            Payload::Write(input) => input.len(),
            Payload::None => 0,
        };
        let request = p::Request {
            operation,
            family: self.family,
            identity,
            sequence,
            expiry_nanos: operation_expiry(self.expiry, self.deadline, deadline)?,
            scope: &self.scope,
            payload_bytes: u32::try_from(length)
                .map_err(|_| error(StreamErrorCode::InvalidInput))?,
            address,
            port,
            purpose: if operation == p::Operation::DnsTcpFallback {
                p::Purpose::DnsTcp
            } else {
                state.purpose
            },
            interest,
        };
        match self.bank.exchange(&request, payload) {
            Ok(Some(response)) => {
                state.sequence = sequence;
                state.phase.observe(operation, &response);
                Ok(Some(response))
            }
            Ok(None) => Ok(None), // Never entered; same sequence may wait.
            Err(fault) => Err(boundary(state, fault)),
        }
    }
    pub fn connect_step(&self, peer: SocketAddr) -> Result<bool, StreamError> {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if peer != self.peer
            || state.phase.closing()
            || state.phase == p::SocketPhase::Failed
            || state.uncertain
        {
            return Err(uncertain());
        }
        state.original.checkpoint()?;
        if state.identity.is_none() {
            // The caller has already attached this SAME Arc to its original
            // SocketOwner before possible birth; cancellation cannot refund it.
            state.original.confirm();
            let result = self
                .bank
                .create(self.family, &self.scope, self.expiry, state.purpose);
            match result {
                Ok(Some(response)) => {
                    if response.identity.slot < 4 {
                        state.identity = Some(response.identity);
                    }
                    if response.status != p::Status::Complete {
                        state.phase = p::SocketPhase::Failed;
                        return Err(failure(&response, StreamErrorCode::ConnectFailed));
                    }
                }
                Ok(None) => return Ok(false),
                Err(fault) => return Err(boundary(&mut state, fault)),
            }
        }
        if state.phase == p::SocketPhase::Connected {
            return Ok(true);
        }
        // CONNECT is issued exactly once; later polls inspect the SAME attempt.
        let first = state.phase == p::SocketPhase::Fresh;
        let mut address = [0; 16];
        if first {
            match peer.ip() {
                std::net::IpAddr::V4(ip) => address[..4].copy_from_slice(&ip.octets()),
                std::net::IpAddr::V6(ip) => address.copy_from_slice(&ip.octets()),
            }
        }
        let operation = if first {
            p::Operation::Connect
        } else {
            p::Operation::FinishConnect
        };
        let Some(response) = self.query(
            &mut state,
            operation,
            Payload::None,
            address,
            if first { u32::from(peer.port()) } else { 0 },
            0,
            None,
        )?
        else {
            return Ok(false);
        };
        match response.status {
            p::Status::Complete => Ok(true),
            p::Status::Pending => Ok(false),
            _ => Err(failure(&response, StreamErrorCode::ConnectFailed)),
        }
    }
    pub async fn connect(&self, peer: SocketAddr) -> Result<(), StreamError> {
        let _waiting = self.interests.subscribe(Interest::WRITABLE)?;
        let changed = self.changed.for_interest(Interest::WRITABLE);
        let notified = changed.notified();
        tokio::pin!(notified);
        notified.as_mut().enable();
        // No new timer/task: the original accepted IoCall's existing bounded
        // wait_current authority wake polls this SAME future during dialing.
        // Once registered, the one provider maintenance turn also drives READY.
        poll_fn(|cx| {
            match self.connect_step(peer) {
                Ok(true) => return Poll::Ready(Ok(())),
                Err(fault) => return Poll::Ready(Err(fault)),
                Ok(false) => {}
            }
            if notified.as_mut().poll(cx).is_ready() {
                notified.set(changed.notified());
                notified.as_mut().enable();
                cx.waker().wake_by_ref();
            }
            Poll::Pending
        })
        .await
    }
    /// One same-server transition in the SAME prepaid DNS context. The kernel
    /// keeps the original UDP physical tail paid while allocating TCP. The
    /// existing fixed-context allocator must refuse if that overlap cannot fit.
    pub fn dns_tcp_fallback(&self) -> Result<bool, StreamError> {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if state.purpose != p::Purpose::DnsUdp {
            return Err(error(StreamErrorCode::InvalidState));
        }
        let Some(response) = self.query(
            &mut state,
            p::Operation::DnsTcpFallback,
            Payload::None,
            [0; 16],
            0,
            0,
            None,
        )?
        else {
            return Ok(false);
        };
        if response.status != p::Status::Complete {
            // A failed constructor may still have born physical objects. Do
            // not resume UDP, retry TCP birth, refund or lose original custody.
            state.uncertain = true;
            return Err(failure(&response, StreamErrorCode::Uncertain));
        }
        state.purpose = p::Purpose::DnsTcp;
        Ok(true)
    }
    pub fn physically_retired(&self) -> bool {
        self.state
            .lock()
            .map(|state| state.phase == p::SocketPhase::Retired)
            .unwrap_or(false)
    }
    pub fn try_read(
        &self,
        output: &mut [u8],
        deadline: Option<Instant>,
    ) -> Result<Option<usize>, StreamError> {
        self.read_step(output, deadline, false)
    }

    pub fn read_now(
        &self,
        output: &mut [u8],
        deadline: Instant,
    ) -> Result<Option<usize>, StreamError> {
        self.read_step(output, Some(deadline), true)
    }

    fn operation_lock(
        &self,
        immediate: bool,
    ) -> Result<std::sync::MutexGuard<'_, State>, StreamError> {
        if immediate {
            self.state.try_lock().map_err(crate::snapshot_lock_error)
        } else {
            Ok(self
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner))
        }
    }

    fn read_step(
        &self,
        output: &mut [u8],
        deadline: Option<Instant>,
        immediate: bool,
    ) -> Result<Option<usize>, StreamError> {
        if output.is_empty() {
            return Ok(Some(0));
        }
        let maximum = output
            .len()
            .min(latent_capabilities::broker::network::MAXIMUM_CHUNK_BYTES);
        let output = &mut output[..maximum]; // Same caller buffer; no copy/allocation.
        let mut state = self.operation_lock(immediate)?;
        let Some(response) = self.query(
            &mut state,
            p::Operation::Read,
            Payload::Read(output),
            [0; 16],
            0,
            0,
            deadline,
        )?
        else {
            if immediate {
                return Err(error(StreamErrorCode::Exhausted));
            }
            return Ok(None);
        };
        match response.status {
            p::Status::Complete => Ok(Some(response.count as usize)),
            p::Status::Eof => Ok(Some(0)),
            p::Status::Pending => Ok(None),
            p::Status::Failed => Err(failure(&response, StreamErrorCode::IoFailed)),
        }
    }
    pub fn try_write(
        &self,
        input: &[u8],
        deadline: Option<Instant>,
    ) -> Result<Option<usize>, StreamError> {
        self.write_step(input, deadline, false)
    }

    pub fn write_now(&self, input: &[u8], deadline: Instant) -> Result<Option<usize>, StreamError> {
        self.write_step(input, Some(deadline), true)
    }

    fn write_step(
        &self,
        input: &[u8],
        deadline: Option<Instant>,
        immediate: bool,
    ) -> Result<Option<usize>, StreamError> {
        if input.is_empty() {
            return Ok(Some(0));
        }
        let input = &input[..input
            .len()
            .min(latent_capabilities::broker::network::MAXIMUM_CHUNK_BYTES)];
        let mut state = self.operation_lock(immediate)?;
        let Some(response) = self.query(
            &mut state,
            p::Operation::Write,
            Payload::Write(input),
            [0; 16],
            0,
            0,
            deadline,
        )?
        else {
            if immediate {
                return Err(error(StreamErrorCode::Exhausted));
            }
            return Ok(None);
        };
        match response.status {
            p::Status::Complete => Ok(Some(response.count as usize)),
            p::Status::Pending if !response.may_have_applied => Ok(None),
            p::Status::Pending => {
                state.uncertain = true;
                Err(failure(&response, StreamErrorCode::Uncertain))
            }
            _ => Err(failure(&response, StreamErrorCode::IoFailed)),
        }
    }
    pub fn shutdown_send(&self, deadline: Instant) -> Result<Option<()>, StreamError> {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let Some(response) = self.query(
            &mut state,
            p::Operation::ShutdownSend,
            Payload::None,
            [0; 16],
            0,
            0,
            Some(deadline),
        )?
        else {
            return Ok(None); // Original bank busy; no syscall/sequence consumed.
        };
        if response.status != p::Status::Complete {
            return Err(failure(&response, StreamErrorCode::IoFailed));
        }
        Ok(Some(()))
    }
    pub fn ready_now(&self, interest: Interest) -> Result<Option<u32>, StreamError> {
        self.readiness(interest, true)
    }

    fn readiness(&self, interest: Interest, immediate: bool) -> Result<Option<u32>, StreamError> {
        let bits = u32::from(interest.is_readable()) | (u32::from(interest.is_writable()) << 1);
        self.sample(bits, immediate, None)
    }

    pub fn poll_now(
        &self,
        interest: PollInterest,
        deadline: Instant,
    ) -> Result<Events, StreamError> {
        let mask = p::EXACT_POLL
            | u32::from(interest.readable)
            | (u32::from(interest.writable) << 1)
            | (u32::from(interest.priority) << 2);
        let bits = self.sample(mask, true, Some(deadline))?.unwrap_or_default();
        Ok(Events {
            readable: bits & 1 != 0,
            writable: bits & 2 != 0,
            priority: bits & 4 != 0,
            hangup: bits & 8 != 0,
            error: bits & 16 != 0,
            connect_complete: false,
        })
    }

    fn sample(
        &self,
        bits: u32,
        immediate: bool,
        deadline: Option<Instant>,
    ) -> Result<Option<u32>, StreamError> {
        let mut state = self.operation_lock(immediate)?;
        let Some(response) = self.query(
            &mut state,
            p::Operation::Ready,
            Payload::None,
            [0; 16],
            0,
            bits,
            deadline,
        )?
        else {
            // No exchange ran. Only an authenticated Pending response
            // establishes an empty sample. A waiter may try again later.
            if immediate {
                return Err(error(StreamErrorCode::Exhausted));
            }
            return Ok(None);
        };
        match response.status {
            p::Status::Complete => Ok(Some(response.ready)),
            p::Status::Pending => Ok(None),
            _ => Err(failure(&response, StreamErrorCode::IoFailed)),
        }
    }
    pub async fn ready(&self, interest: Interest) -> io::Result<u32> {
        let _waiting = self
            .interests
            .subscribe(interest)
            .map_err(|_| io::ErrorKind::Other)?;
        let changed = self.changed.for_interest(interest);
        let notified = changed.notified();
        tokio::pin!(notified);
        notified.as_mut().enable();
        poll_fn(|cx| {
            match self.readiness(interest, false) {
                Ok(Some(bits)) => return Poll::Ready(Ok(bits)),
                Err(_) => return Poll::Ready(Err(io::ErrorKind::Other.into())),
                Ok(None) => {}
            }
            if notified.as_mut().poll(cx).is_ready() {
                notified.set(changed.notified());
                notified.as_mut().enable();
                cx.waker().wake_by_ref();
            }
            Poll::Pending
        })
        .await
    }
    pub fn retire_step(&self) -> bool {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let closing = state.phase.closing();
        state.phase.begin_close();
        let retired = self.retire_locked(&mut state);
        drop(state);
        // A pending physical release must not delay cancellation of local
        // waiters. Never call an external waker while holding the state lock.
        if !closing {
            self.changed.close();
        }
        retired
    }

    fn retire_locked(&self, state: &mut State) -> bool {
        if state.phase == p::SocketPhase::Retired {
            return true;
        }
        if state.identity.is_none() {
            if state.uncertain {
                return false;
            } // Unknown birth is not never-born.
            state.phase = p::SocketPhase::Retired;
            return true;
        } // Never born.
        if state.phase == p::SocketPhase::Closing {
            match self.query(
                state,
                p::Operation::Close,
                Payload::None,
                [0; 16],
                0,
                0,
                None,
            ) {
                Ok(Some(response)) if response.status == p::Status::Complete => {}
                _ => return false,
            }
        }
        matches!(self.query(
            state,
            p::Operation::Retired,
            Payload::None,
            [0; 16],
            0,
            0,
            None,
        ), Ok(Some(response)) if response.status == p::Status::Complete)
    }
    pub fn maintenance(&self) {
        let closing = {
            let state = self
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            state.phase.closing()
        };
        if closing {
            self.retire_step();
        } else if let Some(interest) = self.interests.current() {
            match self.readiness(interest, false) {
                Ok(Some(bits)) => self.changed.signal(bits),
                Ok(None) => {}
                Err(_) => self.changed.close(),
            }
        }
    }
}

#[test]
fn elapsed_operation_keeps_partial_or_uncertain_results_distinct() {
    let mut reply = p::Response {
        identity: p::Identity {
            slot: 0,
            generation: 1,
            lease: 1,
        },
        status: p::Status::Failed,
        errno: u32::try_from(rustix::io::Errno::TIMEDOUT.raw_os_error()).unwrap(),
        count: 0,
        ready: 0,
        may_have_applied: false,
    };
    for code in [StreamErrorCode::IoFailed, StreamErrorCode::ConnectFailed] {
        assert_eq!(failure(&reply, code), error(StreamErrorCode::Timeout));
    }
    let code = StreamErrorCode::Uncertain;
    assert_eq!(failure(&reply, code), error(code));
    let code = StreamErrorCode::IoFailed;
    reply.may_have_applied = true;
    assert_eq!(failure(&reply, code), error(code).uncertain(true));
    reply.count = 3;
    let partial = failure(&reply, code);
    assert_eq!(partial.code, code);
    assert_eq!(partial.accepted_prefix_bytes, 3);
    assert!(partial.may_have_applied);
}

#[test]
fn operation_expiry_uses_the_original_clock_pair() {
    let start = Instant::now();
    let lease = start + std::time::Duration::from_secs(3);
    let earlier = start + std::time::Duration::from_secs(1);
    let later = start + std::time::Duration::from_secs(4);
    let expiry = 5_000_000_000;
    assert_eq!(
        operation_expiry(expiry, lease, Some(earlier)),
        Ok(3_000_000_000)
    );
    assert_eq!(operation_expiry(expiry, lease, Some(later)), Ok(expiry));
    assert_eq!(operation_expiry(expiry, lease, None), Ok(expiry));
    assert_eq!(
        operation_expiry(1, lease, Some(earlier)),
        Err(error(StreamErrorCode::Timeout))
    );
}
