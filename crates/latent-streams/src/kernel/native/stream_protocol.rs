//! Private operation framing for the prepaid factory, not a guest socket ABI.
//!
//! A complete selected kernel consumer and its actual original scope owner are
//! prerequisites. These bytes cannot qualify a kernel or release any owner.
//! Payloads travel in the caller's existing IoTransfer buffers, never here.

const MAGIC: u32 = 0x4c53_5354;
const VERSION: u32 = 1;
pub(super) const REQUEST_BYTES: usize = 160;
pub(super) const RESPONSE_BYTES: usize = 64;
const MAXIMUM_PAYLOAD: u32 = 16 * 1024;
// Selector on the private factory exchange. Values 1..=3 remain wake
// hints. The companion requests exact poll bits, including mask zero.
pub(super) const EXACT_POLL: u32 = 8;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub(super) enum Operation {
    Create = 1,
    Connect = 2,
    Read = 3,
    Write = 4,
    Ready = 5,
    ShutdownSend = 6,
    Close = 7,
    Retired = 8,
    FinishConnect = 9,
    DnsTcpFallback = 10,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub(super) enum Purpose {
    Tcp = 1,
    DnsUdp = 2,
    DnsTcp = 3,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub(super) enum Family {
    Ipv4 = 4,
    Ipv6 = 6,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) struct Identity {
    pub slot: u32,
    pub generation: u64,
    pub lease: u64,
}

/// No Debug/Serialize or public constructor: sealed original scope words must
/// stay private to the actual native owner, never become a receipt/grant.
pub(super) struct Scope(pub [u64; 8]);

pub(super) struct Request<'a> {
    pub operation: Operation,
    pub family: Family,
    pub identity: Identity,
    pub sequence: u64,
    pub expiry_nanos: u64,
    pub scope: &'a Scope,
    pub payload_bytes: u32,
    pub address: [u8; 16],
    pub port: u32,
    pub purpose: Purpose,
    pub interest: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Rejected {
    Identity,
    Shape,
    Operation,
    Bound,
}

impl Request<'_> {
    pub(super) fn exchange(
        &self,
        file: &mut std::fs::File,
        wire: &[u8; REQUEST_BYTES],
        input: &[u8],
        mut output: Option<&mut [u8]>,
    ) -> std::io::Result<Response> {
        use std::io::{self, IoSlice, IoSliceMut, Read, Write};

        let offered = REQUEST_BYTES + input.len();
        let sent = file.write_vectored(&[IoSlice::new(wire), IoSlice::new(input)])?;
        if sent != offered {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let mut response = [0; RESPONSE_BYTES];
        let received = match output.as_deref_mut() {
            Some(bytes) => {
                file.read_vectored(&mut [IoSliceMut::new(&mut response), IoSliceMut::new(bytes)])?
            }
            None => file.read_vectored(&mut [IoSliceMut::new(&mut response)])?,
        };
        if received < RESPONSE_BYTES {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let observed = self
            .response(&response)
            .map_err(|_| io::Error::from(io::ErrorKind::InvalidData))?;
        let copied = if output.is_some() && matches!(observed.status, Status::Complete) {
            observed.count as usize
        } else {
            0
        };
        if received != RESPONSE_BYTES + copied {
            return Err(io::ErrorKind::InvalidData.into());
        }
        Ok(observed)
    }

    pub fn encode(&self) -> Result<[u8; REQUEST_BYTES], Rejected> {
        let create = self.operation == Operation::Create;
        if (create
            && (self.identity.slot != 4 || self.identity.generation != 0 || self.sequence != 1))
            || (!create && (self.identity.slot >= 4 || self.identity.generation == 0))
            || self.identity.lease == 0
            || self.sequence == 0
            || self.expiry_nanos == 0
            || self.scope.0.contains(&0)
        {
            return Err(Rejected::Identity);
        }
        if (create && self.purpose == Purpose::DnsTcp)
            || (self.operation == Operation::DnsTcpFallback && self.purpose != Purpose::DnsTcp)
        {
            return Err(Rejected::Operation);
        }
        let data = matches!(self.operation, Operation::Read | Operation::Write);
        if (data && !(1..=MAXIMUM_PAYLOAD).contains(&self.payload_bytes))
            || (!data && self.payload_bytes != 0)
            || (self.operation == Operation::Ready
                && !(1..=3).contains(&self.interest)
                && !(self.purpose == Purpose::Tcp && (EXACT_POLL..=15).contains(&self.interest)))
            || (self.operation != Operation::Ready && self.interest != 0)
        {
            return Err(Rejected::Bound);
        }
        // The original AddressPolicy normalizes mapped IPv6 to IPv4 before
        // this private boundary. Never introduce a second spelling/family.
        let mapped = self.address[..10] == [0; 10] && self.address[10..12] == [0xff, 0xff];
        if (self.family == Family::Ipv4 && self.address[4..].iter().any(|byte| *byte != 0))
            || (self.family == Family::Ipv6 && mapped)
            || self.port > u32::from(u16::MAX)
            || (self.operation == Operation::Connect && self.port == 0)
            || (self.operation != Operation::Connect
                && (self.port != 0 || self.address.iter().any(|byte| *byte != 0)))
        {
            return Err(Rejected::Shape);
        }
        let mut wire = [0; REQUEST_BYTES];
        put32(&mut wire, 0, MAGIC);
        put32(&mut wire, 4, VERSION);
        put32(&mut wire, 8, self.operation as u32);
        put32(&mut wire, 12, self.family as u32);
        put32(&mut wire, 16, self.identity.slot);
        put64(&mut wire, 24, self.identity.generation);
        put64(&mut wire, 32, self.identity.lease);
        put64(&mut wire, 40, self.sequence);
        put64(&mut wire, 48, self.expiry_nanos);
        put32(&mut wire, 56, self.payload_bytes);
        for (index, word) in self.scope.0.iter().enumerate() {
            put64(&mut wire, 64 + index * 8, *word);
        }
        wire[128..144].copy_from_slice(&self.address);
        put32(&mut wire, 144, self.port);
        put32(&mut wire, 148, self.purpose as u32);
        put32(&mut wire, 152, self.interest);
        Ok(wire)
    }

    pub fn response(&self, wire: &[u8; RESPONSE_BYTES]) -> Result<Response, Rejected> {
        if word(wire, 0) != MAGIC
            || word(wire, 4) != VERSION
            || word(wire, 8) != self.operation as u32
            || wide(wire, 32) != self.identity.lease
            || wide(wire, 40) != self.sequence
        {
            return Err(Rejected::Identity);
        }
        let status = match word(wire, 12) {
            0 => Status::Complete,
            1 => Status::Pending,
            2 => Status::Eof,
            3 => Status::Failed,
            _ => return Err(Rejected::Shape),
        };
        let errno = word(wire, 20);
        let count = word(wire, 48);
        let ready = word(wire, 52);
        let flags = word(wire, 56);
        let identity = Identity {
            slot: word(wire, 16),
            generation: wide(wire, 24),
            lease: wide(wire, 32),
        };
        if self.operation == Operation::Create {
            // Only the original kernel allocator selects a slot/generation.
            // A failed constructor may carry its actual cleanup-only identity,
            // never a usable connection. Missing birth remains the sentinel.
            if status == Status::Complete || identity != self.identity {
                let slot_matches = match self.purpose {
                    Purpose::Tcp => identity.slot < 2,
                    Purpose::DnsUdp | Purpose::DnsTcp => (2..4).contains(&identity.slot),
                };
                if !slot_matches || identity.generation == 0 {
                    return Err(Rejected::Identity);
                }
                if status != Status::Complete && status != Status::Failed {
                    return Err(Rejected::Shape);
                }
            } else if status != Status::Failed {
                return Err(Rejected::Identity);
            }
        } else if identity != self.identity {
            return Err(Rejected::Identity);
        }
        if word(wire, 60) != self.family as u32 || flags & !1 != 0 || ready & !31 != 0 {
            return Err(Rejected::Shape);
        }
        if errno > 4095
            || (status == Status::Failed) != (errno != 0)
            || (status == Status::Pending
                && !matches!(
                    self.operation,
                    Operation::Connect
                        | Operation::FinishConnect
                        | Operation::Read
                        | Operation::Write
                        | Operation::Ready
                        | Operation::Retired
                ))
            || (status == Status::Eof
                && (self.operation != Operation::Read || self.purpose == Purpose::DnsUdp))
            || (count != 0 && !matches!(self.operation, Operation::Read | Operation::Write))
            || count > self.payload_bytes
            || (status != Status::Complete && status != Status::Failed && count != 0)
            || (ready != 0 && self.operation != Operation::Ready)
            || (self.operation == Operation::Ready
                && status == Status::Complete
                && !valid_readiness(self.interest, ready))
            || (status != Status::Complete && ready != 0)
            || (flags != 0 && self.operation != Operation::Write)
            || (status == Status::Complete
                && matches!(self.operation, Operation::Read | Operation::Write)
                && count == 0)
        {
            return Err(Rejected::Operation);
        }
        Ok(Response {
            identity,
            status,
            errno,
            count,
            ready,
            may_have_applied: flags & 1 != 0,
        })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Status {
    Complete,
    Pending,
    Eof,
    Failed,
}

/// One native context, starting after CREATE. The owner locks this state
/// through dispatch and reply validation. A busy bank makes no transition.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum SocketPhase {
    Fresh,
    Connecting,
    Connected,
    SendClosed,
    Failed,
    Closing,
    AwaitingRelease,
    Retired,
}

impl SocketPhase {
    pub fn closing(self) -> bool {
        matches!(self, Self::Closing | Self::AwaitingRelease | Self::Retired)
    }

    pub fn begin_close(&mut self) {
        if !self.closing() {
            *self = Self::Closing;
        }
    }

    pub fn allows(self, operation: Operation) -> bool {
        use Operation as Op;
        match self {
            Self::Fresh => operation == Op::Connect,
            Self::Connecting => matches!(operation, Op::Ready | Op::FinishConnect),
            Self::Connected => matches!(
                operation,
                Op::Read | Op::Write | Op::Ready | Op::ShutdownSend | Op::DnsTcpFallback
            ),
            Self::SendClosed => matches!(operation, Op::Read | Op::Ready),
            Self::Closing => operation == Op::Close,
            Self::AwaitingRelease => operation == Op::Retired,
            Self::Failed | Self::Retired => false,
        }
    }

    /// Only call for a decoded reply to an allowed operation. A failed
    /// dial or a possibly applied write cannot initiate another attempt.
    pub fn observe(&mut self, operation: Operation, reply: &Response) {
        use Operation as Op;
        debug_assert!(self.allows(operation));
        *self = match (operation, reply.status) {
            (Op::Connect | Op::FinishConnect, Status::Pending) => Self::Connecting,
            (Op::Connect | Op::FinishConnect, Status::Complete) => Self::Connected,
            (Op::DnsTcpFallback, Status::Complete) => Self::Fresh,
            (Op::Connect | Op::FinishConnect | Op::DnsTcpFallback, _) => Self::Failed,
            (Op::Write, Status::Pending | Status::Failed) if reply.may_have_applied => Self::Failed,
            (Op::ShutdownSend, Status::Complete) => Self::SendClosed,
            (Op::Close, Status::Complete) => Self::AwaitingRelease,
            (Op::Retired, Status::Complete) => Self::Retired,
            _ => *self,
        };
    }
}

/// One admitted socket's request state. CREATE consumes sequence one on the
/// factory file. Only a decoded reply can advance a prepared operation.
pub(super) struct Session {
    pub phase: SocketPhase,
    pub purpose: Purpose,
    pub last_sequence: u64,
}

pub(super) struct Binding<'a> {
    pub identity: Identity,
    pub scope: &'a Scope,
    pub expiry_nanos: u64,
    pub peer: std::net::SocketAddr,
}

pub(super) struct Prepared<'a> {
    pub request: Request<'a>,
    session: &'a mut Session,
}

impl Session {
    pub fn new(purpose: Purpose) -> Self {
        Self {
            phase: SocketPhase::Fresh,
            purpose,
            last_sequence: 1,
        }
    }

    pub fn prepare<'a>(
        &'a mut self,
        binding: Binding<'a>,
        operation: Operation,
        payload_bytes: u32,
        interest: u32,
    ) -> Result<Prepared<'a>, Rejected> {
        if !self.phase.allows(operation) {
            return Err(Rejected::Operation);
        }
        let purpose = match operation {
            Operation::DnsTcpFallback if self.purpose == Purpose::DnsUdp => Purpose::DnsTcp,
            Operation::DnsTcpFallback => return Err(Rejected::Operation),
            _ => self.purpose,
        };
        let mut address = [0; 16];
        let mut port = 0;
        let ip = binding.peer.ip();
        if operation == Operation::Connect {
            match ip {
                std::net::IpAddr::V4(v4) => address[..4].copy_from_slice(&v4.octets()),
                std::net::IpAddr::V6(v6) => address.copy_from_slice(&v6.octets()),
            }
            port = binding.peer.port().into();
        }
        let request = Request {
            operation,
            family: if ip.is_ipv4() {
                Family::Ipv4
            } else {
                Family::Ipv6
            },
            identity: binding.identity,
            sequence: self.last_sequence.checked_add(1).ok_or(Rejected::Bound)?,
            expiry_nanos: binding.expiry_nanos,
            scope: binding.scope,
            payload_bytes,
            address,
            port,
            purpose,
            interest,
        };
        Ok(Prepared {
            request,
            session: self,
        })
    }
}

impl Prepared<'_> {
    // The file exchange already checked the response against this request.
    // A busy bank never entered the kernel and simply drops this borrow.
    pub fn complete(self, reply: &Response) {
        self.session.last_sequence = self.request.sequence;
        self.session.phase.observe(self.request.operation, reply);
        if reply.status == Status::Complete {
            self.session.purpose = self.request.purpose;
        }
    }
}

/// Native errno is retained privately and mapped through the closed stream
/// error model. Pending is neither successful zero I/O nor EOF. No response
/// can certify remote commit, context retirement or physical bank return.
pub(super) struct Response {
    pub identity: Identity,
    pub status: Status,
    pub errno: u32,
    pub count: u32,
    pub ready: u32,
    pub may_have_applied: bool,
}

fn put32<const N: usize>(wire: &mut [u8; N], at: usize, value: u32) {
    wire[at..at + 4].copy_from_slice(&value.to_le_bytes());
}
// Closure always includes the corresponding direction. EPOLLERR wakes
// every requested direction without granting an unrequested direction.
fn valid_readiness(interest: u32, ready: u32) -> bool {
    if interest & EXACT_POLL != 0 {
        return ready != 0 && ready & 7 & !interest == 0;
    }
    let active = ready & 3;
    let closed = (ready >> 2) & 3;
    active != 0
        && active & !interest == 0
        && closed & !active == 0
        && (ready & 16 == 0 || active == interest)
}

fn put64<const N: usize>(wire: &mut [u8; N], at: usize, value: u64) {
    wire[at..at + 8].copy_from_slice(&value.to_le_bytes());
}
fn word<const N: usize>(wire: &[u8; N], at: usize) -> u32 {
    u32::from_le_bytes(wire[at..at + 4].try_into().expect("fixed frame"))
}
fn wide<const N: usize>(wire: &[u8; N], at: usize) -> u64 {
    u64::from_le_bytes(wire[at..at + 8].try_into().expect("fixed frame"))
}

#[cfg(test)]
mod tests {
    use super::{Identity, Operation as Op, Response, SocketPhase as Phase, Status};

    #[test]
    fn prepared_requests_advance_only_after_a_decoded_reply() {
        use super::{Binding, Family, Purpose, Rejected, Scope, Session};
        let scope = Scope([1; 8]);
        let binding = || Binding {
            identity: reply(Status::Complete).identity,
            scope: &scope,
            expiry_nanos: 100,
            peer: "[::1]:587".parse().unwrap(),
        };
        let mut session = Session::new(Purpose::Tcp);
        {
            let busy = session.prepare(binding(), Op::Connect, 0, 0).unwrap();
            assert_eq!(busy.request.sequence, 2);
            assert_eq!(busy.request.family, Family::Ipv6);
            assert_eq!(busy.request.port, 587);
            assert_eq!(busy.request.address, std::net::Ipv6Addr::LOCALHOST.octets());
        }
        let attempt = session.prepare(binding(), Op::Connect, 0, 0).unwrap();
        assert_eq!(attempt.request.sequence, 2);
        attempt.complete(&reply(Status::Pending));
        assert!(session.prepare(binding(), Op::Connect, 0, 0).is_err());
        let finish = session.prepare(binding(), Op::FinishConnect, 0, 0).unwrap();
        assert_eq!(finish.request.sequence, 3);
        assert_eq!(finish.request.port, 0);
        assert_eq!(finish.request.address, [0; 16]);
        finish.complete(&reply(Status::Complete));
        assert!(session
            .prepare(binding(), Op::DnsTcpFallback, 0, 0)
            .is_err());
        session.last_sequence = u64::MAX;
        assert!(matches!(
            session.prepare(binding(), Op::Read, 1, 0),
            Err(Rejected::Bound)
        ));
    }

    #[test]
    fn only_a_completed_dns_fallback_changes_the_transport() {
        use super::{Binding, Purpose, Scope, Session};
        let scope = Scope([1; 8]);
        let binding = || Binding {
            identity: Identity {
                slot: 2,
                generation: 1,
                lease: 1,
            },
            scope: &scope,
            expiry_nanos: 100,
            peer: "127.0.0.1:53".parse().unwrap(),
        };
        for status in [Status::Complete, Status::Failed] {
            let mut session = Session::new(Purpose::DnsUdp);
            session.phase = Phase::Connected;
            let request = session
                .prepare(binding(), Op::DnsTcpFallback, 0, 0)
                .unwrap();
            assert_eq!(request.request.purpose, Purpose::DnsTcp);
            let mut response = reply(status);
            response.identity = binding().identity;
            request.complete(&response);
            if status == Status::Failed {
                assert_eq!(session.purpose, Purpose::DnsUdp);
                assert_eq!(session.phase, Phase::Failed);
            } else {
                assert_eq!(session.purpose, Purpose::DnsTcp);
                assert_eq!(session.phase, Phase::Fresh);
                session.phase = Phase::Connected;
            }
            assert!(session
                .prepare(binding(), Op::DnsTcpFallback, 0, 0)
                .is_err());
        }
    }

    #[test]
    fn poll_allows_only_requested_events_plus_hangup_and_error() {
        for mask in 0..8 {
            for events in 0..32 {
                let expected = events != 0 && ((events & 7) | mask) == mask;
                assert_eq!(
                    super::valid_readiness(super::EXACT_POLL | mask, events),
                    expected
                );
            }
        }
    }

    #[test]
    fn ready_requires_requested_direction_and_matching_close() {
        for (interest, reply) in [(1, 1), (2, 2), (3, 5), (3, 10), (3, 15), (3, 19)] {
            assert!(super::valid_readiness(interest, reply));
        }
        for (interest, reply) in [(1, 2), (2, 1), (3, 0), (3, 4), (3, 6), (3, 17)] {
            assert!(!super::valid_readiness(interest, reply));
        }
    }

    fn reply(status: Status) -> Response {
        Response {
            identity: Identity {
                slot: 0,
                generation: 1,
                lease: 1,
            },
            status,
            errno: u32::from(status == Status::Failed),
            count: 0,
            ready: 0,
            may_have_applied: false,
        }
    }

    #[test]
    fn pending_connect_cannot_restart_and_late_poll_cannot_cross_close() {
        let mut phase = Phase::Fresh;
        phase.observe(Op::Connect, &reply(Status::Pending));
        assert!(phase.allows(Op::Ready));
        assert!(!phase.allows(Op::Connect));
        phase.observe(Op::FinishConnect, &reply(Status::Failed));
        assert!(!phase.allows(Op::Connect));
        assert!(!phase.allows(Op::FinishConnect));
        phase.begin_close();
        assert!(!phase.allows(Op::Ready));
        assert!(!phase.allows(Op::ShutdownSend));
        phase.observe(Op::Close, &reply(Status::Complete));
        phase.observe(Op::Retired, &reply(Status::Pending));
        phase.begin_close();
        assert!(!phase.allows(Op::Close));
        phase.observe(Op::Retired, &reply(Status::Complete));
        phase.begin_close();
        assert_eq!(phase, Phase::Retired);
    }

    #[test]
    fn half_close_preserves_read_and_uncertain_write_fences_retry() {
        let mut phase = Phase::Connected;
        phase.observe(Op::ShutdownSend, &reply(Status::Complete));
        assert!(phase.allows(Op::Read));
        assert!(!phase.allows(Op::ShutdownSend));
        assert!(!phase.allows(Op::Write));
        for status in [Status::Pending, Status::Failed] {
            let mut phase = Phase::Connected;
            phase.observe(Op::Write, &reply(Status::Pending));
            assert!(phase.allows(Op::Write));
            phase.observe(
                Op::Write,
                &Response {
                    may_have_applied: true,
                    ..reply(status)
                },
            );
            assert!(!phase.allows(Op::Write));
            phase.begin_close();
            assert!(phase.allows(Op::Close));
        }
    }
}
