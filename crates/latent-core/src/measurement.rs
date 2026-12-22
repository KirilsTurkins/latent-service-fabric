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
    AsyncChild,
    ResolveRetry,
    PrepareHit,
    CompileLeader,
    CompileFollower,
    CompilerWait,
    CompilerHold,
    JobDelay,
    Worker,
    RepositoryRead,
    Integrity,
    TranslationAndCodegen,
    LinkAndPlan,
    WaiterDelivery,
    InstancePermit,
    DecodeInput,
    HostState,
    StoreCreate,
    StoreLimits,
    Instantiate,
    ExportLookup,
    CallAndPostReturn,
    EncodeResult,
    StoreDrop,
    ReuseProof,
    HttpQueue,
    HttpDispatch,
    HttpRequest,
    HttpResolution,
    HttpDnsHit,
    HttpConnect,
    HttpTls,
    HttpReuse,
    HttpHeaders,
    HttpBody,
    HttpReturn,
    HttpAudit,
    TxAdmission,
    TxTurn,
    TxNamespace,
    TxClaim,
    TxPrepareClaim,
    TxHostOpen,
    TxCompletion,
    TxPrepareResult,
    TxPublish,
    TxRetire,
    StoreQueue,
    StoreJob,
    StoreVerify,
    StoreWriter,
    StoreApply,
    StoreFence,
    StoreCommit,
    StoreCheckpoint,
    StoreBatchBytes,
    EffectDispatch,
    EffectDueLag,
    EffectClaim,
    EffectAdmit,
    EffectDelivery,
    EffectReceipt,
    EffectPersist,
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

#[cfg(feature = "measurement-stages")]
std::thread_local! {
    static ACTIVE: std::cell::Cell<Sample> = const { std::cell::Cell::new(Sample { id: None }) };
}

impl Sample {
    /// Scope a sample to a synchronous section, restoring nested scopes even
    /// on unwind. This carries only numeric identifiers between workers.
    #[inline]
    pub fn scoped<T>(self, operation: impl FnOnce() -> T) -> T {
        #[cfg(feature = "measurement-stages")]
        {
            struct Reset(Sample);
            impl Drop for Reset {
                fn drop(&mut self) {
                    ACTIVE.set(self.0);
                }
            }
            let _reset = Reset(ACTIVE.replace(self));
            operation()
        }
        #[cfg(not(feature = "measurement-stages"))]
        operation()
    }

    /// Install only while polling. Never associate other tasks on this
    /// executor thread with a suspended waiter.
    #[inline]
    pub fn instrument<F: std::future::Future>(
        self,
        future: F,
    ) -> impl std::future::Future<Output = F::Output> {
        #[cfg(feature = "measurement-stages")]
        {
            async move {
                let mut future = std::pin::pin!(future);
                std::future::poll_fn(|cx| self.scoped(|| future.as_mut().poll(cx))).await
            }
        }
        #[cfg(not(feature = "measurement-stages"))]
        future
    }

    #[inline]
    pub fn current() -> Self {
        #[cfg(feature = "measurement-stages")]
        {
            ACTIVE.get()
        }
        #[cfg(not(feature = "measurement-stages"))]
        {
            Self {}
        }
    }

    /// Parent to child edge, never a duration. The child can be unsampled.
    #[inline]
    pub fn child(self, _activation: &str) {
        #[cfg(feature = "measurement-stages")]
        if self.id.is_some() {
            if let Some(key) = collector::key(_activation) {
                self.record(Stage::AsyncChild, key);
            }
        }
    }

    #[inline]
    pub fn for_activation(_id: &str) -> Self {
        Self {
            #[cfg(feature = "measurement-stages")]
            id: collector::id(_id),
        }
    }

    /// Correlate retries of one persisted effect without exporting its
    /// identity or joining it to an unrelated activation with the same text.
    #[inline]
    pub fn for_effect(_id: &str) -> Self {
        Self {
            #[cfg(feature = "measurement-stages")]
            id: collector::effect(_id),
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
