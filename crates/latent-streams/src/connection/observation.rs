//! One bounded readiness waiter per original connection, shared by duplicate watches.
use super::{ConnectionOwner, Handle, Pending, ReadinessFlight};
use crate::{error, StreamError, StreamErrorCode};
use latent_capabilities::broker::{
    network::{
        nonblocking::{Events, Interest, Observation, Target, Watch, MAX_TARGETS, MAX_WATCHES},
        StreamOperation,
    },
    CapabilityCallCost, CapabilitySession,
};
use std::time::{Duration, Instant};

#[derive(Clone, Copy, Default)]
struct Projection {
    target: usize,
    interest: Interest,
}

struct Plan {
    connections: [Option<ConnectionOwner>; MAX_TARGETS],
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
            let Target::Established(stream) = watch.target;
            let handle = (stream as &dyn std::any::Any)
                .downcast_ref::<Handle>()
                .ok_or_else(|| error(StreamErrorCode::Unsupported))?;
            let owner = &handle.connection;
            if !owner
                .scope
                .with_session(|original| original.is_same_session(session))
            {
                return Err(error(StreamErrorCode::Denied));
            }
            let target = plan
                .connections
                .iter()
                .position(|entry| {
                    entry
                        .as_ref()
                        .is_none_or(|other| std::ptr::eq(&**other, &**owner))
                })
                .ok_or_else(|| error(StreamErrorCode::InvalidInput))?;
            if plan.connections[target].is_none() {
                plan.connections[target] = Some(owner.clone());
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
        flights: &[Option<ReadinessFlight>; MAX_TARGETS],
    ) -> Result<Option<Observation>, StreamError> {
        let mut actual = [Events::default(); MAX_TARGETS];
        for (index, flight) in flights.iter().enumerate() {
            if let Some(flight) = flight {
                actual[index] = flight.pending.socket.poll_now(self.interests[index])?;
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

async fn check(flights: &mut [Option<ReadinessFlight>; MAX_TARGETS]) -> Result<(), StreamError> {
    for flight in flights.iter_mut().flatten() {
        flight
            .connection
            .original_call_current_wait(&flight.pending, &mut flight.call)
            .await?;
    }
    Ok(())
}

async fn wait(
    plan: &Plan,
    flights: &mut [Option<ReadinessFlight>; MAX_TARGETS],
    observation: Option<Instant>,
) -> Result<Observation, StreamError> {
    let lifetime = flights
        .iter()
        .flatten()
        .map(|f| f.pending.deadline.min(f.call.deadline()))
        .min()
        .ok_or_else(|| error(StreamErrorCode::InvalidInput))?;
    loop {
        check(flights).await?;
        if let Some(ready) = plan.snapshot(flights)? {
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

async fn run(
    plan: Plan,
    pending: [Option<Pending>; MAX_TARGETS],
    end: Option<Instant>,
) -> Result<Observation, StreamError> {
    let mut flights = [None, None];
    for (index, pending) in pending.into_iter().enumerate() {
        if let Some(pending) = pending {
            let connection = pending._guard.connection.clone();
            let call = connection
                .authorize("ready", CapabilityCallCost::new(0))
                .await?;
            flights[index] = Some(ReadinessFlight {
                call,
                pending,
                connection,
                settled: false,
            });
        }
    }
    let outcome = wait(&plan, &mut flights, end).await;
    // Keep every original waiter through every durable outcome, including on failure.
    let mut failure = outcome.as_ref().err().copied();
    for flight in flights.iter_mut().flatten() {
        if let Err(fault) = flight
            .connection
            .audit_ref(&mut flight.call, outcome.is_ok())
            .await
        {
            failure.get_or_insert(fault);
        }
    }
    if failure.is_none() {
        // A second socket's audit may have suspended after the first one completed.
        // Perform the final authority and lifetime checks together without yielding.
        for flight in flights.iter_mut().flatten() {
            if let Err(fault) = flight
                .connection
                .original_call_current(&flight.pending, &mut flight.call)
            {
                failure = Some(fault);
                break;
            }
        }
    }
    for flight in flights.iter_mut().flatten() {
        if let Some(fault) = failure {
            flight.connection.abort(fault.code);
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
            let waiter = owner.pending(2, None)?;
            waiter.socket.require_immediate_tcp()?;
            pending[index] = Some(waiter);
        }
    }
    Ok(prepared.finish((plan, pending)))
}
