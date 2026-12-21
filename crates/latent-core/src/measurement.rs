//! Opt-in, bounded stage samples for the diagnostic node. A normal build neither
//! reads a clock here nor stores request IDs or samples. The activation observer,
//! deadline probes and Wasmtime timing store keep their ordinary lifetimes.

#[cfg(feature = "measurement-stages")]
mod collector;
#[cfg(feature = "measurement-stages")]
pub use collector::{begin, write};

#[derive(Debug, Clone, Copy)]
pub enum Stage {
    WireValidate,
    WireOwner,
    Encode,
    Select,
    Admit,
    Readiness,
    Queue,
    Materialize,
    FinalChecks,
    Execution,
    BackendSetup,
    Guest,
    HostImports,
    HostCalls,
    PostReturn,
    Reclamation,
    Classification,
    BackendTotal,
    Disposition,
    Quarantine,
    Retirement,
    ObserverWait,
    ObserverHold,
    ObserverExport,
    TimingWait,
    TimingHold,
    InputBytes,
    ReplyBytes,
}

#[derive(Clone, Copy)]
pub struct Sample {
    #[cfg(feature = "measurement-stages")]
    id: Option<collector::Id>,
}

#[must_use]
pub struct Span {
    #[cfg(feature = "measurement-stages")]
    running: Option<(collector::Id, Stage, std::time::Instant)>,
}

impl Sample {
    #[inline]
    pub fn for_activation(_id: &str) -> Self {
        Self {
            #[cfg(feature = "measurement-stages")]
            id: collector::id(_id),
        }
    }

    #[inline]
    pub fn span(self, _stage: Stage) -> Span {
        Span {
            #[cfg(feature = "measurement-stages")]
            running: self.id.map(|key| (key, _stage, std::time::Instant::now())),
        }
    }

    /// Absolute counts or existing component timers. A zero is a measurement,
    /// an absent record is unknown. Component timers overlap Execution.
    #[inline]
    pub fn record(self, _stage: Stage, _value: u64) {
        #[cfg(feature = "measurement-stages")]
        if let Some(id) = self.id {
            collector::record(id, _stage, std::time::Instant::now(), _value);
        }
    }
}

impl Drop for Span {
    #[inline]
    fn drop(&mut self) {
        #[cfg(feature = "measurement-stages")]
        if let Some((id, stage, started)) = self.running {
            let time = started.elapsed().as_nanos().min(u128::from(u64::MAX)) as u64;
            collector::record(id, stage, started, time);
        }
    }
}
