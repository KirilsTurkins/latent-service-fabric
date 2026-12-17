//! One bounded readiness waiter per original connection, shared by duplicate watches.
use super::{attempt, ConnectionOwner, Handle, Pending};
use crate::strong_owner::StrongOwner;
use crate::{error, StreamError, StreamErrorCode};
use latent_capabilities::broker::{
    network::{
        nonblocking::{Events, Interest, Observation, Target, Watch, MAX_TARGETS, MAX_WATCHES},
        StreamOperation,
    },
    CapabilityCallCost, CapabilitySession, ProviderCall,
};
use std::{
    future::poll_fn,
    task::{Context, Poll},
    time::{Duration, Instant},
};

#[derive(Clone, Copy, Default)]
struct Projection {
    target: usize,
    interest: Interest,
}

enum Owner {
    Established(ConnectionOwner),
    Connecting(StrongOwner<attempt::Shared>),
}
impl Owner {
    fn same(&self, other: &Self) -> bool {
        match (self, other) {
            (Self::Established(a), Self::Established(b)) => std::ptr::eq(&**a, &**b),
            (Self::Connecting(a), Self::Connecting(b)) => std::ptr::eq(&**a, &**b),
            _ => false,
        }
    }
    fn reserve(&self) -> Result<Waiter, StreamError> {
        match self {
            Self::Established(owner) => {
                let pending = owner.pending(2, None)?;
                pending.socket.require_immediate_tcp()?;
                Ok(Waiter::Established(pending))
            }
            Self::Connecting(owner) => attempt::Waiter::acquire(owner).map(Waiter::Connecting),
        }
    }
}
enum Waiter {
    Established(Pending),
    Connecting(attempt::Waiter),
}
struct Flight {
    call: ProviderCall,
    waiter: Waiter,
    settled: bool,
}
impl Flight {
    async fn start(waiter: Waiter) -> Result<Self, StreamError> {
        let call = match &waiter {
            Waiter::Established(p) => {
                p._guard
                    .connection
                    .authorize("ready", CapabilityCallCost::new(0))
                    .await?
            }
            Waiter::Connecting(p) => p.authorize().await?,
        };
        Ok(Self {
            call,
            waiter,
            settled: false,
        })
    }
    fn deadline(&self) -> Instant {
        self.call.deadline().min(match &self.waiter {
            Waiter::Established(p) => p.deadline,
            Waiter::Connecting(p) => p.deadline(),
        })
    }
    fn sample(&self, cx: &mut Context<'_>, interest: Interest) -> Result<Events, StreamError> {
        match &self.waiter {
            Waiter::Established(p) => p.socket.poll_now(interest, self.deadline()),
            Waiter::Connecting(p) => Ok(Events {
                connect_complete: p.sample(cx)?,
                ..Events::default()
            }),
        }
    }
    async fn audit(&mut self, success: bool) -> Result<(), StreamError> {
        match &self.waiter {
            Waiter::Established(p) => p._guard.connection.audit_ref(&mut self.call, success).await,
            Waiter::Connecting(p) => p.audit(&mut self.call, success).await,
        }
    }
    async fn guarded(&mut self) -> Result<(), StreamError> {
        match &self.waiter {
            Waiter::Established(p) => {
                p._guard
                    .connection
                    .original_call_current_wait(p, &mut self.call)
                    .await
            }
            Waiter::Connecting(p) => p.guarded(&mut self.call).await,
        }
    }
    fn current(&mut self) -> Result<bool, StreamError> {
        match &self.waiter {
            Waiter::Established(p) => p
                ._guard
                .connection
                .try_original_call_current(p, &mut self.call),
            Waiter::Connecting(p) => p.current(&mut self.call),
        }
    }
    fn abort(&self, fault: StreamErrorCode) {
        match &self.waiter {
            Waiter::Established(p) => p._guard.connection.abort(fault),
            Waiter::Connecting(p) => p.abort(),
        }
    }
}
impl Drop for Flight {
    fn drop(&mut self) {
        if !self.settled {
            self.abort(StreamErrorCode::Cancelled);
        }
    }
}

struct Plan {
    connections: [Option<Owner>; MAX_TARGETS],
    interests: [Interest; MAX_TARGETS],
    ordered: [Projection; MAX_WATCHES],
    count: usize,
}

impl Plan {
    fn new(session: &CapabilitySession, watches: &[Watch<'_>]) -> Result<Self, StreamError> {
        if watches.is_empty() || watches.len() > MAX_WATCHES {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        let mut plan = Self {
            connections: [None, None],
            interests: [Interest::default(); MAX_TARGETS],
            ordered: [Projection::default(); MAX_WATCHES],
            count: watches.len(),
        };
        for (index, watch) in watches.iter().enumerate() {
            let owner = match watch.target {
                Target::Established(stream) => {
                    let handle = (stream as &dyn std::any::Any)
                        .downcast_ref::<Handle>()
                        .ok_or_else(|| error(StreamErrorCode::Unsupported))?;
                    if !handle
                        .connection
                        .scope
                        .with_session(|original| original.is_same_session(session))
                    {
                        return Err(error(StreamErrorCode::Denied));
                    }
                    Owner::Established(handle.connection.clone())
                }
                Target::Connecting(attempt) => Owner::Connecting(attempt::owner(attempt, session)?),
            };
            let target = plan
                .connections
                .iter()
                .position(|entry| entry.as_ref().is_none_or(|other| other.same(&owner)))
                .ok_or_else(|| error(StreamErrorCode::InvalidInput))?;
            if plan.connections[target].is_none() {
                plan.connections[target] = Some(owner);
            }
            plan.interests[target] = plan.interests[target].union(watch.interest);
            plan.ordered[index] = Projection {
                target,
                interest: watch.interest,
            };
        }
        Ok(plan)
    }

    fn snapshot(
        &self,
        flights: &[Option<Flight>; MAX_TARGETS],
        cx: &mut Context<'_>,
    ) -> Result<Option<Observation>, StreamError> {
        let mut actual = [Events::default(); MAX_TARGETS];
        for (index, flight) in flights.iter().enumerate() {
            if let Some(flight) = flight {
                actual[index] = flight.sample(cx, self.interests[index])?;
            }
        }
        let mut events = [Events::default(); MAX_WATCHES];
        for (result, watch) in events.iter_mut().zip(&self.ordered[..self.count]) {
            *result = actual[watch.target].requested(watch.interest);
        }
        Ok(events[..self.count]
            .iter()
            .any(|entry| *entry != Events::default())
            .then_some(Observation::Ready {
                events,
                count: self.count,
            }))
    }
}

async fn check(flights: &mut [Option<Flight>; MAX_TARGETS]) -> Result<(), StreamError> {
    for flight in flights.iter_mut().flatten() {
        flight.guarded().await?;
    }
    Ok(())
}

async fn wait(
    plan: &Plan,
    flights: &mut [Option<Flight>; MAX_TARGETS],
    observation: Option<Instant>,
    lifetime: Instant,
) -> Result<Observation, StreamError> {
    loop {
        check(flights).await?;
        if let Some(ready) = poll_fn(|cx| Poll::Ready(plan.snapshot(flights, cx))).await? {
            return Ok(ready);
        }
        let now = Instant::now();
        if now >= lifetime {
            return Err(error(StreamErrorCode::Timeout));
        }
        if observation.is_some_and(|end| end < lifetime && now >= end) {
            return Ok(Observation::Elapsed);
        }
        let next = (now + Duration::from_millis(5)).min(lifetime);
        tokio::time::sleep_until(observation.map_or(next, |end| next.min(end)).into()).await;
    }
}

// A later socket's audit may suspend after the first one completes. A successful
// pass checks all the original grants together and returns the saved observation.
async fn confirm_observation(
    flights: &mut [Option<Flight>; MAX_TARGETS],
    lifetime: Instant,
) -> Result<(), StreamError> {
    loop {
        let mut current = true;
        for flight in flights.iter_mut().flatten() {
            current &= flight.current()?;
        }
        let now = Instant::now();
        if now >= lifetime {
            return Err(error(StreamErrorCode::Timeout));
        }
        if current {
            return Ok(());
        }
        tokio::time::sleep_until(lifetime.min(now + Duration::from_millis(10)).into()).await;
    }
}

async fn run(
    plan: Plan,
    pending: [Option<Waiter>; MAX_TARGETS],
    end: Option<Instant>,
) -> Result<Observation, StreamError> {
    let mut flights = [None, None];
    for (index, pending) in pending.into_iter().enumerate() {
        if let Some(pending) = pending {
            flights[index] = Some(Flight::start(pending).await?);
        }
    }
    let lifetime = flights
        .iter()
        .flatten()
        .map(Flight::deadline)
        .min()
        .ok_or_else(|| error(StreamErrorCode::InvalidInput))?;
    let outcome = wait(&plan, &mut flights, end, lifetime).await;
    // Keep every original waiter through every durable outcome, including on failure.
    let mut failure = outcome.as_ref().err().copied();
    for flight in flights.iter_mut().flatten() {
        if let Err(fault) = flight.audit(outcome.is_ok()).await {
            failure.get_or_insert(fault);
        }
    }
    if failure.is_none() {
        failure = confirm_observation(&mut flights, lifetime).await.err();
    }
    for flight in flights.iter_mut().flatten() {
        if let Some(fault) = failure {
            flight.abort(fault.code);
        }
        flight.settled = true;
    }
    if let Some(fault) = failure {
        return Err(fault);
    }
    outcome
}

pub(crate) fn start(
    session: &CapabilitySession,
    watches: &[Watch<'_>],
    started: Instant,
    timeout: Option<u32>,
) -> StreamOperation<Observation> {
    if timeout.is_some_and(|ms| ms > 10_000) {
        return Err(error(StreamErrorCode::InvalidInput));
    }
    let end = timeout.map(|ms| started + Duration::from_millis(u64::from(ms)));
    let plan = Plan::new(session, watches)?;
    let prepared =
        session.prepare_io_future_with(move |(plan, pending)| run(plan, pending, end))?;
    let mut pending = [None, None];
    for (index, owner) in plan.connections.iter().enumerate() {
        if let Some(owner) = owner {
            pending[index] = Some(owner.reserve()?);
        }
    }
    Ok(prepared.finish((plan, pending)))
}
