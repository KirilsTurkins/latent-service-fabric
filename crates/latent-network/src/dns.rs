pub mod decode;
mod exchange;
#[cfg(test)]
mod tests;

use crate::{canonical, AddressPolicy, NetworkError};
use hickory_proto::{
    op::{Message, MessageType, OpCode, Query},
    rr::{Name, RecordType},
};
use std::{
    net::{IpAddr, SocketAddr},
    sync::{
        atomic::{AtomicBool, AtomicUsize, Ordering},
        Mutex,
    },
    time::Duration,
};
use tokio::{
    sync::Semaphore,
    time::{timeout_at, Instant},
};

/// Trusted host packet transport beneath the SAME bounded resolver. This is
/// not a guest-selected transport, address policy, resolver or authority grant.
/// Implementations must retain their original admitted owner across the future.
pub trait PacketExchange: Send {
    fn exchange<'a>(
        &'a mut self,
        server: SocketAddr,
        packet: &'a [u8],
        allocated: &'a mut (dyn FnMut() + Send),
    ) -> impl std::future::Future<Output = Result<Vec<u8>, NetworkError>> + Send + 'a;
}
struct HostExchange;
impl PacketExchange for HostExchange {
    async fn exchange<'a>(
        &'a mut self,
        server: SocketAddr,
        packet: &'a [u8],
        allocated: &'a mut (dyn FnMut() + Send),
    ) -> Result<Vec<u8>, NetworkError> {
        exchange::run(server, packet, allocated).await
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Answers {
    addresses: [Option<IpAddr>; 8],
    count: usize,
}

impl Answers {
    pub fn iter(&self) -> impl Iterator<Item = IpAddr> + '_ {
        self.addresses[..self.count].iter().flatten().copied()
    }

    pub fn add(&mut self, address: IpAddr) -> Result<(), NetworkError> {
        let address = canonical(address);
        if self.iter().any(|value| value == address) {
            return Ok(());
        }
        if self.count == self.addresses.len() {
            return Err(NetworkError::DnsFailed);
        }
        self.addresses[self.count] = Some(address);
        self.count += 1;
        Ok(())
    }

    #[must_use]
    pub fn is_empty(self) -> bool {
        self.count == 0
    }
}

#[derive(Clone, Copy)]
struct Cached {
    answers: Answers,
    expires: Instant,
}

/// Literal answers and their actual bounded DNS validity. Callers must retain
/// this fence instead of restarting the configured maximum TTL after resolution.
#[derive(Clone, Copy, Debug)]
pub struct ResolvedAnswers {
    pub answers: Answers,
    pub valid_until: Instant,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ResolverUsage {
    pub active: usize,
    pub waiting: usize,
    pub cached_answers: usize,
    pub reserved_bytes: usize,
    pub closed: bool,
}

pub const RESOLUTION_BYTES: usize = 64 * 1024;

pub struct Resolver {
    host: String,
    server: SocketAddr,
    maximum_ttl: u32,
    policy: AddressPolicy,
    cache: Mutex<Option<Cached>>,
    acquisition: tokio::sync::Mutex<()>,
    admission: Semaphore,
    active: AtomicUsize,
    waiting: AtomicUsize,
    closed: AtomicBool,
}

impl Resolver {
    pub fn new(
        host: String,
        server: SocketAddr,
        maximum_ttl: u32,
        policy: AddressPolicy,
        maximum_waiters: usize,
    ) -> Result<Self, NetworkError> {
        policy.validate()?;
        if host.is_empty()
            || host.len() > 253
            || !host.is_ascii()
            || host.parse::<IpAddr>().is_ok()
            || Name::from_ascii(&host).is_err()
            || server.port() == 0
            || server.ip().is_unspecified()
            || server.ip().is_multicast()
            || maximum_ttl == 0
            || maximum_ttl > 300
            || !(1..=32).contains(&maximum_waiters)
        {
            return Err(NetworkError::InvalidConfiguration);
        }
        Ok(Self {
            host,
            server,
            maximum_ttl,
            policy,
            cache: Mutex::new(None),
            acquisition: tokio::sync::Mutex::new(()),
            admission: Semaphore::new(maximum_waiters),
            active: AtomicUsize::new(0),
            waiting: AtomicUsize::new(0),
            closed: AtomicBool::new(false),
        })
    }

    pub async fn resolve(&self, deadline: Instant) -> Result<Answers, NetworkError> {
        self.resolve_with_expiry(deadline)
            .await
            .map(|value| value.answers)
    }

    pub async fn resolve_with_expiry(
        &self,
        deadline: Instant,
    ) -> Result<ResolvedAnswers, NetworkError> {
        self.resolve_with_expiry_observed(deadline, &mut || {})
            .await
    }

    /// Confirm a caller's original prepaid native reservation after actual DNS
    /// scratch/socket allocation. The caller retains that reservation until
    /// this owned future is destroyed. A cache hit performs no such allocation.
    pub async fn resolve_with_expiry_observed(
        &self,
        deadline: Instant,
        allocated: &mut (dyn FnMut() + Send),
    ) -> Result<ResolvedAnswers, NetworkError> {
        self.resolve_with_expiry_using(deadline, allocated, &mut HostExchange)
            .await
    }

    /// Original cache/admission, question construction, parser, TTL and answer
    /// policy with an explicitly owned host transport. No ambient fallback.
    pub async fn resolve_with_expiry_using<E: PacketExchange>(
        &self,
        deadline: Instant,
        allocated: &mut (dyn FnMut() + Send),
        transport: &mut E,
    ) -> Result<ResolvedAnswers, NetworkError> {
        self.check(deadline)?;
        if let Some(answers) = self.cached()? {
            return Ok(ResolvedAnswers {
                answers: answers.answers,
                valid_until: answers.expires,
            });
        }
        let _permit = self
            .admission
            .try_acquire()
            .map_err(|_| NetworkError::ResourceExhausted)?;
        let waiting = Count::new(&self.waiting);
        let _exclusive = timeout_at(deadline, self.acquisition.lock())
            .await
            .map_err(|_| NetworkError::DeadlineExceeded)?;
        drop(waiting);
        self.check(deadline)?;
        if let Some(answers) = self.cached()? {
            return Ok(ResolvedAnswers {
                answers: answers.answers,
                valid_until: answers.expires,
            });
        }
        let _active = Count::new(&self.active);
        let (answers, expires) = timeout_at(deadline, self.query(allocated, transport))
            .await
            .map_err(|_| NetworkError::DeadlineExceeded)??;
        self.check(deadline)?;
        if expires > Instant::now() {
            let mut cache = self.cache.lock().map_err(|_| NetworkError::Closed)?;
            self.check(deadline)?;
            *cache = Some(Cached { answers, expires });
        }
        Ok(ResolvedAnswers {
            answers,
            valid_until: expires,
        })
    }

    pub fn close(&self) -> Result<(), NetworkError> {
        self.closed.store(true, Ordering::Release);
        *self.cache.lock().map_err(|_| NetworkError::Closed)? = None;
        Ok(())
    }

    #[must_use]
    pub fn usage(&self) -> ResolverUsage {
        let cache = self
            .cache
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let active = self.active.load(Ordering::Acquire);
        ResolverUsage {
            active,
            waiting: self.waiting.load(Ordering::Acquire),
            cached_answers: cache.map_or(0, |cached| cached.answers.count),
            reserved_bytes: active * RESOLUTION_BYTES + std::mem::size_of::<Option<Cached>>(),
            closed: self.closed.load(Ordering::Acquire),
        }
    }

    fn check(&self, deadline: Instant) -> Result<(), NetworkError> {
        if self.closed.load(Ordering::Acquire) {
            return Err(NetworkError::Closed);
        }
        if Instant::now() >= deadline {
            return Err(NetworkError::DeadlineExceeded);
        }
        Ok(())
    }

    fn cached(&self) -> Result<Option<Cached>, NetworkError> {
        let mut cache = self.cache.lock().map_err(|_| NetworkError::Closed)?;
        if cache.is_some_and(|cached| cached.expires <= Instant::now()) {
            *cache = None;
        }
        Ok(*cache)
    }

    async fn query<E: PacketExchange>(
        &self,
        allocated: &mut (dyn FnMut() + Send),
        transport: &mut E,
    ) -> Result<(Answers, Instant), NetworkError> {
        let name = Name::from_ascii(format!("{}.", self.host.trim_end_matches('.')))
            .map_err(|_| NetworkError::DnsFailed)?;
        allocated();
        let mut result = Answers::default();
        let mut expires = Instant::now() + Duration::from_secs(u64::from(self.maximum_ttl));
        for kind in [RecordType::A, RecordType::AAAA] {
            let mut current = name.clone();
            let mut visited = Vec::with_capacity(5);
            for depth in 0..5 {
                if visited.contains(&current) {
                    return Err(NetworkError::DnsFailed);
                }
                visited.push(current.clone());
                let mut nonce = [0; 2];
                getrandom::fill(&mut nonce).map_err(|_| NetworkError::DnsFailed)?;
                let identifier = u16::from_ne_bytes(nonce);
                let mut query = Message::new(identifier, MessageType::Query, OpCode::Query);
                query.metadata.recursion_desired = true;
                query.add_query(Query::query(current.clone(), kind));
                let packet = query.to_vec().map_err(|_| NetworkError::DnsFailed)?;
                let received = transport.exchange(self.server, &packet, allocated).await?;
                let decoded =
                    decode::response(&received, identifier, &current, kind, &self.policy)?;
                expires = expires.min(Instant::now() + Duration::from_secs(u64::from(decoded.ttl)));
                for address in decoded.answers.iter() {
                    result.add(address)?;
                }
                match decoded.alias {
                    Some(alias) if depth < 4 => current = alias,
                    Some(_) => return Err(NetworkError::DnsFailed),
                    None => break,
                }
            }
        }
        if result.is_empty() {
            return Err(NetworkError::DnsFailed);
        }
        Ok((result, expires))
    }
}

struct Count<'a>(&'a AtomicUsize);

impl<'a> Count<'a> {
    fn new(counter: &'a AtomicUsize) -> Self {
        counter.fetch_add(1, Ordering::AcqRel);
        Self(counter)
    }
}

impl Drop for Count<'_> {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::AcqRel);
    }
}
