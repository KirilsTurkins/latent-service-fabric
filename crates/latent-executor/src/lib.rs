//! Execution backend, preparation, cell, cancellation, and guest-outcome interfaces.

#![forbid(unsafe_code)]

pub mod transaction;

use std::sync::Arc;

mod preparation_inspection;
mod preparation_read_wait;
mod prepared_activation;
mod transaction_input;
pub use transaction_input::CanonicalTransactionInput;
mod prepared_readiness;
mod prepared_use;
pub use preparation_inspection::PreparationInspection;
pub use preparation_read_wait::{OwnedPreparationWait, PreparationReadWait};
pub use prepared_activation::PreparedActivation;
pub use prepared_readiness::PreparedReadiness;
pub use prepared_use::PreparedUse;

use latent_activation::ActivationEnvelope;
use latent_artifacts::{ArtifactRepository, CapsuleArtifact};
use latent_core::{
    ActivationId, BoxFuture, BudgetConsumption, BudgetDimension, CapabilityId, CellId,
    DeclaredError, Metadata, PlatformError, PlatformErrorCode, ReleaseDigest, ResourceBudget,
};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreparationKey {
    pub release: ReleaseDigest,
    /// Exact catalog association. None is a legacy selector or unmanaged input.
    pub publication: Option<latent_core::PublicationId>,
    pub engine_version: String,
    pub engine_configuration_digest: String,
    pub target_triple: String,
    pub cpu_feature_set: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreparedComponent {
    pub key: PreparationKey,
    pub backend: String,
    pub opaque_handle: String,
    pub metadata: Metadata,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BoundImport {
    pub capability: CapabilityId,
    pub contract: String,
    pub opaque_handle: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExecutionCell {
    pub id: CellId,
    pub class: String,
    pub maximum_memory_bytes: u64,
    pub metadata: Metadata,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExecutionRequest<D = PreparedComponent> {
    pub activation: ActivationEnvelope,
    pub prepared: D,
    pub cell: ExecutionCell,
    pub imports: Vec<BoundImport>,
    pub budget: ResourceBudget,
}

/// The immutable descriptor may be shared. Only a separate, affine
/// `PreparedUse` owns the prepared runtime and its physical reservations.
pub type SharedExecutionRequest = ExecutionRequest<Arc<PreparedComponent>>;

impl<D> ExecutionRequest<D> {
    fn map_descriptor<T>(self, convert: impl FnOnce(D) -> T) -> ExecutionRequest<T> {
        ExecutionRequest {
            activation: self.activation,
            prepared: convert(self.prepared),
            cell: self.cell,
            imports: self.imports,
            budget: self.budget,
        }
    }
}

impl From<ExecutionRequest> for SharedExecutionRequest {
    fn from(request: ExecutionRequest) -> Self {
        request.map_descriptor(Arc::new)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GuestTrap {
    pub code: String,
    pub message: String,
    pub guest_backtrace: Vec<String>,
    pub metadata: Metadata,
    /// Closed host-producer observation. Guest messages/metadata never derive
    /// this field; it does not change the trap or assert an effect disposition.
    pub diagnostic: Option<latent_core::diagnostic::ActivationDiagnostic>,
}

/// Stable reason why non-cooperative guest execution was stopped.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GuestInterruptionKind {
    Cancelled,
    DeadlineExceeded,
    FuelExhausted,
    MemoryExhausted,
}

impl GuestInterruptionKind {
    /// Maps execution-enforced budget dimensions to their canonical guest
    /// interruption. Cooperative capability limits such as log bytes return
    /// `None` because the host call reports a typed budget-exhausted result
    /// without interrupting the guest.
    #[must_use]
    pub const fn for_budget_dimension(dimension: BudgetDimension) -> Option<Self> {
        match dimension {
            BudgetDimension::CpuFuel => Some(Self::FuelExhausted),
            BudgetDimension::MemoryBytes => Some(Self::MemoryExhausted),
            BudgetDimension::WallTime => Some(Self::DeadlineExceeded),
            BudgetDimension::ChildCalls
            | BudgetDimension::OutboundRequests
            | BudgetDimension::StateReadBytes
            | BudgetDimension::StateWriteBytes
            | BudgetDimension::BlobReadBytes
            | BudgetDimension::BlobWriteBytes
            | BudgetDimension::LogBytes
            | BudgetDimension::EffectCount => None,
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GuestOutcome {
    Returned {
        output: latent_core::ResultPayload,
        output_media_type: String,
        consumption: BudgetConsumption,
    },
    /// A component-declared/domain failure returned through its typed contract
    /// result. It is intentionally distinct from successful output and from a
    /// platform failure, so an activation runner never has to infer it from a
    /// service-specific payload or media type.
    DeclaredError {
        error: DeclaredError,
        consumption: BudgetConsumption,
    },
    Trapped {
        trap: GuestTrap,
        consumption: BudgetConsumption,
    },
    Interrupted {
        kind: GuestInterruptionKind,
        reason: String,
        consumption: BudgetConsumption,
    },
}

/// Cloneable, `'static` cancellation view that a runtime may retain in a store.
///
/// The probe deliberately exposes no mutation. The activation runner owns the
/// cancellation state and the execution backend can only observe it from an
/// epoch callback or another non-cooperative interruption checkpoint.
pub trait ExecutionCancellationProbe: Send + Sync {
    fn is_cancelled(&self) -> bool;
    fn reason(&self) -> Option<String>;
}

pub trait ExecutionCancellation: Send + Sync {
    fn activation_id(&self) -> &ActivationId;
    fn is_cancelled(&self) -> bool;
    fn reason(&self) -> Option<String>;

    /// The node's already admitted activation-scoped transaction access. This
    /// optional host port cannot be selected or constructed by a guest and is
    /// never retained by a preparation/cache entry. Stateless owners omit it.
    fn transaction_host(&self) -> Option<Arc<dyn transaction::TransactionHost>> {
        None
    }

    /// The activation owner's existing accounting state, when available.
    /// Backends clone this handle instead of admitting or registering a second
    /// ledger. The owner retains responsibility for terminal finalization.
    fn budget_accounting(&self) -> Option<&latent_core::ActivationBudget> {
        None
    }

    /// Admission's original wall/monotonic deadline, when supplied by the
    /// activation owner. Backends preserve this instant through queueing rather
    /// than recalculating a fresh duration from a later wall-clock sample.
    /// Legacy direct callers may omit it; node orchestration supplies it.
    fn effective_deadline(&self) -> Option<&latent_core::EffectiveDeadline> {
        self.budget_accounting()
            .map(latent_core::ActivationBudget::deadline)
    }

    /// Returns a live cancellation view suitable for a runtime-owned callback.
    ///
    /// Legacy handles remain source-compatible. They are still checked before
    /// invocation, but cannot interrupt a running guest unless they expose a
    /// probe.
    fn probe(&self) -> Option<Arc<dyn ExecutionCancellationProbe>> {
        None
    }
}

/// Backend proof describing whether the generic cell can be reused.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ExecutionCleanup {
    Reusable,
    /// The original cell stays occupied until the transaction retires the
    /// capability custody that the backend transferred out of the guest Store.
    AwaitingTransactionCompletion,
    Quarantine {
        reason: String,
    },
}

/// Host observation of the actual guest return, independent of diagnostics.
/// Only a trusted execution backend produces this value; no WIT import or
/// guest-provided trap metadata can select it.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum HostResultDisposition {
    #[default]
    Observed,
    /// The guest call completed successfully, but its result could not be
    /// encoded by the host. This does not certify a terminal guest fault.
    UnavailableAfterReturn,
}

/// Invocation result plus the backend's cleanup proof.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExecutionReport {
    pub outcome: Result<GuestOutcome, PlatformError>,
    pub cleanup: ExecutionCleanup,
    pub host_result: HostResultDisposition,
}

impl ExecutionReport {
    #[must_use]
    pub fn reusable(outcome: Result<GuestOutcome, PlatformError>) -> Self {
        Self {
            outcome,
            cleanup: ExecutionCleanup::Reusable,
            host_result: HostResultDisposition::Observed,
        }
    }

    #[must_use]
    pub fn quarantine(
        outcome: Result<GuestOutcome, PlatformError>,
        reason: impl Into<String>,
    ) -> Self {
        Self {
            outcome,
            cleanup: ExecutionCleanup::Quarantine {
                reason: reason.into(),
            },
            host_result: HostResultDisposition::Observed,
        }
    }
}

pub trait ExecutionBackend: Send + Sync {
    fn backend_id(&self) -> &str;

    /// Computes this backend's immutable engine compatibility identity without
    /// coupling activation orchestration to a particular runtime implementation.
    fn preparation_key(&self, _release: &ReleaseDigest) -> Result<PreparationKey, PlatformError> {
        Err(owned_preparation_unsupported())
    }

    /// Pins immutable prepared state until the returned affine owner is consumed
    /// by invocation or dropped. It must not retain a running guest store.
    fn prepare_for_use<'a>(
        &'a self,
        _artifact: &'a CapsuleArtifact,
        _key: &'a PreparationKey,
    ) -> BoxFuture<'a, Result<PreparedUse, PlatformError>> {
        Box::pin(async { Err(owned_preparation_unsupported()) })
    }

    /// Materializes through one repository source. Implementations may acquire
    /// an authenticated immutable cache pin before loading component bytes.
    /// The default freshly fetches and verifies the full artifact. A sealed
    /// preparation source delegates all reads to its owner, including fallback.
    fn prepare_from_repository<'a>(
        &'a self,
        repository: &'a dyn ArtifactRepository,
        key: &'a PreparationKey,
    ) -> BoxFuture<'a, Result<PreparedActivation, PlatformError>> {
        Box::pin(prepared_activation::prepare(self, repository, key))
    }

    /// Acquires immutable code readiness before assigning an execution cell.
    /// A backend may retain this owned repository during bounded background work.
    /// The compatibility default wraps the original prepared owner intact; it
    /// cannot promise that an external backend defers instance reservations.
    fn prepare_ready_from_repository<'a>(
        &'a self,
        repository: Arc<dyn ArtifactRepository>,
        key: PreparationKey,
    ) -> BoxFuture<'a, Result<PreparedReadiness, PlatformError>> {
        Box::pin(async move {
            self.prepare_from_repository(repository.as_ref(), &key)
                .await
                .map(PreparedReadiness::from_activation)
        })
    }

    /// Opts into finite waits around failed, read-only currentness observations.
    /// The caller supplies its executor's clock/timer and retains the original
    /// deadline, cancellation and ownership of this one preparation future.
    /// This does not authorize replaying compilation, materialization or guest
    /// execution. Backends which do not support it preserve their old behavior.
    fn prepare_ready_from_repository_with_wait<'a>(
        &'a self,
        repository: Arc<dyn ArtifactRepository>,
        key: PreparationKey,
        _wait: &'a dyn PreparationReadWait,
    ) -> BoxFuture<'a, Result<PreparedReadiness, PlatformError>> {
        self.prepare_ready_from_repository(repository, key)
    }

    /// Canonicalizes parameters using this readiness owner's actual component
    /// types before a durable command claim. Retains its original pin, deadline,
    /// budget and cancellation; no cell, Store or guest may be created. Generic
    /// JSON rewriting and the legacy backend fallback cannot certify this input.
    fn canonicalize_transaction_input<'a>(
        &'a self,
        ready: PreparedReadiness,
        _envelope: &'a ActivationEnvelope,
        _budget: &'a latent_core::ActivationBudget,
        _wait: &'a dyn PreparationReadWait,
    ) -> BoxFuture<'a, Result<(PreparedReadiness, CanonicalTransactionInput), PlatformError>> {
        Box::pin(async move {
            drop(ready);
            Err(PlatformError {
                code: PlatformErrorCode::IncompatibleContract,
                message: "prepared transaction parameter codec is unavailable".to_owned(),
                retryable: false,
                details: Vec::new(),
            })
        })
    }

    /// Converts the same readiness pin into activation ownership after a cell
    /// is assigned. It must not repeat repository lookup or compilation.
    fn materialize_ready(
        &self,
        ready: PreparedReadiness,
    ) -> Result<PreparedActivation, PlatformError> {
        ready
            .into_activation()
            .map_err(|_| owned_preparation_unsupported())
    }

    /// Consumes and rechecks the ORIGINAL readiness pin to describe actual
    /// preparation without reserving a cell, creating a Store or invoking code.
    /// Unsupported backends retire their pin and report unavailable context.
    fn inspect_ready(
        &self,
        ready: PreparedReadiness,
    ) -> Result<PreparationInspection, PlatformError> {
        drop(ready);
        Err(owned_preparation_unsupported())
    }

    /// Retains the same readiness owner while an opt-in backend waits only for
    /// its final read-only currentness check, before materializing exactly once.
    /// The caller must bound this future by its original deadline/cancellation.
    /// The default calls the synchronous method once and never consults the
    /// timer or retries a failed materialization. Dropping even an unpolled
    /// future releases the readiness owner.
    fn materialize_ready_with_wait<'a>(
        &'a self,
        ready: PreparedReadiness,
        _wait: &'a dyn PreparationReadWait,
    ) -> BoxFuture<'a, Result<PreparedActivation, PlatformError>> {
        Box::pin(async move { self.materialize_ready(ready) })
    }

    /// Invoke with the immutable descriptor already retained by the pin.
    /// Backends that require a private value receive an ordinary request.
    /// The same single-use pin stays responsible for physical reclamation.
    fn invoke_shared_prepared<'a>(
        &'a self,
        request: SharedExecutionRequest,
        prepared: PreparedUse,
        cancellation: &'a dyn ExecutionCancellation,
    ) -> BoxFuture<'a, ExecutionReport> {
        self.invoke_prepared_contained(
            request.map_descriptor(Arc::unwrap_or_clone),
            prepared,
            cancellation,
        )
    }

    /// Consumes one prepared-state owner. The returned future owns synchronous
    /// reclamation even if it is never polled, cancelled, or unwinds.
    fn invoke_prepared_contained<'a>(
        &'a self,
        _request: ExecutionRequest,
        prepared: PreparedUse,
        _cancellation: &'a dyn ExecutionCancellation,
    ) -> BoxFuture<'a, ExecutionReport> {
        Box::pin(async move {
            drop(prepared);
            ExecutionReport::reusable(Err(owned_preparation_unsupported()))
        })
    }

    fn prepare<'a>(
        &'a self,
        artifact: &'a CapsuleArtifact,
        key: &'a PreparationKey,
    ) -> BoxFuture<'a, Result<PreparedComponent, PlatformError>>;

    fn invoke<'a>(
        &'a self,
        request: ExecutionRequest,
        cancellation: &'a dyn ExecutionCancellation,
    ) -> BoxFuture<'a, Result<GuestOutcome, PlatformError>>;

    /// Invokes the guest and returns explicit cell-reuse evidence.
    ///
    /// Backends that do not override this method are conservatively treated as
    /// unable to prove safe reuse. This prevents a new orchestrator from silently
    /// returning a potentially contaminated cell merely because it is wrapping a
    /// legacy backend.
    fn invoke_contained<'a>(
        &'a self,
        request: ExecutionRequest,
        cancellation: &'a dyn ExecutionCancellation,
    ) -> BoxFuture<'a, ExecutionReport> {
        Box::pin(async move {
            ExecutionReport::quarantine(
                self.invoke(request, cancellation).await,
                "execution backend did not provide a cleanup proof",
            )
        })
    }

    fn release<'a>(
        &'a self,
        prepared: PreparedComponent,
    ) -> BoxFuture<'a, Result<(), PlatformError>>;
}

fn owned_preparation_unsupported() -> PlatformError {
    PlatformError {
        code: PlatformErrorCode::IncompatibleContract,
        message: "execution backend does not support owned preparation".to_owned(),
        retryable: false,
        details: Vec::new(),
    }
}

pub trait ExecutionBackendRegistry: Send + Sync {
    fn get(&self, backend_id: &str) -> Option<&dyn ExecutionBackend>;
    fn list(&self) -> Vec<String>;
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn existing_report_constructors_keep_host_result_observed() {
        for report in [
            ExecutionReport::reusable(Err(owned_preparation_unsupported())),
            ExecutionReport::quarantine(Err(owned_preparation_unsupported()), "cleanup"),
        ] {
            assert_eq!(report.host_result, HostResultDisposition::Observed);
        }
    }

    #[test]
    fn budget_dimensions_have_deterministic_interruption_mappings() {
        assert_eq!(
            GuestInterruptionKind::for_budget_dimension(BudgetDimension::CpuFuel),
            Some(GuestInterruptionKind::FuelExhausted)
        );
        assert_eq!(
            GuestInterruptionKind::for_budget_dimension(BudgetDimension::MemoryBytes),
            Some(GuestInterruptionKind::MemoryExhausted)
        );
        assert_eq!(
            GuestInterruptionKind::for_budget_dimension(BudgetDimension::WallTime),
            Some(GuestInterruptionKind::DeadlineExceeded)
        );
        assert_eq!(
            GuestInterruptionKind::for_budget_dimension(BudgetDimension::LogBytes),
            None
        );
    }
}
