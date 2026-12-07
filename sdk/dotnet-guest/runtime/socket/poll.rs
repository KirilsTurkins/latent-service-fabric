use crate::{
    io,
    latent::{clock::monotonic, network_nonblocking::streams as v2},
    quota::Slot,
    socket_time::Timer,
    streams::Session,
    tcp::State,
};
use std::{cell::RefCell, rc::Rc};

// A v2 observation accepts up to ten seconds. The loop retains the guest's
// original deadline and rechecks it after each observation.
const MAX_OBSERVE_TIMEOUT_MILLIS: u64 = 10_000;

#[derive(Clone)]
enum Source {
    Closed,
    Timer(Timer),
    Socket(Rc<RefCell<State>>),
    Input(Rc<Session>),
    Output(Rc<Session>),
}

pub struct Pollable {
    source: Source,
    _slot: Slot,
}
enum Target {
    Connecting(Rc<v2::ConnectAttempt>),
    Stream(Rc<Session>, v2::Interest),
}

impl Pollable {
    fn resource(source: Source) -> io::poll::Pollable {
        io::poll::Pollable::new(Self {
            source,
            _slot: Slot::new(),
        })
    }
    pub fn closed() -> io::poll::Pollable {
        Self::resource(Source::Closed)
    }
    pub fn input(s: Rc<Session>) -> io::poll::Pollable {
        Self::resource(Source::Input(s))
    }
    pub fn output(s: Rc<Session>) -> io::poll::Pollable {
        Self::resource(Source::Output(s))
    }
    pub fn socket(state: Rc<RefCell<State>>) -> io::poll::Pollable {
        Self::resource(Source::Socket(state))
    }
    pub fn timer(nanos: u64, absolute: bool) -> io::poll::Pollable {
        let deadline = if absolute {
            nanos
        } else {
            monotonic::now_nanos().saturating_add(nanos)
        };
        Self::resource(Source::Timer(Timer::new(deadline)))
    }
    pub fn wait(inputs: Vec<io::poll::PollableBorrow<'_>>) -> Vec<u32> {
        assert!((1..=8).contains(&inputs.len()), "TCP poll watch limit");
        let sources = inputs
            .iter()
            .map(|p| p.get::<Self>().source.clone())
            .collect::<Vec<_>>();
        drop(inputs);
        Self::wait_sources(&sources)
    }
    fn wait_sources(sources: &[Source]) -> Vec<u32> {
        Timer::enter_poll();
        loop {
            let mut ready = Vec::new();
            let mut targets = Vec::new();
            let mut earliest: Option<&Timer> = None;
            let now = monotonic::now_nanos();
            for (index, source) in sources.iter().enumerate() {
                let index = index as u32;
                match source {
                    Source::Closed => ready.push(index),
                    Source::Timer(timer) if timer.ready(now) => ready.push(index),
                    Source::Timer(timer) => {
                        if earliest.is_none_or(|first| timer.deadline() < first.deadline()) {
                            earliest = Some(timer);
                        }
                    }
                    Source::Socket(state) => match &*state.borrow() {
                        State::Connecting(a, _) => {
                            targets.push((index, Target::Connecting(a.clone())))
                        }
                        _ => ready.push(index),
                    },
                    Source::Input(s) => {
                        if s.eof.get() {
                            ready.push(index);
                            continue;
                        }
                        let flags = if s.pending() {
                            v2::Interest::READABLE | v2::Interest::WRITABLE
                        } else {
                            v2::Interest::READABLE
                        };
                        targets.push((index, Target::Stream(s.clone(), flags)));
                    }
                    Source::Output(s) if s.output_ready() => ready.push(index),
                    Source::Output(s) => {
                        targets.push((index, Target::Stream(s.clone(), v2::Interest::WRITABLE)))
                    }
                }
            }
            if targets.is_empty() {
                if !ready.is_empty() {
                    return ready;
                }
                earliest
                    .expect("socket poll without a readiness source")
                    .wait_only();
                continue;
            }
            let watches = targets
                .iter()
                .map(|(_, target)| match target {
                    Target::Connecting(a) => v2::Watch {
                        target: v2::WatchTarget::Connecting(a),
                        interest: v2::Interest::empty(),
                    },
                    Target::Stream(s, interest) => v2::Watch {
                        target: v2::WatchTarget::Established(&s.connection),
                        interest: *interest,
                    },
                })
                .collect::<Vec<_>>();
            let timeout = if !ready.is_empty() {
                Some(0)
            } else {
                earliest.map(|timer| {
                    let at = timer.deadline();
                    let remaining = at.saturating_sub(now).div_ceil(1_000_000);
                    remaining.min(MAX_OBSERVE_TIMEOUT_MILLIS) as u32
                })
            };
            let observation =
                v2::observe(&watches, timeout).expect("authorized socket readiness failed");
            if let v2::Observation::Ready(events) = observation {
                assert_eq!(events.len(), targets.len(), "TCP readiness watch count");
                for ((index, _), event) in targets.iter().zip(events) {
                    if event.is_empty() {
                        continue;
                    }
                    match &sources[*index as usize] {
                        Source::Input(s) if event.contains(v2::Events::WRITABLE) => {
                            let failed = s.progress(false).is_err();
                            if failed
                                || event.intersects(
                                    v2::Events::READABLE | v2::Events::HANGUP | v2::Events::ERROR,
                                )
                            {
                                ready.push(*index);
                            }
                        }
                        Source::Output(s) => {
                            if s.progress(false).is_err() || s.output_ready() {
                                ready.push(*index);
                            }
                        }
                        _ => ready.push(*index),
                    }
                }
            }
            if !ready.is_empty() {
                ready.sort_unstable();
                return ready;
            }
        }
    }

    pub fn block_source(&self) {
        Self::wait_sources(std::slice::from_ref(&self.source));
    }
}
