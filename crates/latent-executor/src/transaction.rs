//! Engine-neutral activation-scoped state/intent access. Implementations must
//! retain the original authority, deadline, ledger and physical store owners;
//! these descriptive DTOs do not grant execution or commitment authority.

use latent_core::{transaction_contract::Value, ActivationBudget, ActivationId, BoxFuture};

/// Original immutable claim selected by the trusted command host. These
/// descriptive identifiers convey neither read permission nor commit authority.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TransactionStagingIdentity {
    pub command_id: String,
    /// Canonical decimal attempt from the admitted command record.
    pub attempt_id: String,
    pub transaction_id: String,
    pub publication_id: String,
}

/// Observed only after insertion of a successfully captured intent. Provisional
/// budget reservations, running state and guest metadata cannot produce it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TransactionStagingProgress {
    pub staged_mutations: u32,
    pub captured_intents: u32,
    pub state_write_bytes: u64,
}

/// A trusted manager supplies this bounded observer before guest access.
/// Reporting performs no native I/O and changes no business/commit disposition.
pub trait TransactionStagingObserver: Send + Sync {
    fn observe(&self, progress: TransactionStagingProgress);
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Command,
    Query,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StateFailure {
    PermissionDenied,
    InvalidKey,
    InvalidValue,
    InvalidLimit,
    InvalidCursor,
    StaleInput,
    Conflict,
    ReadBudgetExhausted,
    WriteBudgetExhausted,
    HandleClosed,
    WrongActivation,
    WrongMode,
    UnsupportedVersion,
    Cancelled,
    Unavailable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum IntentFailure {
    PermissionDenied,
    InvalidBinding,
    InvalidOperation,
    InvalidPayload,
    InvalidExpiry,
    CountLimit,
    ByteLimit,
    HandleClosed,
    WrongActivation,
    WrongMode,
    UnsupportedProfile,
    Cancelled,
    Unavailable,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ViewIdentity {
    pub namespace: String,
    pub incarnation: String,
    pub version: Vec<u8>,
    pub state_schema: String,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CommandInfo {
    pub view: ViewIdentity,
    pub command_id: String,
    pub attempt_id: String,
    pub entity: Option<String>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct VersionedValue {
    pub value: Value,
    pub version: Vec<u8>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Entry {
    pub key: Vec<u8>,
    pub value: VersionedValue,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PageInfo {
    pub view: ViewIdentity,
    pub entry_count: u32,
    pub encoded_bytes: u64,
    pub has_more: bool,
    pub next_cursor: Option<Vec<u8>>,
}
#[derive(Debug)]
pub struct Page {
    pub info: PageInfo,
    pub entries: Vec<Entry>,
}
#[derive(Debug)]
pub struct Intent {
    pub binding: String,
    pub operation: String,
    pub payload: Value,
    pub expires_at_unix_millis: Option<u64>,
}

/// Keeps the configured host's real byte reservation through canonical lowering
/// or page-resource destruction. Only trusted host adapters construct owners.
pub struct RetainedTransfer {
    owner: Box<dyn std::any::Any + Send + Sync>,
}
impl RetainedTransfer {
    #[must_use]
    pub fn new(owner: Box<dyn std::any::Any + Send + Sync>) -> Self {
        Self { owner }
    }

    /// Recover the concrete owner only within the trusted receiving adapter.
    pub fn into_owner<T: std::any::Any + Send + Sync>(self) -> Result<T, StateFailure> {
        self.owner
            .downcast::<T>()
            .map(|owner| *owner)
            .map_err(|_| StateFailure::PermissionDenied)
    }
}

/// One host-selected mode and scope for one real activation. Acquisition is
/// once-only even after guest drop; every method rechecks current authority.
/// No method exposes a namespace selector, native view, provider or commit.
pub trait TransactionHost: Send + Sync {
    /// Only command hosts expose an original claim. No guest-visible WIT method
    /// can bind an observer or supply the identifiers.
    fn staging_identity(&self) -> Option<TransactionStagingIdentity> {
        None
    }
    fn bind_staging_observer(
        &self,
        _observer: std::sync::Arc<dyn TransactionStagingObserver>,
    ) -> Result<(), StateFailure> {
        Err(StateFailure::UnsupportedVersion)
    }
    /// Trusted execution completion only. There is no guest-visible WIT method
    /// for this signal; implementations retain unavailable observations
    /// monotonically, even after guest access has physically closed.
    fn observe_host_result(&self, disposition: crate::HostResultDisposition);
    fn activation_id(&self) -> &ActivationId;
    fn mode(&self) -> Mode;
    fn budget(&self) -> &ActivationBudget;
    fn acquire(&self, mode: Mode) -> Result<(), StateFailure>;
    fn release(&self, mode: Mode);
    fn view_identity(&self) -> Result<ViewIdentity, StateFailure>;
    fn command_info(&self) -> Result<CommandInfo, StateFailure>;
    fn authorize_read(&self) -> Result<(), StateFailure>;
    fn retain_transfer(&self, bytes: usize) -> Result<RetainedTransfer, StateFailure>;
    fn read<'a>(
        &'a self,
        key: Vec<u8>,
    ) -> BoxFuture<'a, Result<Option<VersionedValue>, StateFailure>>;
    fn scan<'a>(
        &'a self,
        prefix: Vec<u8>,
        limit: u32,
        cursor: Option<Vec<u8>>,
    ) -> BoxFuture<'a, Result<Page, StateFailure>>;
    fn put<'a>(&'a self, key: Vec<u8>, value: Value) -> BoxFuture<'a, Result<(), StateFailure>>;
    /// Trusted local-provider custody accompanies its verified inline value.
    fn put_retained<'a>(
        &'a self,
        _key: Vec<u8>,
        _value: Value,
        _owner: RetainedTransfer,
    ) -> BoxFuture<'a, Result<(), StateFailure>> {
        Box::pin(async { Err(StateFailure::UnsupportedVersion) })
    }

    /// Invoked by the original host only after destroying guest access.
    fn finish_retained_payloads(&self, _session: RetainedTransfer) -> Result<bool, StateFailure> {
        Err(StateFailure::UnsupportedVersion)
    }

    /// Hold the actual post-Store observer through native completion. The
    /// observer runs once, before the original execution cell can be released.
    fn defer_guest_cleanup(
        &self,
        _check: Box<dyn FnOnce() -> bool + Send>,
    ) -> Result<(), StateFailure> {
        Err(StateFailure::UnsupportedVersion)
    }

    fn finish_deferred_cleanup(&self) -> bool {
        false
    }

    fn delete<'a>(&'a self, key: Vec<u8>) -> BoxFuture<'a, Result<(), StateFailure>>;
    fn stage<'a>(&'a self, intent: Intent) -> BoxFuture<'a, Result<u32, IntentFailure>>;
    /// Trusted retention follows the exact sequence returned for this intent.
    fn stage_retained(
        &self,
        _intent: Intent,
        _owner: RetainedTransfer,
    ) -> BoxFuture<'_, Result<u32, IntentFailure>> {
        Box::pin(async { Err(IntentFailure::UnsupportedProfile) })
    }

    /// Bind one verified local object to the command's eventual terminal value.
    fn retain_result(&self, _owner: RetainedTransfer) -> Result<(), StateFailure> {
        Err(StateFailure::UnsupportedVersion)
    }
    /// Invoked by the real Store's host-state destructor after guest references
    /// are severed. This closes guest access; pending physical IO stays owned.
    fn finish_guest_access(&self);
}
