//! Socket ownership is affine even when its readiness handle is shared. The
//! pool connection survives every pending Arc<TcpStream> and is never parked.
pub(crate) mod attempt;
pub(crate) mod named_ipv4;
pub(crate) mod observation;

use crate::{
    connection_registry::{ConnectionOwner, RetirementCustody},
    error,
    provider::Inner,
    StreamError, StreamErrorCode, StreamResolution, StreamUsage,
};
use latent_capabilities::broker::{
    io::{
        stream_chunk_owner_allocation_bytes, IoCall, IoFuture, IoInputChunk, IoOutputChunk,
        IoTransfer, IoTransferBuffer, IoTransferOptions,
    },
    network::{
        OutboundStream, SharedStreamScope, StreamInterest, StreamObservation, StreamOperation,
        StreamReadResult, StreamReadiness, StreamScope, StreamShutdown, StreamState,
        StreamWriteResult, MAXIMUM_CHUNK_BYTES, STREAM_CAPABILITY,
    },
    pools::{
        ConnectionReservation, PoolAdmission, PoolCall, PooledConnection, ProviderClient,
        ProviderMetadata, StreamKernelOwnership,
    },
    AuditProviderOutcome, CapabilityAuditDurability, CapabilityCallCost, CapabilityRequestDigest,
    CapabilityStreamBudget, ProviderCall,
};
use latent_core::{budget::HostMemoryReservation, BudgetDimension};
use latent_network::{canonical, NetworkError};
use latent_policy::capability::{ResourceTarget, StreamEndpoint};
use std::{
    future::Future,
    net::SocketAddr,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    time::{Duration, Instant},
};
use tokio::{io::Interest, net::TcpSocket, sync::Notify};

pub(crate) const TCP_SOCKET_BUFFER_ALLOWANCE: u32 = 96 * 1024;

fn checked_socket_buffers(socket: &socket2::SockRef<'_>) -> Result<(), StreamError> {
    let send = socket
        .send_buffer_size()
        .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    let receive = socket
        .recv_buffer_size()
        .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    if send
        .checked_add(receive)
        .is_none_or(|total| total > TCP_SOCKET_BUFFER_ALLOWANCE as usize)
    {
        return Err(error(StreamErrorCode::Exhausted));
    }
    Ok(())
}

// One accepted readiness/DNS/connect future stays owned by the original IoCall.
// Only its pinned authority is inspected periodically; network work is never
// restarted or replayed when a policy or provider publication changes.
async fn wait_current<F: Future>(
    call: &IoCall,
    deadline: Instant,
    future: F,
) -> Result<F::Output, latent_core::PlatformError> {
    let deadline = deadline.min(call.deadline());
    call.wait_for(tokio::time::timeout_at(deadline.into(), async {
        tokio::pin!(future);
        loop {
            current_until(|| call.recheck_authority(), deadline).await?;
            tokio::select! {
                biased;
                result = &mut future => {
                    current_until(|| call.recheck_authority(), deadline).await?;
                    return Ok(result);
                }
                () = tokio::time::sleep(Duration::from_millis(10)) => {}
            }
        }
    }))
    .await?
    .map_err(|_| expired())?
}

async fn current_until(
    mut inspect: impl FnMut() -> Result<(), latent_core::PlatformError>,
    deadline: Instant,
) -> Result<(), latent_core::PlatformError> {
    loop {
        if Instant::now() >= deadline {
            return Err(expired());
        }
        match inspect() {
            Err(failure)
                if latent_capabilities::broker::is_authority_bookkeeping_busy(&failure) =>
            {
                // Inspect only the same accepted authority. The original
                // future, transfer, socket and deadline remain unchanged.
                tokio::time::sleep_until(
                    deadline
                        .min(Instant::now() + Duration::from_millis(10))
                        .into(),
                )
                .await;
            }
            result => return result,
        }
    }
}

// Preserve the distinction between an occupied policy lock and a terminal grant error.
fn authority_current(result: Result<(), latent_core::PlatformError>) -> Result<bool, StreamError> {
    match result {
        Ok(()) => Ok(true),
        Err(fault) if latent_capabilities::broker::is_authority_bookkeeping_busy(&fault) => {
            Ok(false)
        }
        Err(fault) => Err(fault.into()),
    }
}

async fn recheck_provider(call: &mut ProviderCall) -> Result<(), latent_core::PlatformError> {
    let deadline = call.deadline();
    current_until(|| call.recheck_authority(), deadline).await
}

async fn recheck_io(call: &IoCall, deadline: Instant) -> Result<(), latent_core::PlatformError> {
    call.wait_for(current_until(
        || call.recheck_authority(),
        deadline.min(call.deadline()),
    ))
    .await?
}

fn expired() -> latent_core::PlatformError {
    latent_core::PlatformError {
        code: latent_core::PlatformErrorCode::DeadlineExceeded,
        message: "outbound-stream-deadline".into(),
        retryable: false,
        details: Vec::new(),
    }
}

pub(crate) struct Socket {
    stream: Option<Arc<crate::transport::Transport>>,
    _tls_native: Option<HostMemoryReservation>,
    _tls_metadata: Option<ProviderMetadata>,
    _native: Option<SocketMemory>,
    _metadata: Option<ProviderMetadata>,
    _dns_native: Option<SocketMemory>,
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    _dns_transport: Option<Arc<crate::kernel::native::StreamSocket>>,
    _dns_metadata: Option<ProviderMetadata>,
    kernel_mode: crate::kernel::Mode,
    // Fixed internal selection, never serialized or supplied by the caller.
    protected_selected: bool,
    _kernel_scope: SharedStreamScope,
    // Only the original pool's explicit quarantine may retain a lost registry
    // owner. This is the SAME Connection/PoolCall/IoCall, never replacement work.
    _quarantined_connection: Option<ConnectionOwner>,
    // Last: every physical socket and its original allocations retire first.
    _opening: Option<RetirementCustody>,
}

#[cfg(test)]
type SocketDropHook = Box<dyn FnOnce() + Send>;
#[cfg(test)]
static SOCKET_DROP_HOOKS: Mutex<
    Vec<(
        std::sync::Weak<latent_capabilities::broker::CapabilitySession>,
        SocketDropHook,
    )>,
> = Mutex::new(Vec::new());

#[cfg(test)]
pub(crate) fn observe_socket_drop(
    session: &Arc<latent_capabilities::broker::CapabilitySession>,
    hook: SocketDropHook,
) {
    let owner = Arc::downgrade(session);
    let mut hooks = SOCKET_DROP_HOOKS.lock().unwrap();
    assert!(hooks.iter().all(|(other, _)| !owner.ptr_eq(other)));
    hooks.push((owner, hook));
}

#[cfg(test)]
pub(crate) fn clear_socket_drop_observer(
    session: &Arc<latent_capabilities::broker::CapabilitySession>,
) {
    let owner = Arc::downgrade(session);
    let mut hooks = SOCKET_DROP_HOOKS.lock().unwrap();
    hooks.retain(|(other, _)| !owner.ptr_eq(other));
}

impl Drop for Socket {
    fn drop(&mut self) {
        #[cfg(test)]
        {
            let hook = {
                let mut hooks = SOCKET_DROP_HOOKS.lock().unwrap();
                let index = hooks.iter().position(|(weak, _)| {
                    weak.upgrade().is_some_and(|original| {
                        self._kernel_scope
                            .with_session(|session| session.is_same_session(&original))
                    })
                });
                index.map(|i| hooks.swap_remove(i))
            };
            if let Some((_, hook)) = hook {
                hook();
            }
        }
        if let Some(opening) = &mut self._opening {
            opening.begin_drop();
        }
    }
}
impl Socket {
    // Both maintenance and a concurrent retirement check may have lent the
    // transport to code outside the connection lock. The pooled Socket still
    // owns the descriptor's memory charge through the last such borrow.
    fn has_exclusive_transport(&mut self) -> bool {
        self.stream
            .as_mut()
            .is_none_or(|transport| Arc::get_mut(transport).is_some())
    }

    // The ONLY registered callback is this fixed private host function. No
    // guest function, closure, receipt field or timeout is accepted as proof.
    fn retire_quarantined(&mut self) -> bool {
        if !self.protected_selected || !self.has_exclusive_transport() {
            return false;
        }
        if let Some(connection) = &self._quarantined_connection {
            let Ok(state) = connection.state.try_lock() else {
                return false;
            };
            if !state.closing || state.pending != 0 {
                return false;
            }
        }
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        {
            // These are SAME original Arc/identity/Scope owners, not a second
            // context table. RETIRED validates slot/generation/lease/sequence.
            let dns = self
                ._dns_transport
                .as_ref()
                .is_none_or(|socket| socket.retire_step());
            let tcp = self.stream.as_ref().is_none_or(|stream| {
                stream.protected_owner() && stream.retire_step() && stream.protected_retired()
            });
            dns && tcp
        }
        #[cfg(not(all(target_os = "linux", any(test, feature = "development-outbound"))))]
        {
            false
        }
    }

    fn retire_quarantined_with_guard(
        &mut self,
    ) -> Option<latent_capabilities::broker::io::StreamRetirementGuard> {
        if !self.retire_quarantined() {
            return None;
        }
        self._opening
            .take()
            .map(RetirementCustody::into_stream_guard)
    }

    fn keep_unproved_quarantined(
        &mut self,
    ) -> Option<latent_capabilities::broker::io::StreamRetirementGuard> {
        None
    }
}
enum SocketMemory {
    Logical(HostMemoryReservation),
    Kernel(StreamKernelOwnership),
}
impl SocketMemory {
    fn reserve(
        scope: &SharedStreamScope,
        call: &PoolCall,
        bytes: u64,
        mode: crate::kernel::Mode,
    ) -> Result<Self, latent_core::PlatformError> {
        if mode.retains_unproved() {
            call.reserve_shared_stream_kernel_ownership(scope, bytes)
                .map(Self::Kernel)
        } else {
            scope.reserve_host_memory(bytes).map(Self::Logical)
        }
    }
    fn confirm(&mut self) {
        match self {
            Self::Logical(memory) => memory.confirm(),
            Self::Kernel(owner) => owner.confirm(),
        }
    }
}
// Declared before every actual resolver/socket future. Unwinding, cancellation,
// failed currentness and ordinary errors all drop those futures before moving
// these exact original leases into the bounded non-reusable client owner table.
struct SocketOwner {
    value: Option<Socket>,
    // On ordinary destruction, the physical value retires before its lease.
    reservation: Option<ConnectionReservation<Socket>>,
    armed: bool,
}
impl SocketOwner {
    fn value(&mut self) -> &mut Socket {
        self.value.as_mut().expect("socket preparation")
    }
    fn reserve_tcp(
        &mut self,
        inner: &Inner,
        scope: &SharedStreamScope,
        call: &PoolCall,
    ) -> Result<(), StreamError> {
        self.value()._metadata = Some(
            inner
                .pools
                .reserve_protocol_metadata(TCP_SOCKET_BUFFER_ALLOWANCE as usize)?,
        );
        self.value()._native = Some(SocketMemory::reserve(
            scope,
            call,
            u64::from(TCP_SOCKET_BUFFER_ALLOWANCE),
            inner.kernel_mode,
        )?);
        Ok(())
    }

    fn connected(mut self) -> Result<PhysicalSocket, StreamError> {
        let reservation = self.reservation.take().expect("original dial reservation");
        let value = self.value.take().expect("original socket owners");
        match reservation.connected_retaining_on_error(value) {
            Ok(connection) => Ok(PhysicalSocket(Some(connection))),
            Err((error, reservation, value)) => {
                self.reservation = Some(reservation);
                self.value = Some(value);
                Err(error.into())
            }
        }
    }
}
impl Drop for SocketOwner {
    fn drop(&mut self) {
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if let Some(dns) = self.value.as_ref().and_then(|v| v._dns_transport.as_ref()) {
            dns.retire_step();
        }
        if self.armed
            && self
                .value
                .as_ref()
                .is_some_and(|v| v.kernel_mode.retains_unproved())
        {
            if self
                .value
                .as_ref()
                .and_then(|value| value.stream.as_ref())
                .is_some_and(|transport| transport.protected_retired())
            {
                return; // Actual original context retired; normal field Drop is permitted.
            }
            let mut value = self.value.take().expect("original socket owners");
            if !value
                .stream
                .as_ref()
                .is_some_and(|transport| transport.protected_owner())
            {
                drop(value.stream.take());
            }
            let reservation = self.reservation.take().expect("original dial reservation");
            if value.protected_selected {
                reservation.quarantine_stream(value, Socket::retire_quarantined);
            } else {
                reservation.quarantine(value); // Old unproved profile stays permanent.
            }
        }
    }
}
struct PhysicalSocket(Option<PooledConnection<Socket>>);
impl PhysicalSocket {
    fn quarantine_with_connection(mut self, owner: ConnectionOwner) {
        let mut original = self.0.take().expect("original physical wrapper");
        original.resource()._quarantined_connection = Some(owner);
        if original.resource().protected_selected {
            original.quarantine_stream_with_guard(Socket::retire_quarantined_with_guard);
        } else {
            original.quarantine_stream_with_guard(Socket::keep_unproved_quarantined);
        } // SAME original finite client quarantine table.
    }
    fn resource(&mut self) -> &mut Socket {
        self.0.as_mut().expect("physical socket owner").resource()
    }
}
impl Drop for PhysicalSocket {
    fn drop(&mut self) {
        let Some(mut original) = self.0.take() else {
            return;
        };
        if original.resource().kernel_mode.retains_unproved() {
            let protected = original
                .resource()
                .stream
                .as_ref()
                .is_some_and(|s| s.protected_owner());
            let retired = protected
                && original
                    .resource()
                    .stream
                    .as_ref()
                    .is_some_and(|s| s.protected_retired());
            if !retired {
                if !protected {
                    drop(original.resource().stream.take());
                }
                if original.resource().protected_selected {
                    original.quarantine_stream_with_guard(Socket::retire_quarantined_with_guard);
                } else {
                    original.quarantine_stream_with_guard(Socket::keep_unproved_quarantined);
                }
                return;
            }
        }
        // Move the already-paid row outside the complete pooled owner. The
        // physical Socket drops before the connection lifetime and IoLease.
        let Some(opening) = original.resource()._opening.take() else {
            original.quarantine();
            return;
        };
        original.retire_stream_with_guard(opening.into_stream_guard());
    }
}
#[expect(
    clippy::struct_excessive_bools,
    reason = "independent EOF, half-close, cancellation, and observed-write facts"
)]
struct State {
    socket: Option<PhysicalSocket>,
    // The original socket has left this lock and its destructor is still running.
    retiring_socket: bool,
    pending: usize,
    // Read, write/send-shutdown, readiness, and one abort-both control.
    busy: [bool; 4],
    closing: bool,
    quarantined: bool,
    failure: Option<StreamErrorCode>,
    read_eof: bool,
    write_shut: bool,
    accepted_write: u64,
    delivered_read: u64,
    #[cfg(feature = "development-read-witness")]
    read_admissions: u8,
    #[cfg(feature = "development-read-witness")]
    retired_read_delivered: u64,
    attempted_write: bool,
    last_progress: Instant,
}
impl State {
    fn has_physical_socket(&self) -> bool {
        self.socket.is_some() || self.retiring_socket
    }
}
pub(crate) struct Connection {
    state: Mutex<State>,
    waiting_for_readable: AtomicBool,
    changed: Notify,
    endpoint: StreamEndpoint,
    deadline: Instant,
    idle: Duration,
    transfer: IoTransfer,
    call: PoolCall,
    scope: SharedStreamScope,
    registry: crate::connection_registry::RegistryWeak,
    // The first read-specific drop action records an inert,
    // monotone edge before the original transport or guard can be dropped.
    #[cfg(feature = "development-read-witness")]
    read_drop_starts: std::sync::atomic::AtomicU8,
    #[cfg(test)]
    write_gate: Mutex<Option<TestWriteGate>>,
    #[cfg(test)]
    write_none_once: std::sync::atomic::AtomicBool,
    #[cfg(test)]
    fail_audit_once: std::sync::atomic::AtomicBool,
    #[cfg(all(test, unix))]
    write_drop_gate: Mutex<Option<(std::sync::mpsc::Sender<()>, std::sync::mpsc::Receiver<()>)>>,
    #[cfg(all(test, unix))]
    chunk_drop_gate: Mutex<Option<(std::sync::mpsc::Sender<()>, std::sync::mpsc::Receiver<()>)>>,
    // Last test field: all original value fields have retired before this
    // pauses the final Arc value destructor, while its header remains live.
    #[cfg(all(test, unix))]
    drop_tail: ConnectionDropTail,
}

#[cfg(all(test, unix))]
struct ConnectionDropTail {
    pause: Mutex<Option<(std::sync::mpsc::Sender<()>, std::sync::mpsc::Receiver<()>)>>,
    panic: std::sync::atomic::AtomicBool,
    wake: Mutex<Option<std::task::Waker>>,
}
#[cfg(all(test, unix))]
impl Drop for ConnectionDropTail {
    fn drop(&mut self) {
        if let Some((reached, resume)) = self
            .pause
            .get_mut()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .take()
        {
            let _ = reached.send(());
            let _ = resume.recv_timeout(Duration::from_secs(20));
        }
        if let Some(waker) = self
            .wake
            .get_mut()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .take()
        {
            waker.wake();
        }
        assert!(
            !self.panic.load(std::sync::atomic::Ordering::Acquire),
            "injected connection destructor failure"
        );
    }
}

#[cfg(test)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum TestWritePoint {
    BeforeDispatch,
    NoProgress,
    FlushPending,
    ReadConsumed,
    AuditPending,
}
#[cfg(test)]
struct TestWriteGate {
    point: TestWritePoint,
    entered: tokio::sync::oneshot::Sender<()>,
    release: tokio::sync::oneshot::Receiver<()>,
}
struct Handle {
    connection: ConnectionOwner,
}
/// Drop the last copied socket reference before releasing a pending-operation
/// count. `Connection::finish` takes the physical wrapper only after this edge.
struct Pending {
    socket: Arc<crate::transport::Transport>,
    _guard: PendingGuard,
    deadline: Instant,
    // Only a plain-TCP readiness observation may end at this narrower
    // deadline without retiring the connection. It owns the same Pending.
    observation_deadline: Option<Instant>,
    observation_immediate: bool,
}
struct PendingGuard {
    connection: ConnectionOwner,
    direction: usize,
}
struct ChunkOwner {
    #[cfg(all(test, unix))]
    _drop_tail: ChunkDropTail,
    _connection: ConnectionOwner,
}

#[cfg(all(test, unix))]
struct ChunkDropTail(Mutex<Option<(std::sync::mpsc::Sender<()>, std::sync::mpsc::Receiver<()>)>>);
#[cfg(all(test, unix))]
impl Drop for ChunkDropTail {
    fn drop(&mut self) {
        if let Some((reached, resume)) = self.0.get_mut().unwrap().take() {
            let _ = reached.send(());
            let _ = resume.recv_timeout(Duration::from_secs(20));
        }
    }
}

#[cfg(all(test, unix))]
struct WriteDropTail(Mutex<Option<(std::sync::mpsc::Sender<()>, std::sync::mpsc::Receiver<()>)>>);
#[cfg(all(test, unix))]
impl Drop for WriteDropTail {
    fn drop(&mut self) {
        if let Some((reached, resume)) = self.0.get_mut().unwrap().take() {
            let _ = reached.send(());
            let _ = resume.recv_timeout(Duration::from_secs(20));
        }
    }
}

pub(crate) fn prepaid_layout_bytes() -> (usize, usize) {
    let chunk_bytes =
        stream_chunk_owner_allocation_bytes::<ChunkOwner>().expect("fixed stream chunk layout");
    let owner_bytes = ConnectionOwner::allocation_bytes()
        + std::mem::size_of::<Handle>()
        + 4 * 64
        + 4 * chunk_bytes;
    (owner_bytes, chunk_bytes)
}

// The original ready call and socket stay owned until its audit and final
// currentness check settle. Abandoning that handoff fences the same connection
// before either owner is released.
struct ReadinessFlight {
    call: ProviderCall,
    pending: Pending,
    connection: ConnectionOwner,
    settled: bool,
}
impl Drop for ReadinessFlight {
    fn drop(&mut self) {
        if !self.settled {
            self.connection.abort(StreamErrorCode::Cancelled);
        }
    }
}

// Retain the original buffer/output and socket across currentness and audit.
// Fence the same connection if consumed bytes or an EOF handoff are abandoned
// before releasing any original owners that remain in this flight.
struct ReadFlight {
    buffer: Option<IoTransferBuffer>,
    output: Option<IoOutputChunk>,
    call: ProviderCall,
    pending: Pending,
    connection: ConnectionOwner,
    consumed: bool,
    handoff_pending: bool,
}
impl Drop for ReadFlight {
    fn drop(&mut self) {
        if self.consumed || self.handoff_pending {
            self.connection.abort(StreamErrorCode::Cancelled);
        }
    }
}

// One write owns the original input, audit call, and Pending socket through its
// terminal observation. On an abandoned possible dispatch, stop admission
// while all of those original owners still exist. Their fields then retire in
// declaration order; Pending drops its transport before its operation guard.
// The input never leaves this already-prepaid future. Keep its original chunk
// admission and connection after it, rather than allocating an Arc whose last
// header could outlive both guards.
struct WriteInput {
    input: IoInputChunk,
    #[cfg(all(test, unix))]
    _write_tail: WriteDropTail,
    _window: latent_capabilities::broker::network::StreamChunkReservation,
    _connection: ConnectionOwner,
}
struct WriteFlight {
    input: WriteInput,
    call: ProviderCall,
    pending: Pending,
    connection: ConnectionOwner,
    possible: bool,
    accepted: u32,
    accounted: bool,
}
impl WriteFlight {
    fn record_accepted(&mut self, count: u32) {
        if self.accounted {
            return;
        }
        if count != 0 {
            let mut state = self
                .connection
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            state.accepted_write += u64::from(count);
            state.last_progress = Instant::now();
        }
        self.accounted = true;
    }
}
impl Drop for WriteFlight {
    fn drop(&mut self) {
        if self.possible {
            self.record_accepted(self.accepted);
            self.connection.abort(StreamErrorCode::Cancelled);
        }
    }
}

// A send half-close may have reached the original socket before a later
// authority check or audit completes. Cancellation must fence that same
// connection while its Pending guard and original charges are still held.
struct SendShutdownFlight {
    connection: ConnectionOwner,
    possible: bool,
}
impl Drop for SendShutdownFlight {
    fn drop(&mut self) {
        if self.possible {
            if std::thread::panicking() {
                // Preserve the original unwind if an abort wake itself panics.
                // Like the existing retirement walk, this cannot contain a
                // secondary panic payload whose own destructor also panics.
                let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    self.connection.abort(StreamErrorCode::Cancelled);
                }));
            } else {
                self.connection.abort(StreamErrorCode::Cancelled);
            }
        }
    }
}
#[cfg(feature = "development-read-witness")]
impl Drop for Pending {
    fn drop(&mut self) {
        if self._guard.direction == 0 {
            use std::sync::atomic::Ordering;
            // Three is a sentinel, so a prior provisional or later read can
            // never wrap around and impersonate the original second read.
            let _ = self._guard.connection.read_drop_starts.fetch_update(
                Ordering::SeqCst,
                Ordering::SeqCst,
                |value| Some(value.saturating_add(1).min(3)),
            );
        }
    }
}
impl Drop for PendingGuard {
    fn drop(&mut self) {
        self.connection.finish(self.direction);
    }
}

pub(crate) async fn connect(
    inner: Arc<Inner>,
    scope: StreamScope,
    index: usize,
    client: Arc<ProviderClient<Socket>>,
    admission: PoolAdmission,
    requested_deadline: Instant,
    opening: attempt::Opening,
) -> Result<Box<dyn OutboundStream>, StreamError> {
    // The opening is the first initialized local and the last captured input.
    // The original connect locals retire before its row on cancellation.
    let opening_owner = opening;
    let scope = scope.share()?;
    let ready = admission.wait().await?;
    let destination = &inner.config.destinations[index];
    let maximum = inner.config.limits.maximum_transfer_bytes;
    let cost = CapabilityCallCost::new(0)
        .with_stream_budget(CapabilityStreamBudget::new(maximum, maximum)?)
        .with_charge(BudgetDimension::OutboundRequests, 1)?;
    let mut call = ready
        .dispatch(
            STREAM_CAPABILITY,
            "connect",
            ResourceTarget::Stream {
                endpoint: &destination.endpoint,
            },
            &[],
            cost,
        )
        .await?;
    scope.dispatched_connect()?;
    let deadline = requested_deadline.min(call.io().deadline());
    let result = create_socket(
        &inner,
        &scope,
        index,
        &client,
        &call,
        deadline,
        &opening_owner,
    )
    .await;
    call.io_mut().record_provider_outcome(if result.is_ok() {
        AuditProviderOutcome::HostCompleted
    } else {
        AuditProviderOutcome::Unknown
    })?;
    #[cfg(all(test, unix))]
    {
        let gate = inner.connect_audit_gate.lock().unwrap().take();
        if let Some((entered, release)) = gate {
            let _ = entered.send(());
            let _ = release.await;
        }
    }
    if call.io_mut().finish_audit().await == CapabilityAuditDurability::OutcomeUnknown {
        return Err(error(StreamErrorCode::Uncertain));
    }
    let (socket, validity) = result?;
    let transfer = call.io().transfer_for_stream(
        IoTransferOptions {
            maximum_chunk_bytes: MAXIMUM_CHUNK_BYTES,
            maximum_outstanding_chunks: 4,
        },
        &scope,
    )?;
    let owner_metadata = inner.pools.reserve_protocol_metadata(16 * 1024)?;
    let owner_memory = scope.reserve_host_memory(16 * 1024)?;
    // Include the three connection Arc allocations, returned Box and up to
    // four resident chunk owners in the original activation envelope. Each
    // heap allocation also includes the existing 64-byte bookkeeping margin.
    let (owner_bytes, chunk_bytes) = prepaid_layout_bytes();
    if owner_bytes > 16 * 1024 || chunk_bytes > 512 {
        return Err(error(StreamErrorCode::Exhausted));
    }
    let opening_custody = opening_owner.ticket.try_clone_custody()?;
    let connection = ConnectionOwner::new(
        Connection {
            state: Mutex::new(State {
                socket: Some(socket),
                retiring_socket: false,
                pending: 0,
                busy: [false; 4],
                closing: false,
                quarantined: false,
                failure: None,
                read_eof: false,
                write_shut: false,
                accepted_write: 0,
                delivered_read: 0,
                #[cfg(feature = "development-read-witness")]
                read_admissions: 0,
                #[cfg(feature = "development-read-witness")]
                retired_read_delivered: 0,
                attempted_write: false,
                last_progress: Instant::now(),
            }),
            changed: Notify::new(),
            waiting_for_readable: AtomicBool::new(false),
            endpoint: destination.endpoint.clone(),
            deadline: deadline.min(validity),
            idle: Duration::from_millis(u64::from(inner.config.limits.idle_timeout_millis)),
            transfer,
            call,
            scope,
            registry: inner.connections.downgrade(),
            #[cfg(feature = "development-read-witness")]
            read_drop_starts: std::sync::atomic::AtomicU8::new(0),
            #[cfg(test)]
            write_gate: Mutex::new(None),
            #[cfg(test)]
            write_none_once: std::sync::atomic::AtomicBool::new(false),
            #[cfg(test)]
            fail_audit_once: std::sync::atomic::AtomicBool::new(false),
            #[cfg(all(test, unix))]
            write_drop_gate: Mutex::new(None),
            #[cfg(all(test, unix))]
            chunk_drop_gate: Mutex::new(None),
            #[cfg(all(test, unix))]
            drop_tail: ConnectionDropTail {
                pause: Mutex::new(None),
                panic: std::sync::atomic::AtomicBool::new(false),
                wake: Mutex::new(None),
            },
        },
        owner_memory,
        owner_metadata,
        opening_custody,
    );
    while !inner
        .connections
        .try_register(&opening_owner.ticket, &connection)?
    {
        // The socket has already connected and its audit is durable. Keep its
        // paid opening and original authority while a registry observer finishes.
        connection.connect_handoff_current().await?;
        tokio::time::sleep_until(
            connection
                .deadline
                .min(Instant::now() + Duration::from_millis(10))
                .into(),
        )
        .await;
    }
    let handle = Box::new(Handle { connection });
    // Audit and publication can outlive the original connect authority. A
    // rejected handoff stops this same paid owner, including when another
    // observer has already retained the registered connection.
    if let Err(failure) = handle.connection.connect_handoff_current().await {
        handle.connection.abort(failure.code);
        return Err(handle.connection.terminal_error(failure));
    }
    Ok(handle)
}

impl SocketOwner {
    async fn reserve(
        inner: &Inner,
        scope: &SharedStreamScope,
        client: &Arc<ProviderClient<Socket>>,
        call: &PoolCall,
        ticket: &crate::connection_registry::OpeningTicket,
        dns: bool,
    ) -> Result<Self, StreamError> {
        let reservation = client.reserve_connection_wait(call).await?;
        let mut owned = SocketOwner {
            reservation: Some(reservation),
            value: Some(Socket {
                stream: None,
                _tls_native: None,
                _tls_metadata: None,
                _native: None,
                _metadata: None,
                _dns_native: None,
                #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
                _dns_transport: None,
                _dns_metadata: None,
                kernel_mode: inner.kernel_mode,
                #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
                protected_selected: inner.native_bank.is_some(),
                #[cfg(not(all(
                    target_os = "linux",
                    any(test, feature = "development-outbound")
                )))]
                protected_selected: false,
                _kernel_scope: scope.clone(),
                _quarantined_connection: None,
                _opening: Some(ticket.try_clone_custody()?),
            }),
            armed: false,
        };
        // Prepay DNS packet/socket ownership before the resolver can allocate its
        // UDP/TCP state. Unknown final kernel retirement retains the same bundle;
        // only the historical logical reference stops at owned-future destruction.
        if dns {
            owned.value()._dns_native = Some(SocketMemory::reserve(
                scope,
                call,
                64 * 1024,
                inner.kernel_mode,
            )?);
            owned.value()._dns_metadata = Some(inner.pools.reserve_protocol_metadata(64 * 1024)?);
        }
        Ok(owned)
    }

    async fn resolve_dns(
        &mut self,
        inner: &Inner,
        index: usize,
        server: SocketAddr,
        call: &PoolCall,
        deadline: Instant,
    ) -> Result<latent_network::dns::ResolvedAnswers, StreamError> {
        #[cfg(not(all(target_os = "linux", any(test, feature = "development-outbound"))))]
        let _ = server;

        let resolver = inner.resolvers[index]
            .as_ref()
            .ok_or_else(|| error(StreamErrorCode::DnsFailed))?;
        self.armed = true;
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        let protected = if let Some(bank) = &inner.native_bank {
            let original = match self.value()._dns_native.take() {
                Some(SocketMemory::Kernel(original)) => original,
                _ => return Err(error(StreamErrorCode::Denied)),
            };
            let socket = crate::kernel::native::StreamSocket::prepare_dns(
                Arc::clone(bank),
                original,
                server,
                deadline,
            )?;
            // Original pool/quarantine owns this Arc BEFORE any constructor
            // or UDP/TCP future. Cancellation never drops an entered loan.
            self.value()._dns_transport = Some(Arc::clone(&socket));
            let mut transport =
                crate::kernel::native::StreamDnsExchange::new(Arc::clone(&socket), server);
            let result = wait_current(
                call.io(),
                deadline,
                resolver.resolve_with_expiry_using(deadline.into(), &mut || {}, &mut transport),
            )
            .await;
            // Close ACK is not occupancy return. Both successful answers
            // and failed queries keep this SAME admission until RETIRED.
            socket.retire_step();
            let retired = wait_current(
                call.io(),
                deadline,
                std::future::poll_fn(|_| {
                    if socket.retire_step() {
                        std::task::Poll::Ready(())
                    } else {
                        std::task::Poll::Pending
                    }
                }),
            )
            .await;
            // Preserve the original resolution/authority failure even if
            // cleanup cannot finish; SocketOwner retains the SAME loan.
            let protocol_may_have_applied = transport.may_have_applied();
            let answers = result
                .map_err(|authority| {
                    // wait_current can fail its POST-future authority check.
                    // Preserve that code, plus effects of actual earlier DNS IO.
                    StreamError::from(authority).uncertain(protocol_may_have_applied)
                })?
                .map_err(|network| {
                    transport.take_failure().map_or_else(
                        || network_error(network).uncertain(protocol_may_have_applied),
                        |mut native| {
                            // Retain actual private native code/uncertainty. This
                            // prefix counts DNS protocol bytes, NOT app plaintext.
                            native.may_have_applied |=
                                protocol_may_have_applied || native.accepted_prefix_bytes != 0;
                            native.accepted_prefix_bytes = 0;
                            native
                        },
                    )
                })?;
            retired.map_err(|authority| {
                StreamError::from(authority).uncertain(protocol_may_have_applied)
            })?;
            drop(transport);
            drop(self.value()._dns_transport.take());
            Some(answers)
        } else {
            None
        };
        #[cfg(not(all(target_os = "linux", any(test, feature = "development-outbound"))))]
        let protected: Option<latent_network::dns::ResolvedAnswers> = None;
        let answers = match protected {
            Some(answers) => answers,
            None => {
                let dns_memory = self
                    .value()
                    ._dns_native
                    .as_mut()
                    .expect("original DNS allowance");
                wait_current(
                    call.io(),
                    deadline,
                    resolver.resolve_with_expiry_observed(deadline.into(), &mut || {
                        dns_memory.confirm()
                    }),
                )
                .await?
                .map_err(network_error)?
            }
        };
        Ok(answers)
    }
}

#[expect(
    clippy::too_many_lines,
    reason = "one original reservation owns DNS, socket, TLS handshaking and retirement"
)]
async fn create_socket(
    inner: &Inner,
    scope: &SharedStreamScope,
    index: usize,
    client: &Arc<ProviderClient<Socket>>,
    call: &PoolCall,
    deadline: Instant,
    opening: &attempt::Opening,
) -> Result<(PhysicalSocket, Instant), StreamError> {
    let destination = &inner.config.destinations[index];
    let dns =
        opening.pinned.is_none() && matches!(destination.resolution, StreamResolution::Dns { .. });
    let mut owned = SocketOwner::reserve(inner, scope, client, call, &opening.ticket, dns).await?;
    if let Some(notice) = &opening.notice {
        owned.reserve_tcp(inner, scope, call)?;
        notice.admit(call, scope, &opening.ticket, deadline)?;
    }
    let (address, valid_until) = if let Some(pinned) = opening.pinned {
        (
            std::net::IpAddr::V4(pinned.address),
            pinned.valid_until.min(deadline),
        )
    } else {
        match &destination.resolution {
            StreamResolution::Static { addresses } => (
                *addresses
                    .first()
                    .ok_or_else(|| error(StreamErrorCode::Denied))?,
                deadline,
            ),
            StreamResolution::Dns { server, .. } => {
                let answers = owned
                    .resolve_dns(inner, index, *server, call, deadline)
                    .await?;
                let first = answers
                    .answers
                    .iter()
                    .next()
                    .ok_or_else(|| error(StreamErrorCode::DnsFailed))?;
                (first, answers.valid_until.into_std())
            }
        }
    };
    if !inner.kernel_mode.retains_unproved() {
        // Historical logical-only references retain their original semantics.
        drop(owned.value()._dns_native.take());
        drop(owned.value()._dns_metadata.take());
    }
    if Instant::now() >= valid_until || !destination.addresses.permits(address) {
        return Err(error(StreamErrorCode::Denied));
    }
    recheck_io(call.io(), deadline.min(valid_until)).await?;
    if owned.value()._native.is_none() {
        owned.reserve_tcp(inner, scope, call)?;
    }
    let tls_allowance = inner.tls[index]
        .as_ref()
        .map(|_| {
            Ok::<_, StreamError>((
                scope.reserve_host_memory(
                    u64::try_from(crate::tls::CONNECTION_ALLOWANCE).expect("fixed TLS allowance"),
                )?,
                inner
                    .pools
                    .reserve_protocol_metadata(crate::tls::CONNECTION_ALLOWANCE)?,
            ))
        })
        .transpose()?;
    if let Some((memory, metadata)) = tls_allowance {
        owned.value()._tls_native = Some(memory);
        owned.value()._tls_metadata = Some(metadata);
    }
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    if let Some(bank) = &inner.native_bank {
        let original = match owned.value()._native.take() {
            Some(SocketMemory::Kernel(original)) => original,
            _ => return Err(error(StreamErrorCode::Denied)),
        };
        let peer = SocketAddr::new(canonical(address), destination.endpoint.port);
        let socket = crate::kernel::native::StreamSocket::prepare(
            Arc::clone(bank),
            original,
            peer,
            deadline.min(valid_until),
        )?;
        if let Some(memory) = owned.value()._tls_native.as_mut() {
            memory.confirm();
        }
        let transport = Arc::new(crate::transport::Transport::protected(
            Arc::clone(&socket),
            inner.tls[index].clone(),
            destination.endpoint.host.clone(),
        )?);
        // SAME original PooledConnection/Scope custody is attached BEFORE any
        // protected constructor syscall can execute, including failed birth.
        owned.value().stream = Some(Arc::clone(&transport));
        owned.armed = true;
        let connected =
            wait_current(call.io(), deadline.min(valid_until), socket.connect(peer)).await?;
        if let Err(fault) = connected {
            socket.retire_step(); // One real cleanup attempt, never a refund proof.
            return Err(fault);
        }
        if opening.notice.is_some() {
            // Confirm the exact poll extension on this authenticated lease
            // before returning a v2 handle. No alternate descriptor or dial.
            recheck_io(call.io(), deadline.min(valid_until)).await?;
            let events = socket.poll_now(Default::default(), deadline.min(valid_until))?;
            if events.error || events.hangup {
                return Err(error(StreamErrorCode::ConnectFailed));
            }
        }
        if transport.host_tls() {
            loop {
                recheck_io(call.io(), deadline.min(valid_until)).await?;
                let Some(interest) = transport.handshake_step(deadline.min(valid_until))? else {
                    break;
                };
                wait_current(
                    call.io(),
                    deadline.min(valid_until),
                    transport.ready(interest),
                )
                .await?
                .map_err(|_| error(StreamErrorCode::TlsFailed))?;
            }
        }
        return Ok((owned.connected()?, valid_until));
    }
    owned.armed = true;
    let socket = if address.is_ipv4() {
        TcpSocket::new_v4()
    } else {
        TcpSocket::new_v6()
    }
    .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    owned
        .value()
        ._native
        .as_mut()
        .expect("original socket allowance")
        .confirm();
    socket
        .set_send_buffer_size(16 * 1024)
        .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    socket
        .set_recv_buffer_size(32 * 1024)
        .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    checked_socket_buffers(&socket2::SockRef::from(&socket))?;
    let peer = SocketAddr::new(address, destination.endpoint.port);
    // This future never escapes this lexical owner. Pin it inline rather than
    // adding a second unowned heap allocation inside the admitted connect F.
    let connecting = socket.connect(peer);
    let mut connecting = std::pin::pin!(connecting);
    recheck_io(call.io(), deadline.min(valid_until)).await?;
    let stream = wait_current(call.io(), deadline.min(valid_until), connecting.as_mut())
        .await?
        .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    // Read the established descriptor before TLS can exchange application or
    // handshake bytes. The original socket reservation still owns this stream.
    checked_socket_buffers(&socket2::SockRef::from(&stream))?;
    let peer = stream
        .peer_addr()
        .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    if canonical(peer.ip()) != address
        || peer.port() != destination.endpoint.port
        || !destination.addresses.permits(peer.ip())
    {
        return Err(error(StreamErrorCode::Denied));
    }
    stream
        .set_nodelay(true)
        .map_err(|_| error(StreamErrorCode::ConnectFailed))?;
    if let Some(memory) = owned.value()._tls_native.as_mut() {
        memory.confirm();
    }
    let transport = match &inner.tls[index] {
        Some(tls) => crate::transport::Transport::tls(
            stream,
            tls.clone(),
            destination.endpoint.host.clone(),
        )?,
        None => crate::transport::Transport::tcp(stream),
    };
    if transport.host_tls() {
        loop {
            recheck_io(call.io(), deadline.min(valid_until)).await?;
            let Some(interest) = transport.handshake_step(deadline.min(valid_until))? else {
                break;
            };
            wait_current(
                call.io(),
                deadline.min(valid_until),
                transport.ready(interest),
            )
            .await?
            .map_err(|_| error(StreamErrorCode::TlsFailed))?;
        }
    }
    owned.value().stream = Some(Arc::new(transport));
    Ok((owned.connected()?, valid_until))
}

impl ConnectionOwner {
    #[cfg(test)]
    pub(crate) fn test_write_none_once(&self) {
        self.write_none_once
            .store(true, std::sync::atomic::Ordering::Release);
    }

    #[cfg(test)]
    pub(crate) fn test_fail_audit_once(&self) {
        self.fail_audit_once
            .store(true, std::sync::atomic::Ordering::Release);
    }

    #[cfg(test)]
    pub(crate) fn test_write_gate(
        &self,
        point: TestWritePoint,
    ) -> (
        tokio::sync::oneshot::Receiver<()>,
        tokio::sync::oneshot::Sender<()>,
    ) {
        let (entered, reached) = tokio::sync::oneshot::channel();
        let (release, held) = tokio::sync::oneshot::channel();
        assert!(self
            .write_gate
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .replace(TestWriteGate {
                point,
                entered,
                release: held,
            })
            .is_none());
        (reached, release)
    }

    #[cfg(test)]
    async fn test_wait_write_gate(&self, point: TestWritePoint) {
        let gate = {
            let mut gate = self
                .write_gate
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            if gate.as_ref().is_some_and(|gate| gate.point == point) {
                gate.take()
            } else {
                None
            }
        };
        let Some(gate) = gate else {
            return;
        };
        if gate.entered.send(()).is_ok() {
            let _ = gate.release.await;
        }
    }

    #[cfg(test)]
    pub(crate) fn test_hold_tls_flush(&self) {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        state
            .socket
            .as_mut()
            .expect("live physical owner")
            .resource()
            .stream
            .as_ref()
            .expect("live transport")
            .test_hold_tls_flush();
    }

    #[cfg(feature = "development-read-witness")]
    pub(crate) fn read_drop_starts(&self) -> u8 {
        self.read_drop_starts
            .load(std::sync::atomic::Ordering::SeqCst)
    }

    #[cfg(feature = "development-read-witness")]
    pub(crate) fn original_second_read_live(&self) -> Result<bool, StreamError> {
        let state = self.state.try_lock().map_err(crate::snapshot_lock_error)?;
        Ok(state.read_admissions == 2
            && state.retired_read_delivered == 1
            && state.delivered_read == 1
            && state.pending == 1
            && state.busy[0]
            && state.socket.is_some()
            && !state.closing
            && !state.quarantined
            && self.read_drop_starts() == 1)
    }

    #[cfg(all(test, unix))]
    pub(crate) fn pause_drop_tail(
        &self,
    ) -> (std::sync::mpsc::Receiver<()>, std::sync::mpsc::Sender<()>) {
        let (reached, wait) = std::sync::mpsc::channel();
        let (resume, release) = std::sync::mpsc::channel();
        assert!(self
            .drop_tail
            .pause
            .lock()
            .unwrap()
            .replace((reached, release))
            .is_none());
        (wait, resume)
    }

    #[cfg(all(test, unix))]
    pub(crate) fn panic_in_drop_tail(&self) {
        self.drop_tail
            .panic
            .store(true, std::sync::atomic::Ordering::Release);
    }

    #[cfg(all(test, unix))]
    pub(crate) fn pause_next_write_retirement(
        &self,
    ) -> (std::sync::mpsc::Receiver<()>, std::sync::mpsc::Sender<()>) {
        let (reached, wait) = std::sync::mpsc::channel();
        let (resume, release) = std::sync::mpsc::channel();
        assert!(self
            .write_drop_gate
            .lock()
            .unwrap()
            .replace((reached, release))
            .is_none());
        (wait, resume)
    }

    #[cfg(all(test, unix))]
    fn take_write_drop_tail(&self) -> WriteDropTail {
        WriteDropTail(Mutex::new(self.write_drop_gate.lock().unwrap().take()))
    }

    #[cfg(all(test, unix))]
    pub(crate) fn retirement_notification_for_test(&self) -> tokio::sync::futures::Notified<'_> {
        self.changed.notified()
    }

    #[cfg(all(test, unix))]
    pub(crate) fn wake_in_drop_tail(&self, waker: std::task::Waker) {
        assert!(self.drop_tail.wake.lock().unwrap().replace(waker).is_none());
    }

    #[cfg(all(test, unix))]
    pub(crate) fn pause_next_chunk_drop(
        &self,
    ) -> (std::sync::mpsc::Receiver<()>, std::sync::mpsc::Sender<()>) {
        let (reached, wait) = std::sync::mpsc::channel();
        let (resume, release) = std::sync::mpsc::channel();
        assert!(self
            .chunk_drop_gate
            .lock()
            .unwrap()
            .replace((reached, release))
            .is_none());
        (wait, resume)
    }

    #[cfg(all(test, unix))]
    fn take_chunk_drop_tail(&self) -> ChunkDropTail {
        ChunkDropTail(Mutex::new(self.chunk_drop_gate.lock().unwrap().take()))
    }

    #[cfg(all(test, unix))]
    pub(crate) fn try_foreign_chunk_window(
        &self,
        window: latent_capabilities::broker::network::BoundStreamChunkReservation,
    ) -> Result<(), latent_core::PlatformError> {
        let mut buffer = self.transfer.output_buffer(1)?;
        buffer.retain_stream_owner((), window)
    }

    // The last copied transport reference retires before PendingGuard calls
    // finish. Only a now-empty original physical wrapper may release custody.
    fn release_retiring_if_done(&self) {
        let done = self
            .state
            .try_lock()
            .is_ok_and(|state| state.closing && state.pending == 0 && !state.has_physical_socket());
        if done {
            self.registry.release(self);
        }
    }

    pub(crate) fn maintenance_step(&self, now: Instant) {
        self.maintenance_step_with(now, crate::transport::Transport::maintenance);
    }

    pub(crate) fn maintenance_step_with(
        &self,
        now: Instant,
        maintain: impl FnOnce(&crate::transport::Transport),
    ) {
        self.release_retiring_if_done();
        let transport = {
            let Ok(mut state) = self.state.try_lock() else {
                return;
            };
            state
                .socket
                .as_mut()
                .and_then(|physical| physical.resource().stream.as_ref().map(Arc::clone))
        };
        if let Some(transport) = transport {
            maintain(&transport);
        }
        self.drain_closed();
        let expired = match self.state.try_lock() {
            Ok(state) => {
                !state.closing && now >= self.deadline.min(state.last_progress + self.idle)
            }
            Err(std::sync::TryLockError::WouldBlock) => return,
            Err(std::sync::TryLockError::Poisoned(poisoned)) => {
                drop(poisoned.into_inner());
                self.abort(StreamErrorCode::Exhausted);
                return;
            }
        };
        if expired {
            self.abort(StreamErrorCode::Timeout);
            return;
        }
        // This tick can only retire the connection. Entering a final-start
        // fence here contends with real stream calls and guest TLS entropy.
        if let Err(failure) = self.call.io().observe_idle_stream() {
            if !latent_capabilities::broker::is_authority_bookkeeping_busy(&failure) {
                self.abort(StreamError::from(failure).code);
            }
        }
    }

    fn pending(&self, direction: usize, timeout: Option<u32>) -> Result<Pending, StreamError> {
        self.call
            .io()
            .checkpoint()
            .map_err(|failure| self.terminal_error(failure.into()))?;
        if timeout.is_some_and(|value| value > 10_000 || (value == 0 && direction != 2)) {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        let mut state = self
            .state
            .lock()
            .map_err(|_| error(StreamErrorCode::Exhausted))?;
        if timeout == Some(0) && !cfg!(target_os = "linux") {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        if state.closing {
            return Err(
                error(state.failure.unwrap_or(StreamErrorCode::InvalidState))
                    .uncertain(state.attempted_write),
            );
        }
        if state.busy[direction] || (direction == 1 && (state.write_shut || state.busy[3])) {
            return Err(error(StreamErrorCode::InvalidState));
        }
        let now = Instant::now();
        let idle_deadline = state.last_progress + self.idle;
        if now >= self.deadline.min(idle_deadline) {
            return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write));
        }
        // A pending transfer shares progress with the opposite direction.
        // Observation and shutdown retain their original admission windows.
        let mut deadline = if direction < 2 {
            self.deadline
        } else {
            self.deadline.min(idle_deadline)
        };
        let socket = Arc::clone(
            &state
                .socket
                .as_mut()
                .ok_or_else(|| error(StreamErrorCode::InvalidState))?
                .resource()
                .stream
                .as_ref()
                .expect("live socket transport"),
        );
        // A shorter readiness window belongs to this observer. Expiring
        // it must not abort the stream or replace its idle/root deadline.
        let observation = direction == 2;
        let requested = timeout.map(|value| now + Duration::from_millis(u64::from(value)));
        if !observation {
            if let Some(requested) = requested {
                deadline = deadline.min(requested);
            }
        }
        if now >= deadline {
            return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write));
        }
        state.pending += 1;
        state.busy[direction] = true;
        Ok(Pending {
            socket,
            _guard: PendingGuard {
                connection: self.clone(),
                direction,
            },
            deadline,
            observation_deadline: if observation { requested } else { None },
            observation_immediate: observation && timeout == Some(0),
        })
    }
    fn drain_closed(&self) {
        let transport = {
            let Ok(mut state) = self.state.try_lock() else {
                return;
            };
            if !state.closing || state.pending != 0 {
                return;
            }
            state
                .socket
                .as_mut()
                .and_then(|physical| physical.resource().stream.as_ref().map(Arc::clone))
        };
        let released = transport
            .as_ref()
            .is_none_or(|transport| transport.retire_step());
        drop(transport); // No copied transport remains when wrapper is removed.
        if !released {
            return;
        }
        let physical = {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            if state.closing
                && state.pending == 0
                && state
                    .socket
                    .as_mut()
                    .is_some_and(|physical| physical.resource().has_exclusive_transport())
            {
                state.retiring_socket = true;
                state.socket.take()
            } else {
                None
            }
        };
        if let Some(physical) = physical {
            // Drop outside the lock. Only this owner may publish its completion.
            // If it unwinds, custody remains visible and the close cannot succeed.
            drop(physical);
            self.state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .retiring_socket = false;
        }
        self.release_retiring_if_done();
        self.changed.notify_waiters();
    }
    fn finish(&self, direction: usize) {
        {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            state.pending -= 1;
            state.busy[direction] = false;
            if direction == 0 {
                // A cancelled future can drop while the socket wait is suspended.
                self.waiting_for_readable.store(false, Ordering::Relaxed);
            }
            #[cfg(feature = "development-read-witness")]
            if direction == 0 {
                // This guard belongs to the original connection and retires
                // before another same-direction guard can be admitted.
                state.retired_read_delivered = state.delivered_read;
            }
        }
        self.drain_closed();
        self.changed.notify_waiters();
    }
    pub(crate) fn abort(&self, reason: StreamErrorCode) {
        // Registration closes before the provider walks its original sockets.
        // A broker denial in this interval belongs to the retired generation.
        let reason = if reason == StreamErrorCode::Denied && self.call.provider_retired() {
            StreamErrorCode::Revoked
        } else {
            reason
        };
        self.stop(Some(reason));
    }
    fn stop(&self, reason: Option<StreamErrorCode>) {
        // SAME registry slot takes strong custody before admission closes.
        // Refusal never fabricates a release: original physical Drop still
        // follows its same mode-specific quarantine contract.
        if !self.registry.retain(self) {
            // Registry teardown/missing identity cannot become an ordinary
            // release. Move the SAME full original owner into its original
            // paid client quarantine; no callbacks or Drop under state lock.
            let physical = {
                let mut state = self
                    .state
                    .lock()
                    .unwrap_or_else(std::sync::PoisonError::into_inner);
                state.closing = true;
                state.quarantined = true;
                state.failure = Some(StreamErrorCode::Uncertain);
                state.socket.take()
            };
            self.call.io().stop_handle().stop();
            if let Some(physical) = physical {
                physical.quarantine_with_connection(self.clone());
            }
            self.changed.notify_waiters();
            return;
        }
        {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            state.closing = true;
            if state.failure.is_none() {
                state.failure = reason;
            }
        }
        self.call.io().stop_handle().stop();
        self.drain_closed();
        self.changed.notify_waiters();
    }
    fn observe(&self) -> StreamObservation {
        let state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let phase = if state.closing {
            if state.has_physical_socket() {
                StreamState::Stopping
            } else if state.failure.is_some() {
                StreamState::Failed
            } else {
                StreamState::Closed
            }
        } else {
            match (state.read_eof, state.write_shut) {
                (false, false) => StreamState::Open,
                (true, false) => StreamState::ReadEof,
                (false, true) => StreamState::WriteShut,
                (true, true) => StreamState::ReadEofWriteShut,
            }
        };
        StreamObservation {
            state: phase,
            accepted_write_bytes: state.accepted_write,
            delivered_read_bytes: state.delivered_read,
            application_write_attempted: state.attempted_write,
        }
    }
    pub(crate) fn usage(&self) -> Result<StreamUsage, StreamError> {
        let state = self.state.try_lock().map_err(crate::snapshot_lock_error)?;
        Ok(StreamUsage {
            owners: 1,
            opening_owners: 0,
            connections: usize::from(state.has_physical_socket()),
            pending_operations: state.pending,
            waiting_reads: usize::from(self.waiting_for_readable.load(Ordering::Relaxed)),
            retained_chunks: self.transfer.outstanding_chunks(),
            #[cfg(any(test, feature = "development-outbound"))]
            input_budget_bytes: self.transfer.accepted_input_bytes(),
            accepted_write_bytes: state.accepted_write,
            delivered_read_bytes: state.delivered_read,
            #[cfg(feature = "development-read-witness")]
            read_admissions: state.read_admissions,
            #[cfg(feature = "development-read-witness")]
            pending_reads: u8::from(state.busy[0]),
            #[cfg(feature = "development-read-witness")]
            retired_read_delivered_bytes: state.retired_read_delivered,
            retired: false,
        })
    }
    async fn authorize(
        &self,
        operation: &str,
        cost: CapabilityCallCost,
    ) -> Result<ProviderCall, StreamError> {
        let result: Result<ProviderCall, StreamError> = async {
            let prepared = self.scope.with_session(|session| {
                session.prepare_owned_dispatch(
                    STREAM_CAPABILITY,
                    operation,
                    ResourceTarget::Stream {
                        endpoint: &self.endpoint,
                    },
                    &[],
                    cost,
                )
            })?;
            prepared
                .dispatch(|call| {
                    call.require_host_mode()?;
                    Ok::<_, latent_core::PlatformError>(call)
                })
                .await?
                .map_err(Into::into)
        }
        .await;
        result.map_err(|failure| {
            self.abort(failure.code);
            self.terminal_error(failure)
        })
    }
    fn terminal_error(&self, mut failure: StreamError) -> StreamError {
        let state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        failure.code = state.failure.unwrap_or(failure.code);
        failure.uncertain(state.attempted_write)
    }
    async fn wait<F: Future>(
        &self,
        pending: &Pending,
        call_deadline: Instant,
        future: F,
    ) -> Result<F::Output, StreamError> {
        let deadline = pending.deadline.min(call_deadline);
        let operation = wait_current(self.call.io(), deadline, future);
        tokio::pin!(operation);
        // Keep the accepted operation pinned across idle checks. Only positive
        // bytes can move last_progress. Neither a timer tick nor a readiness
        // wakeup restarts I/O or extends the absolute or requested deadline.
        loop {
            let idle = self.current_idle_deadline()?;
            tokio::select! {
                biased;
                () = tokio::time::sleep_until(idle.into()), if idle < deadline => {}
                result = &mut operation => {
                    let value = result.map_err(StreamError::from)?;
                    self.current_idle_deadline()?;
                    return Ok(value);
                }
            }
        }
    }
    fn current_idle_deadline(&self) -> Result<Instant, StreamError> {
        let state = self
            .state
            .lock()
            .map_err(|_| error(StreamErrorCode::Exhausted))?;
        let idle = state.last_progress + self.idle;
        if Instant::now() >= idle {
            return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write));
        }
        Ok(idle)
    }
    async fn connect_handoff_current(&self) -> Result<(), StreamError> {
        let io = self.call.io();
        let deadline = self.deadline.min(io.deadline());
        // Retry only the broker's exact transient bookkeeping contention;
        // recheck the same call under its original deadline and stop signal.
        recheck_io(io, deadline).await.map_err(StreamError::from)?;
        let state = self
            .state
            .lock()
            .map_err(|_| error(StreamErrorCode::Exhausted))?;
        if state.closing {
            return Err(
                error(state.failure.unwrap_or(StreamErrorCode::InvalidState))
                    .uncertain(state.attempted_write),
            );
        }
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write));
        }
        Ok(())
    }
    // A readiness observation retains its original connect and operation
    // authorities through audit and the original deadlines.
    fn try_original_call_current(
        &self,
        pending: &Pending,
        call: &mut ProviderCall,
    ) -> Result<bool, StreamError> {
        let io = self.call.io();
        let call_deadline = call.deadline();
        io.checkpoint().map_err(StreamError::from)?;
        if Instant::now() >= pending.deadline.min(call_deadline).min(io.deadline()) {
            return Err(error(StreamErrorCode::Timeout));
        }
        // The operation is authorized independently of the original connect
        // call. Both accepted owners must remain current for a nonterminal
        // handoff; neither check mints or replaces authority.
        if !authority_current(
            io.recheck_authority()
                .and_then(|()| call.recheck_authority()),
        )? {
            return Ok(false);
        }
        io.checkpoint().map_err(StreamError::from)?;
        let state = self
            .state
            .lock()
            .map_err(|_| error(StreamErrorCode::Exhausted))?;
        if state.closing {
            return Err(
                error(state.failure.unwrap_or(StreamErrorCode::InvalidState))
                    .uncertain(state.attempted_write),
            );
        }
        if Instant::now() >= pending.deadline.min(call_deadline).min(io.deadline()) {
            return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write));
        }
        Ok(true)
    }

    // Only bookkeeping contention may delay an already observed result. Each
    // attempt rechecks both accepted authorities, without replaying I/O.
    async fn original_call_current_wait(
        &self,
        pending: &Pending,
        call: &mut ProviderCall,
    ) -> Result<(), StreamError> {
        let io = self.call.io();
        let deadline = pending.deadline.min(call.deadline()).min(io.deadline());
        io.wait_for(current_until(
            || {
                io.recheck_authority()?;
                call.recheck_authority()
            },
            deadline,
        ))
        .await
        .map_err(StreamError::from)?
        .map_err(StreamError::from)?;
        let state = self
            .state
            .lock()
            .map_err(|_| error(StreamErrorCode::Exhausted))?;
        if state.closing {
            return Err(
                error(state.failure.unwrap_or(StreamErrorCode::InvalidState))
                    .uncertain(state.attempted_write),
            );
        }
        if Instant::now() >= deadline.min(state.last_progress + self.idle) {
            return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write));
        }
        Ok(())
    }

    async fn confirm_no_progress(
        &self,
        pending: &Pending,
        call: &mut ProviderCall,
    ) -> Result<(), StreamError> {
        let outcome = match self.audit_ref(call, true).await {
            Ok(()) => self.original_call_current_wait(pending, call).await,
            Err(failure) => Err(failure),
        };
        outcome.map_err(|failure| {
            self.abort(failure.code);
            self.terminal_error(failure)
        })
    }

    async fn complete_readiness_observation(
        &self,
        pending: Pending,
        call: ProviderCall,
        success: bool,
    ) -> Result<(), StreamError> {
        let mut flight = ReadinessFlight {
            call,
            pending,
            connection: self.clone(),
            settled: false,
        };
        let result = match self.audit_ref(&mut flight.call, success).await {
            Ok(()) => {
                self.original_call_current_wait(&flight.pending, &mut flight.call)
                    .await
            }
            Err(failure) => Err(failure),
        };
        if let Err(failure) = result {
            self.abort(failure.code);
            flight.settled = true;
            return Err(self.terminal_error(failure));
        }
        flight.settled = true;
        Ok(())
    }

    async fn audit(&self, mut call: ProviderCall, success: bool) -> Result<(), StreamError> {
        self.audit_ref(&mut call, success).await
    }
    async fn audit_ref(&self, call: &mut ProviderCall, success: bool) -> Result<(), StreamError> {
        call.record_provider_outcome(if success {
            AuditProviderOutcome::HostCompleted
        } else {
            AuditProviderOutcome::Unknown
        })?;
        #[cfg(test)]
        self.test_wait_write_gate(TestWritePoint::AuditPending)
            .await;
        #[cfg(test)]
        if self
            .fail_audit_once
            .swap(false, std::sync::atomic::Ordering::AcqRel)
        {
            return Err(error(StreamErrorCode::Uncertain)
                .uncertain(self.observe().application_write_attempted));
        }
        if call.finish_audit().await == CapabilityAuditDurability::OutcomeUnknown {
            return Err(error(StreamErrorCode::Uncertain)
                .uncertain(self.observe().application_write_attempted));
        }
        Ok(())
    }
}

impl Handle {
    fn read_with<T: Send + 'static>(
        &self,
        maximum: usize,
        timeout: Option<u32>,
        received: fn(Option<IoOutputChunk>) -> T,
        would_block: Option<fn() -> T>,
    ) -> StreamOperation<T> {
        if maximum == 0 || maximum > MAXIMUM_CHUNK_BYTES {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        let connection = self.connection.clone();
        let prepared = self.connection.call.prepare_io_future_with(
            move |(pending, buffer): (Pending, IoTransferBuffer)| async move {
                let call = connection
                    .authorize("read", CapabilityCallCost::new(maximum))
                    .await?;
                connection.scope.charge_transfer(maximum)?;
                let mut flight = ReadFlight {
                    buffer: Some(buffer),
                    output: None,
                    call,
                    pending,
                    connection: connection.clone(),
                    consumed: false,
                    handoff_pending: false,
                };
                let deadline = flight.call.deadline();
                let result = {
                    let pending = &flight.pending;
                    let buffer = flight.buffer.as_mut().expect("original read buffer");
                    let call = &mut flight.call;
                    let consumed = &mut flight.consumed;
                    connection
                        .wait(pending, deadline, async {
                            loop {
                                recheck_provider(call).await?;
                                let destination = buffer.spare_mut()?;
                                let result = if would_block.is_some() {
                                    pending
                                        .socket
                                        .read_now(destination, pending.deadline.min(deadline))
                                } else {
                                    pending
                                        .socket
                                        .try_read(destination, pending.deadline.min(deadline))
                                };
                                match result {
                                    Ok(None) if would_block.is_some() => break Ok(None),
                                    Ok(None) => {
                                        connection
                                            .waiting_for_readable
                                            .store(true, Ordering::Relaxed);
                                        let ready = pending.socket.readable().await;
                                        connection
                                            .waiting_for_readable
                                            .store(false, Ordering::Relaxed);
                                        ready.map_err(|_| error(StreamErrorCode::IoFailed))?;
                                    }
                                    Ok(Some(count)) => {
                                        // wait() performs another authority check after
                                        // this return. Record consumption before it can
                                        // suspend, fail, or be abandoned.
                                        *consumed = count != 0;
                                        #[cfg(test)]
                                        connection
                                            .test_wait_write_gate(TestWritePoint::ReadConsumed)
                                            .await;
                                        break Ok(Some(count));
                                    }
                                    Err(error) => break Err(error),
                                }
                            }
                        })
                        .await
                        .and_then(|value| value)
                };
                let count = match result {
                    Ok(Some(count)) => count,
                    Ok(None) => {
                        connection
                            .confirm_no_progress(&flight.pending, &mut flight.call)
                            .await?;
                        return Ok(would_block.expect("immediate read result")());
                    }
                    Err(failure) => {
                        connection.abort(failure.code);
                        flight.consumed = false;
                        connection.audit_ref(&mut flight.call, false).await?;
                        return Err(connection.terminal_error(failure));
                    }
                };
                {
                    let mut state = connection
                        .state
                        .lock()
                        .unwrap_or_else(std::sync::PoisonError::into_inner);
                    state.read_eof |= count == 0;
                    state.delivered_read += count as u64;
                    if count != 0 {
                        state.last_progress = Instant::now();
                    }
                }
                flight
                    .buffer
                    .as_mut()
                    .expect("original read buffer")
                    .advance_written(count)?;
                if count != 0 {
                    flight.output = Some(
                        flight
                            .buffer
                            .take()
                            .expect("original read buffer")
                            .finish()?,
                    );
                }
                if let Err(failure) = connection.audit_ref(&mut flight.call, true).await {
                    if flight.consumed {
                        connection.abort(failure.code);
                        flight.consumed = false;
                    }
                    return Err(failure);
                }
                // Audit can suspend after bytes or EOF have already been
                // observed. Do not hand that result to the caller if either
                // original authority or deadline changed in the meantime.
                // EOF also needs custody while the new handoff check waits.
                flight.handoff_pending = true;
                if let Err(failure) = connection
                    .original_call_current_wait(&flight.pending, &mut flight.call)
                    .await
                {
                    connection.abort(failure.code);
                    flight.consumed = false;
                    flight.handoff_pending = false;
                    return Err(connection.terminal_error(failure));
                }
                flight.consumed = false;
                flight.handoff_pending = false;
                Ok(received(flight.output.take()))
            },
        )?;
        let pending = self.connection.pending(0, timeout)?;
        if would_block.is_some() {
            pending.socket.require_immediate_tcp()?;
        }
        let window = self.connection.scope.reserve_bound_chunk(maximum * 2)?;
        let mut buffer = self.connection.transfer.output_buffer(maximum)?;
        buffer.retain_stream_owner(
            ChunkOwner {
                _connection: self.connection.clone(),
                #[cfg(all(test, unix))]
                _drop_tail: self.connection.take_chunk_drop_tail(),
            },
            window,
        )?;
        let future = prepared.finish((pending, buffer));
        #[cfg(feature = "development-read-witness")]
        {
            let mut state = self
                .connection
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            // The fully constructed future still owns its original guard and
            // cannot be polled or dropped before it is returned. Three is a
            // sentinel: wraparound cannot manufacture a second read.
            state.read_admissions = state.read_admissions.saturating_add(1).min(3);
        }
        Ok(future)
    }
    fn write_with<T: Send + 'static>(
        &self,
        maximum: usize,
        timeout: Option<u32>,
        produce: &mut dyn FnMut() -> Result<Vec<u8>, latent_core::PlatformError>,
        written: fn(u32) -> T,
        would_block: Option<fn() -> T>,
    ) -> StreamOperation<T> {
        if maximum == 0 || maximum > MAXIMUM_CHUNK_BYTES {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        let connection = self.connection.clone();
        let prepared = self.connection.call.prepare_io_future_with(
            move |(pending, input, cost): (Pending, WriteInput, CapabilityCallCost)| async move {
                let call = connection.authorize("write", cost).await?;
                connection
                    .scope
                    .charge_transfer(input.input.as_ref().len())?;
                let mut flight = WriteFlight {
                    input,
                    call,
                    pending,
                    connection: connection.clone(),
                    possible: false,
                    accepted: 0,
                    accounted: false,
                };
                let deadline = flight.call.deadline();
                let result = {
                    let pending = &flight.pending;
                    let input = &flight.input.input;
                    let call = &mut flight.call;
                    let possible = &mut flight.possible;
                    let accepted = &mut flight.accepted;
                    connection
                        .wait(pending, deadline, async {
                            loop {
                                recheck_provider(call).await?;
                                #[cfg(test)]
                                connection
                                    .test_wait_write_gate(TestWritePoint::BeforeDispatch)
                                    .await;
                                connection
                                    .state
                                    .lock()
                                    .unwrap_or_else(std::sync::PoisonError::into_inner)
                                    .attempted_write = true;
                                // From this point a panic or dropped future cannot
                                // prove that the original write had no effect.
                                *possible = true;
                                let transfer = || {
                                    if would_block.is_some() {
                                        pending.socket.write_now(
                                            input.as_ref(),
                                            pending.deadline.min(deadline),
                                        )
                                    } else {
                                        pending.socket.try_write(
                                            input.as_ref(),
                                            pending.deadline.min(deadline),
                                        )
                                    }
                                };
                                #[cfg(test)]
                                let result = if connection
                                    .write_none_once
                                    .swap(false, std::sync::atomic::Ordering::AcqRel)
                                {
                                    Ok(None) // Synthetic definite-no-dispatch port.
                                } else {
                                    transfer()
                                };
                                #[cfg(not(test))]
                                let result = transfer();
                                match result {
                                    Ok(None) => {
                                        // Each supported transport returns None only
                                        // after proving no application bytes accepted.
                                        *possible = false;
                                        #[cfg(test)]
                                        connection
                                            .test_wait_write_gate(TestWritePoint::NoProgress)
                                            .await;
                                        if would_block.is_some() {
                                            break Ok(None);
                                        }
                                        pending
                                            .socket
                                            .writable()
                                            .await
                                            .map_err(|_| error(StreamErrorCode::IoFailed))?;
                                    }
                                    Ok(Some(count)) => {
                                        *accepted = u32::try_from(count).expect("bounded chunk");
                                        // Flush only this accepted plaintext prefix.
                                        // No new write or retry occurs while waiting.
                                        loop {
                                            recheck_provider(call).await?;
                                            if pending
                                                .socket
                                                .flush_pending(pending.deadline.min(deadline))?
                                            {
                                                break;
                                            }
                                            #[cfg(test)]
                                            connection
                                                .test_wait_write_gate(TestWritePoint::FlushPending)
                                                .await;
                                            pending
                                                .socket
                                                .writable()
                                                .await
                                                .map_err(|_| error(StreamErrorCode::IoFailed))?;
                                        }
                                        break Ok(Some(count));
                                    }
                                    Err(error) => {
                                        *accepted = error.accepted_prefix_bytes;
                                        break Err(error);
                                    }
                                }
                            }
                        })
                        .await
                        .and_then(|value| value)
                };
                let count = match result {
                    Ok(None) => {
                        connection
                            .confirm_no_progress(&flight.pending, &mut flight.call)
                            .await?;
                        return Ok(would_block.expect("immediate write result")());
                    }
                    Ok(Some(count)) if count != 0 => count,
                    Ok(Some(_)) => {
                        connection.abort(StreamErrorCode::IoFailed);
                        connection.audit_ref(&mut flight.call, false).await?;
                        return Err(error(StreamErrorCode::IoFailed).uncertain(true));
                    }
                    Err(mut failure) => {
                        failure.accepted_prefix_bytes =
                            failure.accepted_prefix_bytes.max(flight.accepted);
                        flight.record_accepted(failure.accepted_prefix_bytes);
                        connection.abort(failure.code);
                        let audit = connection.audit_ref(&mut flight.call, false).await;
                        let mut failure = connection.terminal_error(failure);
                        if let Err(audit) = audit {
                            // A later audit error cannot erase the original transport's progress.
                            failure.code = audit.code;
                            failure = failure.uncertain(audit.may_have_applied);
                        }
                        return Err(failure);
                    }
                };
                flight.record_accepted(u32::try_from(count).expect("bounded chunk"));
                if let Err(mut failure) = connection.audit_ref(&mut flight.call, true).await {
                    failure.accepted_prefix_bytes = u32::try_from(count).expect("bounded chunk");
                    connection.abort(failure.code);
                    return Err(failure.uncertain(true));
                }
                // Audit may suspend after this prefix has reached the original
                // transport. A stale completion keeps the accepted count and
                // uncertainty while fencing that same connection.
                if let Err(mut failure) = connection
                    .original_call_current_wait(&flight.pending, &mut flight.call)
                    .await
                {
                    failure.accepted_prefix_bytes = u32::try_from(count).expect("bounded chunk");
                    connection.abort(failure.code);
                    flight.possible = false;
                    return Err(connection.terminal_error(failure).uncertain(true));
                }
                flight.possible = false;
                Ok(written(u32::try_from(count).expect("bounded chunk")))
            },
        )?;
        let pending = self.connection.pending(1, timeout)?;
        if would_block.is_some() {
            pending.socket.require_immediate_tcp()?;
        }
        let window = self.connection.scope.reserve_chunk(maximum)?;
        let input = WriteInput {
            input: self.connection.transfer.input_with(maximum, produce)?,
            #[cfg(all(test, unix))]
            _write_tail: self.connection.take_write_drop_tail(),
            _window: window,
            _connection: self.connection.clone(),
        };
        if would_block.is_some() && input.input.as_ref().is_empty() {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        let cost = CapabilityCallCost::new(0)
            .with_typed_input_bytes(input.input.as_ref().len())
            .with_typed_request_digest(CapabilityRequestDigest::from_parts(&[input
                .input
                .as_ref()])?);
        Ok(prepared.finish((pending, input, cost)))
    }
}

impl OutboundStream for Handle {
    fn read(&self, maximum: usize, timeout: Option<u32>) -> StreamOperation<Option<IoOutputChunk>> {
        self.read_with(maximum, timeout, std::convert::identity, None)
    }
    fn try_read(&self, maximum: usize) -> StreamOperation<StreamReadResult> {
        self.read_with(
            maximum,
            None,
            |chunk| chunk.map_or(StreamReadResult::Eof, StreamReadResult::Bytes),
            Some(|| StreamReadResult::WouldBlock),
        )
    }
    fn try_write_from(
        &self,
        maximum: usize,
        produce: &mut dyn FnMut() -> Result<Vec<u8>, latent_core::PlatformError>,
    ) -> StreamOperation<StreamWriteResult> {
        self.write_with(
            maximum,
            None,
            produce,
            StreamWriteResult::Written,
            Some(|| StreamWriteResult::WouldBlock),
        )
    }
    fn write_from(
        &self,
        maximum: usize,
        timeout: Option<u32>,
        produce: &mut dyn FnMut() -> Result<Vec<u8>, latent_core::PlatformError>,
    ) -> StreamOperation<u32> {
        self.write_with(maximum, timeout, produce, std::convert::identity, None)
    }
    fn write(
        &self,
        bytes: Vec<u8>,
        timeout: Option<u32>,
    ) -> Result<IoFuture<'static, Result<u32, StreamError>>, StreamError> {
        let maximum = bytes.capacity();
        let mut bytes = Some(bytes);
        self.write_from(maximum, timeout, &mut || {
            Ok(bytes.take().expect("single producer"))
        })
    }
    fn ready(
        &self,
        interest: StreamInterest,
        timeout: Option<u32>,
    ) -> Result<IoFuture<'static, Result<StreamReadiness, StreamError>>, StreamError> {
        let connection = self.connection.clone();
        let prepared =
            self.connection
                .call
                .prepare_io_future_with(move |pending: Pending| async move {
                    let mut call = connection
                        .authorize("ready", CapabilityCallCost::new(0))
                        .await?;
                    let selected = match interest {
                        StreamInterest::Readable => Interest::READABLE,
                        StreamInterest::Writable => Interest::WRITABLE,
                        StreamInterest::Either => Interest::READABLE | Interest::WRITABLE,
                    };
                    if matches!(interest, StreamInterest::Readable | StreamInterest::Either)
                        && pending.socket.buffered_readable()?
                    {
                        connection.complete_readiness_observation(pending, call, true).await?;
                        return Ok(StreamReadiness {
                            readable: true,
                            writable: false,
                        });
                    }
                    let call_deadline = call.deadline();
                    let lifetime = pending.deadline.min(call_deadline).min(connection.call.io().deadline());
                    let mut sample_busy = false;
                    let result = if pending.observation_immediate {
                        async {
                            connection.original_call_current_wait(&pending, &mut call).await?;
                            let ready = pending.socket.ready_now(selected).inspect_err(|failure| {
                                sample_busy = failure.code == StreamErrorCode::Exhausted;
                            })?;
                            connection.original_call_current_wait(&pending, &mut call).await?;
                            Ok(ready)
                        }.await
                    } else if let Some(observation) = pending.observation_deadline.filter(|value| *value < lifetime) {
                        if Instant::now() >= observation {
                            connection.original_call_current_wait(&pending, &mut call).await.map(|()| None)
                        } else {
                            tokio::select! {
                                biased;
                                value = connection.wait(&pending, call_deadline, pending.socket.ready(selected)) => {
                                    value.and_then(|value| value.map(Some).map_err(|_| error(StreamErrorCode::IoFailed)))
                                }
                                () = tokio::time::sleep_until(observation.into()) => {
                                    connection.original_call_current_wait(&pending, &mut call).await.map(|()| None)
                                }
                            }
                        }
                    } else {
                        connection.wait(&pending, call_deadline, pending.socket.ready(selected))
                            .await
                            .and_then(|value| value.map(Some).map_err(|_| error(StreamErrorCode::IoFailed)))
                    };
                    match result {
                        Ok(Some(ready)) => {
                            connection.complete_readiness_observation(pending, call, true).await?;
                            Ok(StreamReadiness {
                                readable: ready.is_readable() || ready.is_read_closed(),
                                writable: ready.is_writable() || ready.is_write_closed(),
                            })
                        }
                        Ok(None) => {
                            connection.complete_readiness_observation(pending, call, false).await?;
                            Err(error(StreamErrorCode::Timeout)
                                .uncertain(connection.observe().application_write_attempted))
                        }
                        Err(failure) if sample_busy => {
                            connection.complete_readiness_observation(pending, call, false).await?;
                            Err(failure.uncertain(connection.observe().application_write_attempted))
                        }
                        Err(failure) => {
                            connection.abort(failure.code);
                            connection.audit(call, false).await?;
                            Err(failure.uncertain(connection.observe().application_write_attempted))
                        }
                    }
                })?;
        let pending = self.connection.pending(2, timeout)?;
        Ok(prepared.finish(pending))
    }
    fn inspect(&self) -> StreamObservation {
        self.connection.observe()
    }
    fn shutdown(
        &self,
        how: StreamShutdown,
    ) -> Result<IoFuture<'static, Result<StreamObservation, StreamError>>, StreamError> {
        if how == StreamShutdown::Receive
            || (how == StreamShutdown::Send
                && self.connection.endpoint.transport
                    == latent_policy::capability::StreamTransport::HostTls)
        {
            return Err(error(StreamErrorCode::Unsupported));
        }
        let connection = self.connection.clone();
        let prepared =
            self.connection
                .call
                .prepare_io_future_with(move |pending: Pending| async move {
                    let mut call = connection
                        .authorize("shutdown", CapabilityCallCost::new(0))
                        .await?;
                    let current = connection
                        .wait(&pending, call.deadline(), recheck_provider(&mut call))
                        .await
                        .and_then(|value| value.map_err(Into::into));
                    if let Err(failure) = current {
                        connection.abort(failure.code);
                        connection.audit(call, false).await?;
                        return Err(connection.terminal_error(failure));
                    }
                    let mut send_flight = SendShutdownFlight {
                        connection: connection.clone(),
                        possible: false,
                    };
                    if how == StreamShutdown::Both {
                        connection.stop(None);
                    } else {
                        let result = connection
                            .wait(&pending, call.deadline(), async {
                                loop {
                                    recheck_provider(&mut call).await?;
                                    // From this boundary a panic, cancellation
                                    // or later authority failure cannot prove
                                    // that the original FIN was not sent.
                                    send_flight.possible = true;
                                    match pending
                                        .socket
                                        .shutdown_send(pending.deadline.min(call.deadline()))
                                    {
                                        Ok(Some(())) => break Ok::<_, StreamError>(()),
                                        Ok(None) => send_flight.possible = false,
                                        Err(failure) => break Err(failure),
                                    }
                                    pending
                                        .socket
                                        .writable()
                                        .await
                                        .map_err(|_| error(StreamErrorCode::IoFailed))?;
                                }
                            })
                            .await
                            .and_then(|value| value);
                        if let Err(failure) = result {
                            connection.abort(failure.code);
                            send_flight.possible = false;
                            let failure = match connection.audit_ref(&mut call, false).await {
                                Ok(()) => failure,
                                Err(audit) => audit,
                            };
                            return Err(connection.terminal_error(failure));
                        }
                        connection
                            .state
                            .lock()
                            .unwrap_or_else(std::sync::PoisonError::into_inner)
                            .write_shut = true;
                    }
                    let completion = match connection.audit_ref(&mut call, true).await {
                        Ok(()) if how == StreamShutdown::Send => {
                            connection
                                .original_call_current_wait(&pending, &mut call)
                                .await
                        }
                        result => result,
                    };
                    if let Err(failure) = completion {
                        if send_flight.possible {
                            connection.abort(failure.code);
                            send_flight.possible = false;
                            return Err(connection.terminal_error(failure));
                        }
                        return Err(failure);
                    }
                    drop(pending);
                    let observation = connection.observe();
                    send_flight.possible = false;
                    Ok(observation)
                })?;
        // Full abort must be available while a write is held or after the
        // send half has closed. It still has one prepaid control owner; no
        // new write/send-shutdown can start while that control is pending.
        let direction = if how == StreamShutdown::Both { 3 } else { 1 };
        let pending = self.connection.pending(direction, None)?;
        Ok(prepared.finish(pending))
    }
    fn close(self: Box<Self>) -> IoFuture<'static, Result<StreamObservation, StreamError>> {
        let connection = self.connection.clone();
        let prepared =
            connection
                .call
                .prepare_io_future_with(move |connection: ConnectionOwner| async move {
                    let call = connection
                        .authorize("close", CapabilityCallCost::new(0))
                        .await?;
                    let deadline = connection.deadline.min(call.deadline());
                    let quarantined = loop {
                        let changed = connection.changed.notified();
                        tokio::pin!(changed);
                        changed.as_mut().enable();
                        // A reader may hold the state while observing custody. Only
                        // the original socket's physical retirement completes close.
                        let busy = match connection.state.try_lock() {
                            Ok(state) if state.pending == 0 && !state.has_physical_socket() => {
                                break state.quarantined;
                            }
                            Ok(_) => false,
                            Err(std::sync::TryLockError::WouldBlock) => true,
                            Err(failure) => return Err(crate::snapshot_lock_error(failure)),
                        };
                        let wait = async {
                            if busy {
                                tokio::time::sleep(Duration::from_millis(1)).await;
                            } else {
                                changed.await;
                            }
                        };
                        if tokio::time::timeout_at(deadline.into(), wait)
                            .await
                            .is_err()
                        {
                            let attempted_write = connection
                                .state
                                .try_lock()
                                .map_or(true, |state| state.attempted_write);
                            return Err(
                                error(StreamErrorCode::Uncertain).uncertain(attempted_write)
                            );
                        }
                    };
                    if quarantined {
                        connection.audit(call, false).await?;
                        return Err(error(StreamErrorCode::Uncertain)
                            .uncertain(connection.observe().application_write_attempted));
                    }
                    connection.audit(call, true).await?;
                    Ok(connection.observe())
                });
        connection.stop(None);
        drop(self);
        match prepared {
            Ok(prepared) => prepared.finish(connection),
            Err(error) => IoFuture::failed(error.into()),
        }
    }
}
impl Drop for Handle {
    fn drop(&mut self) {
        if !self
            .connection
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .closing
        {
            self.connection.abort(StreamErrorCode::Cancelled);
        }
    }
}
pub(crate) fn network_error(error: NetworkError) -> StreamError {
    crate::error(match error {
        NetworkError::InvalidConfiguration => StreamErrorCode::InvalidInput,
        NetworkError::PermissionDenied => StreamErrorCode::Denied,
        NetworkError::DnsFailed => StreamErrorCode::DnsFailed,
        NetworkError::DeadlineExceeded => StreamErrorCode::Timeout,
        NetworkError::ResourceExhausted => StreamErrorCode::Exhausted,
        NetworkError::Closed => StreamErrorCode::Revoked,
    })
}

// The controls read the original registered descriptor after real TLS I/O.
#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
impl Connection {
    pub(crate) fn host_socket_buffer_sizes(&self) -> (usize, usize) {
        let mut state = self.state.lock().unwrap();
        let physical = state.socket.as_mut().expect("registered socket").resource();
        let tcp = physical
            .stream
            .as_ref()
            .unwrap()
            .host_tcp()
            .expect("host TCP reference");
        let socket = socket2::SockRef::from(tcp.as_ref());
        (
            socket.send_buffer_size().unwrap(),
            socket.recv_buffer_size().unwrap(),
        )
    }

    pub(crate) fn kernel_reference_identity(&self) -> [u64; 3] {
        use std::os::fd::AsRawFd;
        let mut state = self.state.lock().unwrap();
        let socket = state.socket.as_mut().unwrap().resource();
        let tcp = socket
            .stream
            .as_ref()
            .expect("live socket transport")
            .host_tcp()
            .expect("historical ordinary-socket identity only");
        let (local, peer) = (tcp.local_addr().unwrap(), tcp.peer_addr().unwrap());
        assert_eq!(local.ip(), std::net::Ipv4Addr::LOCALHOST);
        assert_eq!(peer.ip(), std::net::Ipv4Addr::LOCALHOST);
        let link = std::fs::read_link(format!("/proc/self/fd/{}", tcp.as_raw_fd())).unwrap();
        let inode = link
            .to_str()
            .unwrap()
            .strip_prefix("socket:[")
            .unwrap()
            .strip_suffix(']')
            .unwrap()
            .parse::<u64>()
            .unwrap();
        [u64::from(local.port()), u64::from(peer.port()), inode]
    }
}

#[cfg(all(test, unix, feature = "development-read-witness"))]
mod read_witness_tests {
    use super::*;
    use crate::tests::{config, fixture::Fixture};
    use latent_capabilities::broker::network::{OutboundStreamInvoker, StreamConnectRequest};
    use tokio::{io::AsyncWriteExt, net::TcpListener};

    #[tokio::test]
    async fn first_read_retirement_and_constructed_second_read_are_distinct() {
        tokio::time::timeout(Duration::from_secs(8), async {
            let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let mut config = config();
            config.destinations[0].endpoint.port = listener.local_addr().unwrap().port();
            let fixture = Fixture::new(config);
            let request = StreamConnectRequest {
                endpoint: fixture.provider.inner.config.destinations[0]
                    .endpoint
                    .clone(),
                timeout_millis: None,
            };
            let (release, held) = tokio::sync::oneshot::channel();
            let peer = tokio::spawn(async move {
                let (mut socket, _) = listener.accept().await.unwrap();
                socket.write_all(b"p").await.unwrap();
                held.await.unwrap();
                socket.write_all(b"ong").await.unwrap();
                socket.shutdown().await.unwrap();
            });
            let (session, control) = fixture.session(5000);
            let stream = fixture
                .provider
                .start(&session, request)
                .unwrap()
                .await
                .unwrap();
            let connection = fixture
                .provider
                .inner
                .connections
                .snapshot(0)
                .unwrap()
                .unwrap();
            let first = stream.read(4, None).unwrap();

            // Synthetic staging reproduces the old ambiguous post-byte snapshot
            // while the actual first guard remains held. It is not guest evidence.
            {
                let mut state = connection.state.lock().unwrap();
                assert_eq!(state.delivered_read, 0);
                state.delivered_read = 1;
            }
            let staged = fixture.provider.usage().unwrap();
            assert_eq!(
                (staged.delivered_read_bytes, staged.pending_operations),
                (1, 1)
            );
            assert_eq!(
                (
                    staged.read_admissions,
                    staged.retired_read_delivered_bytes,
                    staged.pending_reads
                ),
                (1, 0, 1)
            );
            connection.state.lock().unwrap().delivered_read = 0;

            let mut first_chunk = first.await.unwrap().unwrap();
            let first_copy = first_chunk.copy_bytes().unwrap();
            assert_eq!(first_copy.as_ref(), b"p");
            drop(first_copy);
            drop(first_chunk);
            assert_eq!(connection.read_drop_starts(), 1);
            let after_first = fixture.provider.usage().unwrap();
            assert_eq!(
                (
                    after_first.read_admissions,
                    after_first.retired_read_delivered_bytes,
                    after_first.pending_reads
                ),
                (1, 1, 0)
            );

            // A real provisional guard abandoned before future construction
            // cannot be mistaken for a successfully constructed second read.
            let provisional = connection.pending(0, None).unwrap();
            let during_setup = fixture.provider.usage().unwrap();
            assert_eq!(
                (
                    during_setup.read_admissions,
                    during_setup.retired_read_delivered_bytes,
                    during_setup.pending_reads
                ),
                (1, 1, 1)
            );
            drop(provisional);
            assert_eq!(connection.read_drop_starts(), 2);
            let second = stream.read(4, None).unwrap();
            // A provisional drop cannot impersonate the original read, even
            // when the old admission/guard snapshot otherwise matches.
            assert!(!connection.original_second_read_live().unwrap());
            let after_second = fixture.provider.usage().unwrap();
            assert_eq!(
                (
                    after_second.read_admissions,
                    after_second.retired_read_delivered_bytes,
                    after_second.pending_reads
                ),
                (2, 1, 1)
            );
            release.send(()).unwrap();
            let mut second_chunk = second.await.unwrap().unwrap();
            let bytes = second_chunk.copy_bytes().unwrap();
            assert!(!bytes.is_empty() && b"ong".starts_with(bytes.as_ref()));
            drop(bytes);
            drop(second_chunk);
            assert_eq!(connection.read_drop_starts(), 3);
            let third = stream.read(1, None).unwrap();
            assert_eq!(fixture.provider.usage().unwrap().read_admissions, 3);
            drop(third);
            let fourth = stream.read(1, None).unwrap();
            assert_eq!(fixture.provider.usage().unwrap().read_admissions, 3);
            drop(fourth);
            assert_eq!(connection.read_drop_starts(), 3);
            stream.close().await.unwrap();
            drop(connection);
            peer.await.unwrap();
            drop(session);
            fixture.clean().await;
            drop(fixture);
            control.assert_native_settled();
        })
        .await
        .expect("bounded read witness control");
    }
}

#[cfg(all(test, unix))]
#[path = "connection/readiness_tests.rs"]
mod readiness_tests;
