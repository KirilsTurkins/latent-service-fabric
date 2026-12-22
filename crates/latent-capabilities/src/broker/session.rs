use super::{
    busy, capacity, checked_text, denied, stopped, token, ActivationCapabilityBroker, Charge,
    CompiledCapabilityPlan, Inner, Kind, PlatformError,
};
use latent_artifacts::ReleaseUseEligibility;
use latent_core::{ActivationBudget, ActivationId, InvocationPrincipal, Metadata, PrincipalKind};
use latent_executor::{
    ExecutionCancellation, ExecutionCancellationProbe, ExecutionRequest, PreparedComponent,
};
use latent_policy::capability::{
    CallRestrictions, CapabilityCeiling, EvaluationInput, ResourceRequest, ResourceTarget,
    SealedPolicyDecision,
};
use std::borrow::Borrow;
use std::sync::{
    atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering},
    Arc, Mutex, RwLock, Weak,
};

pub(in crate::broker) mod native_backing;
pub(in crate::broker) mod native_handle;
mod shared;
pub(in crate::broker) use shared::{Prepared as PreparedShared, Shared, SharedWeak};
pub(in crate::broker) type SessionCoreOwner = shared::Shared<SessionCore>;
pub(in crate::broker) type StatsOwner = shared::Shared<Stats>;
pub(in crate::broker) type HandleEntryOwner = shared::Shared<HandleEntry>;

mod pending;
pub(super) use pending::PendingBinding;
mod transaction_imports;

/// Wire lookup data. Knowing or constructing this value grants no authority.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct GuestCapabilityHandle {
    slot: u16,
    incarnation: u64,
}
impl GuestCapabilityHandle {
    #[must_use]
    pub const fn from_wire(slot: u16, incarnation: u64) -> Self {
        Self { slot, incarnation }
    }
    #[must_use]
    pub const fn wire_parts(self) -> (u16, u64) {
        (self.slot, self.incarnation)
    }
}
pub(super) struct Stats {
    pub tenant: latent_core::TenantId,
    pub closed: AtomicBool,
    pub handles: AtomicUsize,
    pub calls: AtomicUsize,
    pub waiting: AtomicUsize,
    pub results: AtomicUsize,
    pub buffer_bytes: AtomicUsize,
    _metadata: Charge,
    // Tenant String drops before its own native backing guard.
    _native_owned: Option<latent_core::HostMemoryReservation>,
}
impl Stats {
    fn retains_resources(&self) -> bool {
        self.handles.load(Ordering::Acquire) != 0
            || self.calls.load(Ordering::Acquire) != 0
            || self.results.load(Ordering::Acquire) != 0
            || self.waiting.load(Ordering::Acquire) != 0
            || self.buffer_bytes.load(Ordering::Acquire) != 0
    }
}

#[derive(Default, Clone)]
pub(super) struct RegistryEntry {
    pub core: shared::SharedWeak<SessionCore>,
    pub stats: shared::SharedWeak<Stats>,
}
impl RegistryEntry {
    pub(super) fn held_by(&self, tenant: &latent_core::TenantId) -> bool {
        self.stats.upgrade().is_some_and(|stats| {
            stats.tenant == *tenant && (self.core.strong_count() != 0 || stats.retains_resources())
        })
    }

    fn reusable(&self) -> bool {
        self.core.strong_count() == 0
            && self
                .stats
                .upgrade()
                .is_none_or(|stats| !stats.retains_resources())
    }
}
struct HandleLifetime {
    stats: StatsOwner,
    counted: AtomicBool,
}
impl Drop for HandleLifetime {
    fn drop(&mut self) {
        if self.counted.load(Ordering::Acquire) {
            self.stats.handles.fetch_sub(1, Ordering::AcqRel);
        }
    }
}
pub(super) struct HandleEntry {
    pub id: GuestCapabilityHandle,
    pub binding: usize,
    pub operation: String,
    pub resource: ResourceRequest,
    _metadata: Charge,
    _slot: Charge,
    lifetime: HandleLifetime,
    // All owned resource text drops before this original payload refund.
    _native_owned: Option<latent_core::HostMemoryReservation>,
}
pub(super) struct SessionState {
    pub slots: Vec<Option<HandleEntryOwner>>,
}
impl Drop for SessionCore {
    fn drop(&mut self) {
        // A failed open never closes. Shared copies and diagnostic readers
        // release this core exactly once, after the last strong reference.
        if self.owner.limits.maximum_sessions_per_tenant.is_none()
            || !self.stats.closed.load(Ordering::Acquire)
        {
            return;
        }
        // A child has its own local memory ledger. Its runtime owner counts
        // belong to the shared root and are sampled only on that root.
        self.budget
            .report_retired_memory(&self.owner.retired_memory);
        self.budget
            .report_closed_runtime(&self.owner.closed_runtime_lifecycle);
        if let Some(samples) = self.budget.root_runtime_samples() {
            for (index, (_, peak, refused)) in samples.into_iter().enumerate() {
                if peak != 0 {
                    let _ = self.owner.closed_runtime_peak_sums[index].fetch_update(
                        Ordering::Relaxed,
                        Ordering::Relaxed,
                        |n| Some(n.saturating_add(u64::from(peak))),
                    );
                }
                if refused {
                    let _ = self.owner.closed_runtime_refusals[index].fetch_update(
                        Ordering::Relaxed,
                        Ordering::Relaxed,
                        |n| n.checked_add(1),
                    );
                }
            }
        }
    }
}

impl SessionCore {
    pub(super) fn observe_diagnostic(
        &self,
        diagnostic: latent_core::diagnostic::ActivationDiagnostic,
    ) {
        if let Some(sink) = self.owner.diagnostic_sink.get() {
            sink.record(&self.plan.target.tenant, &self.activation_id, diagnostic);
        }
    }
}

pub(super) struct SessionCore {
    pub owner: Arc<Inner>,
    pub plan: Arc<CompiledCapabilityPlan>,
    pub activation_id: ActivationId,
    pub root_activation_id: ActivationId,
    pub parent_activation_id: Option<ActivationId>,
    pub principal: InvocationPrincipal,
    pub budget: ActivationBudget,
    pub deadline: latent_core::EffectiveDeadline,
    pub probe: Arc<dyn ExecutionCancellationProbe>,
    pub stats: StatsOwner,
    pub state: Mutex<SessionState>,
    // Dispatched work owns its row; revalidation only needs to serialize with
    // session closure. It must not monopolize unrelated handle admission.
    pub active_call_scope: RwLock<()>,
    pub random_bytes: AtomicUsize,
    pub metrics: Mutex<super::metrics::SessionUsage>,
    pub(super) network: super::network::NetworkUsage,
    web_context: bool,
    _metadata: Charge,
    _slot: Charge,
    // All copied identity Strings and the slot Vec drop before refund.
    _native_owned: Option<latent_core::HostMemoryReservation>,
}
/// Affine activation lifetime. It is never retained by a prepared component.
pub struct CapabilitySession {
    pub(super) core: SessionCoreOwner,
    // Only the original Store owner closes the scope. A short internal view
    // borrows an already-owned operation; it cannot reopen or prolong authority.
    close_on_drop: bool,
}

/// The trusted execution owner retired guest access while preserving the
/// original session identity for a command that still needs to settle.
pub struct RetiredCapabilitySession {
    core: SessionCoreOwner,
}

impl RetiredCapabilitySession {
    #[must_use]
    pub fn matches_session(&self, session: &CapabilitySession) -> bool {
        Shared::ptr_eq(&self.core, &session.core)
    }

    pub(super) fn check(&self, session: &SessionCoreOwner) -> Result<(), PlatformError> {
        if !Shared::ptr_eq(&self.core, session) {
            return Err(denied());
        }
        self.core.check_cancel_and_deadline()
    }
}
/// Store-owned resource-table backing storage, independent of provider permits.
/// It counts as a retained host handle until actual table destruction.
pub struct SessionResourceTableReservation {
    core: SessionCoreOwner,
    _metadata: Charge,
    _slot: Charge,
}
#[allow(dead_code)]
struct OriginalResourceTableLayout {
    core: SessionCoreOwner,
    metadata: super::ownership::OriginalChargeLayout,
    slot: super::ownership::OriginalChargeLayout,
}
impl Drop for OriginalResourceTableLayout {
    fn drop(&mut self) {}
}
const _: () = {
    assert!(
        std::mem::size_of::<SessionResourceTableReservation>()
            == std::mem::size_of::<OriginalResourceTableLayout>()
    );
    assert!(
        std::mem::align_of::<SessionResourceTableReservation>()
            == std::mem::align_of::<OriginalResourceTableLayout>()
    );
    assert!(
        std::mem::size_of::<Option<SessionResourceTableReservation>>()
            == std::mem::size_of::<Option<OriginalResourceTableLayout>>()
    );
};
impl SessionResourceTableReservation {
    pub(in crate::broker) fn set_stream_scope_tag(&mut self, tag: u32) {
        self._slot.set_identity_tag(tag);
    }
    pub(in crate::broker) fn stream_scope_tag(&self) -> u32 {
        self._slot.identity_tag()
    }
    /// Admit the exact future backing before its source-owned builder runs.
    pub fn prepare_io_future<Make, F>(
        &self,
        make: Make,
    ) -> Result<crate::broker::io::PreparedIoFuture<Make, F>, PlatformError>
    where
        Make: FnOnce() -> F,
    {
        self.with_session(|session| session.prepare_io_future(make))
    }
    /// Admit F before creating/moving effectful Args; factory itself stays private.
    pub fn prepare_io_future_with<Make, F, Args>(
        &self,
        make: Make,
    ) -> Result<crate::broker::io::PreparedIoFutureWith<Make, F, Args>, PlatformError>
    where
        Make: FnOnce(Args) -> F,
    {
        self.with_session(|session| session.prepare_io_future_with(make))
    }
    /// Prepay table backing from this table's original activation ledger.
    /// The broker metadata reservation is a separate node/session bound.
    /// Retain the returned guard until the allocation is actually destroyed.
    /// Phase1 keeps its existing accounting and returns no native reservation.
    pub fn reserve_native_backing(
        &self,
        bytes: u64,
    ) -> Result<Option<latent_core::HostMemoryReservation>, PlatformError> {
        if !self.core.budget.profile().supports_descendants() {
            return Ok(None);
        }
        self.with_session(|session| session.reserve_host_memory(bytes))
            .map(Some)
    }

    /// Re-enter only the original sealed session. Every new provider operation
    /// still requires current admission and a guarded policy/audit dispatch.
    pub fn with_session<T>(&self, inspect: impl FnOnce(&CapabilitySession) -> T) -> T {
        CapabilitySession::with_work_scope(self.core.clone(), inspect)
    }
}

impl Drop for SessionResourceTableReservation {
    fn drop(&mut self) {
        self.core.stats.handles.fetch_sub(1, Ordering::AcqRel);
    }
}
/// Compact tenant-scoped accounting only; no plan, provider or guest Store.
#[derive(Clone)]
pub struct CapabilitySessionObserver {
    stats: StatsOwner,
    owner: Weak<Inner>,
}

enum Retirement {
    Retired,
    Contended,
    Unproven,
}

impl CapabilitySessionObserver {
    #[must_use]
    pub fn reserved_buffer_bytes(&self) -> usize {
        self.stats.buffer_bytes.load(Ordering::Acquire)
    }
    #[must_use]
    pub fn is_closed(&self) -> bool {
        self.stats.closed.load(Ordering::Acquire)
    }
    #[must_use]
    pub fn live_calls(&self) -> usize {
        self.stats.calls.load(Ordering::Acquire) + self.stats.waiting.load(Ordering::Acquire)
    }
    #[must_use]
    pub fn retained_results(&self) -> usize {
        self.stats.results.load(Ordering::Acquire)
    }
    #[must_use]
    pub fn retained_handles(&self) -> usize {
        self.stats.handles.load(Ordering::Acquire)
    }
    #[must_use]
    pub fn is_quiescent(&self) -> bool {
        self.is_closed()
            && self.live_calls() == 0
            && self.retained_results() == 0
            && self.retained_handles() == 0
            && self.reserved_buffer_bytes() == 0
    }

    /// Once the original Store is destroyed, only sealed completion handle
    /// ownership may remain. Physical calls and lowerings still block handoff.
    #[must_use]
    pub fn can_wait_for_completion(&self) -> bool {
        self.is_closed()
            && self.live_calls() == 0
            && self.retained_results() == 0
            && self.reserved_buffer_bytes() == 0
    }

    /// Called after the original command has retired its native payload
    /// custody. Prove retirement of the resource table and registry as usual.
    #[must_use]
    pub fn retire_after_completion(&self) -> bool {
        matches!(self.retire_registry(), Retirement::Retired)
    }

    fn retire_registry(&self) -> Retirement {
        if !self.is_quiescent() {
            return Retirement::Unproven;
        }
        let Some(owner) = self.owner.upgrade() else {
            return Retirement::Unproven;
        };
        let mut entries = match owner.sessions.try_lock() {
            Ok(entries) => entries,
            Err(std::sync::TryLockError::WouldBlock) => return Retirement::Contended,
            Err(std::sync::TryLockError::Poisoned(_)) => return Retirement::Unproven,
        };
        // Stats is private to this published core/entry and held strongly here:
        // its pointer cannot be reused while this observer still exists.
        let Some(entry) = entries
            .iter_mut()
            .find(|entry| entry.stats.ptr_eq_shared(&self.stats))
        else {
            // Another session already replaced the original reusable entry.
            return Retirement::Retired;
        };
        if entry.core.strong_count() != 0 || !self.is_quiescent() {
            return Retirement::Unproven;
        }
        let retired = std::mem::take(entry);
        drop(entries);
        // Destroy both actual Weak headers before their original billing drops.
        // No ledger/destructor work is performed under the registry mutex.
        drop(retired);
        Retirement::Retired
    }

    pub async fn after_store_dropped_async(
        &self,
        outcome: Result<latent_executor::GuestOutcome, PlatformError>,
        cancellation: &dyn ExecutionCancellation,
    ) -> latent_executor::ExecutionReport {
        let mut remaining = 8_u8;
        let retired = std::future::poll_fn(|context| {
            use std::task::Poll;
            match self.retire_registry() {
                Retirement::Retired => Poll::Ready(true),
                Retirement::Contended
                    if remaining > 0
                        && !cancellation.is_cancelled()
                        && self.owner.upgrade().is_some_and(|owner| {
                            cancellation.effective_deadline().is_some_and(|deadline| {
                                !deadline.is_expired_at(owner.clock.monotonic_now())
                            })
                        }) =>
                {
                    remaining -= 1;
                    context.waker().wake_by_ref();
                    Poll::Pending
                }
                _ => Poll::Ready(false),
            }
        })
        .await;
        self.report(outcome, retired)
    }
    /// The embedder calls this after destroying the guest future and Store.
    /// Queue owners, blocking jobs, streams and lowering/consumer leases all
    /// prevent reuse; a timeout response or finalized ledger is insufficient.
    #[must_use]
    pub fn after_store_dropped(
        &self,
        outcome: Result<latent_executor::GuestOutcome, PlatformError>,
    ) -> latent_executor::ExecutionReport {
        self.report(outcome, self.retire_after_completion())
    }

    fn report(
        &self,
        outcome: Result<latent_executor::GuestOutcome, PlatformError>,
        retired: bool,
    ) -> latent_executor::ExecutionReport {
        // Count only the decision handed to the embedder. Polls, retries
        // and observation of an otherwise idle session are not decisions.
        if let Some(owner) = self.owner.upgrade() {
            if owner.limits.maximum_sessions_per_tenant.is_some() {
                let counter = if retired {
                    &owner.store_reuse_reports
                } else {
                    &owner.store_quarantine_reports
                };
                let _ = counter.fetch_update(Ordering::Relaxed, Ordering::Relaxed, |value| {
                    value.checked_add(1)
                });
            }
        }
        if retired {
            latent_executor::ExecutionReport::reusable(outcome)
        } else {
            latent_executor::ExecutionReport::quarantine(
                outcome,
                "capability work or lowering ownership remains",
            )
        }
    }
}
fn check_envelope(
    plan: &CompiledCapabilityPlan,
    request: &ExecutionRequest<impl Borrow<PreparedComponent>>,
    cancellation: &dyn ExecutionCancellation,
    publication: &ReleaseUseEligibility,
    budget: &ActivationBudget,
    deadline: &latent_core::EffectiveDeadline,
) -> Result<(), PlatformError> {
    let revision = request
        .activation
        .resolved_revision
        .as_ref()
        .ok_or_else(denied)?;
    let actor = &request.activation.principal;
    let prepared = request.prepared.borrow();
    if !plan.target.matches(revision)
        || revision.target != request.activation.target
        || prepared.key.publication.as_ref() != Some(publication.publication())
        || &prepared.key.release != publication.release()
        || actor.tenant.as_ref() != Some(&plan.target.tenant)
        || actor.kind == PrincipalKind::Anonymous
        || !token(&actor.subject)
        || actor.service.as_ref().is_some_and(|s| !token(&s.0))
        || !token(&request.activation.activation_id.0)
        || cancellation.activation_id() != &request.activation.activation_id
        || budget
            .deadline()
            .monotonic()
            .is_some_and(|limit| deadline.monotonic().is_none_or(|actual| actual > limit))
        || request
            .activation
            .deadline_unix_millis
            .is_some_and(|limit| deadline.unix_millis().is_none_or(|actual| actual > limit))
        || budget.granted() != &request.budget
        || request.activation.budget != request.budget
        || !transaction_imports::matches(
            plan,
            request,
            publication.web_projection().is_some(),
            cancellation,
            budget,
        )
    {
        return Err(denied());
    }
    Ok(())
}
// Web metadata includes core invocation context, which has no provider binding.
// Only the sealed web projection selects this form; provider imports still match
// the exact compiled plan once each, with no unknown or duplicate imports.
pub(super) fn imports_match<D>(
    plan: &CompiledCapabilityPlan,
    request: &ExecutionRequest<D>,
    web_projection: bool,
) -> bool {
    const CONTEXT: &str = "latent:context/context@0.1.0";
    let context_count = request
        .imports
        .iter()
        .filter(|i| i.contract == CONTEXT && i.capability.0 == CONTEXT)
        .count();
    request.imports.len() == plan.bindings.len() + usize::from(web_projection)
        && (!web_projection || context_count == 1)
        && plan.bindings.iter().all(|binding| {
            request
                .imports
                .iter()
                .filter(|import| {
                    import.contract == binding.provider.capability
                        && import.capability.0 == binding.provider.capability
                })
                .count()
                == 1
        })
}

impl ActivationCapabilityBroker {
    fn tenant_headroom(&self, sessions: &[RegistryEntry], tenant: &latent_core::TenantId) -> usize {
        let Some(limit) = self.inner.limits.maximum_sessions_per_tenant else {
            return self.inner.limits.maximum_sessions;
        };
        limit.saturating_sub(
            sessions
                .iter()
                .filter(|entry| entry.held_by(tenant))
                .count(),
        )
    }

    pub(super) fn reusable_session_slots(&self, sessions: &[RegistryEntry]) -> usize {
        let reusable = sessions.iter().filter(|entry| entry.reusable()).count();
        let remaining = self
            .inner
            .limits
            .maximum_sessions
            .saturating_sub(self.snapshot().sessions);
        reusable.min(remaining)
    }

    pub fn available_session_slots(
        &self,
        tenant: &latent_core::TenantId,
    ) -> Result<usize, PlatformError> {
        let live = self.inner.live.try_read().map_err(|_| busy())?;
        if !*live {
            return Ok(0);
        }
        let sessions = self.inner.sessions.try_lock().map_err(|_| busy())?;
        Ok(self
            .reusable_session_slots(&sessions)
            .min(self.tenant_headroom(&sessions, tenant)))
    }

    #[expect(
        clippy::too_many_lines,
        reason = "original admission, prepaid backing and registry publication form one closed boundary"
    )]
    pub fn open_session(
        &self,
        plan: Arc<CompiledCapabilityPlan>,
        request: &ExecutionRequest<impl Borrow<PreparedComponent>>,
        cancellation: &dyn ExecutionCancellation,
        publication: &ReleaseUseEligibility,
    ) -> Result<CapabilitySession, PlatformError> {
        let live = self.inner.live.try_read().map_err(|_| busy())?;
        if !*live || !Arc::ptr_eq(&plan.owner, &self.inner) || &plan.publication != publication {
            return Err(denied());
        }
        let actor = &request.activation.principal;
        let budget = cancellation.budget_accounting().ok_or_else(denied)?;
        let probe = cancellation.probe().ok_or_else(denied)?;
        let deadline = cancellation.effective_deadline().ok_or_else(denied)?;
        check_envelope(&plan, request, cancellation, publication, budget, deadline)?;
        plan.check_current()?;
        if cancellation.is_cancelled() || probe.is_cancelled() || budget.finalized().is_some() {
            return Err(stopped());
        }
        budget
            .check_deadline_at(self.inner.clock.monotonic_now())
            .map_err(|e| e.to_platform_error())?;
        // No slot, native memory or ledger has been reserved yet. Only this
        // lock observation can wait at the pre-guest admission boundary.
        let mut sessions = self
            .inner
            .sessions
            .try_lock()
            .map_err(|error| match error {
                std::sync::TryLockError::WouldBlock => super::registration_busy(),
                std::sync::TryLockError::Poisoned(_) => busy(),
            })?;
        if sessions
            .iter()
            .filter_map(|entry| entry.core.upgrade())
            .any(|s| s.budget.is_same_instance(budget))
        {
            return Err(denied());
        }
        if self.tenant_headroom(&sessions, &plan.target.tenant) == 0 {
            // The registry lock serializes admission. Readers need no lock
            // and cannot observe identities or individual refusal histories.
            let counter = &self.inner.tenant_session_refusals;
            counter.store(
                counter.load(Ordering::Relaxed).saturating_add(1),
                Ordering::Relaxed,
            );
            return Err(capacity());
        }
        let index = sessions
            .iter()
            .position(RegistryEntry::reusable)
            .ok_or_else(capacity)?;
        let slot = self.inner.counters.acquire(Kind::Session, 1)?;
        let metadata = self.inner.counters.acquire(
            Kind::Metadata,
            4096 + size_of::<super::metrics::SessionUsage>()
                + size_of::<super::network::NetworkUsage>()
                + self.inner.limits.maximum_handles_per_session
                    * std::mem::size_of::<Option<HandleEntryOwner>>(),
        )?;
        let stats_metadata = self.inner.counters.acquire(Kind::Metadata, 512)?;
        // Complete original-memory preparation before either Arc, identity
        // String or slot Vec allocation; no new authority is published here.
        let native_backing::Prepared {
            core: core_backing,
            stats: stats_backing,
            core_payload,
            stats_payload,
        } = native_backing::Prepared::reserve(
            budget,
            request,
            &plan.target.tenant.0,
            self.inner.limits.maximum_handles_per_session,
        )?;
        let mut slots = Vec::new();
        slots
            .try_reserve_exact(self.inner.limits.maximum_handles_per_session)
            .map_err(|_| capacity())?;
        slots.resize_with(self.inner.limits.maximum_handles_per_session, || None);
        let mut stats = Stats {
            tenant: plan.target.tenant.clone(),
            closed: AtomicBool::new(false),
            handles: AtomicUsize::new(0),
            calls: AtomicUsize::new(0),
            waiting: AtomicUsize::new(0),
            results: AtomicUsize::new(0),
            buffer_bytes: AtomicUsize::new(0),
            _metadata: stats_metadata,
            _native_owned: stats_payload,
        };
        if let Some(memory) = &mut stats._native_owned {
            memory.confirm();
        }
        let stats = stats_backing.allocate(stats);
        let mut core = SessionCore {
            owner: Arc::clone(&self.inner),
            plan,
            activation_id: ActivationId(checked_text(&request.activation.activation_id.0)?),
            root_activation_id: ActivationId(checked_text(
                &request.activation.root_activation_id.0,
            )?),
            parent_activation_id: request
                .activation
                .parent_activation_id
                .as_ref()
                .map(|id| checked_text(&id.0).map(ActivationId))
                .transpose()?,
            principal: InvocationPrincipal {
                subject: checked_text(&actor.subject)?,
                kind: actor.kind,
                tenant: actor.tenant.clone(),
                service: actor.service.clone(),
                claims: Metadata::new(),
            },
            budget: budget.clone(),
            deadline: deadline.clone(),
            probe,
            stats,
            random_bytes: AtomicUsize::new(0),
            metrics: Mutex::new(super::metrics::SessionUsage::default()),
            network: super::network::NetworkUsage::default(),
            web_context: publication.web_projection().is_some(),
            state: Mutex::new(SessionState { slots }),
            active_call_scope: RwLock::new(()),
            _metadata: metadata,
            _slot: slot,
            _native_owned: core_payload,
        };
        if let Some(memory) = &mut core._native_owned {
            memory.confirm();
        }
        let core = core_backing.allocate(core);
        core.check()?;
        // Registration and observation both take the registry lock first.
        if let Some(ledgers) = &self.inner.tenant_ledgers {
            use sha2::{Digest, Sha256};
            let key = Sha256::digest(core.stats.tenant.0.as_bytes()).into();
            ledgers.try_lock().map_err(|_| busy())?.track(key, budget);
        }
        sessions[index] = RegistryEntry {
            core: core.downgrade(),
            stats: core.stats.downgrade(),
        };
        Ok(CapabilitySession {
            core,
            close_on_drop: true,
        })
    }
}
impl SessionCore {
    pub(super) fn check(&self) -> Result<(), PlatformError> {
        if self.stats.closed.load(Ordering::Acquire) || self.budget.finalized().is_some() {
            return Err(stopped());
        }
        self.check_cancel_and_deadline()
    }

    fn check_cancel_and_deadline(&self) -> Result<(), PlatformError> {
        if self.probe.is_cancelled() {
            return Err(stopped());
        }
        if self
            .deadline
            .is_expired_at(self.owner.clock.monotonic_now())
        {
            return Err(super::error(
                latent_core::PlatformErrorCode::DeadlineExceeded,
                "capability-session-deadline",
            ));
        }
        Ok(())
    }
    pub(super) fn decision<'a>(
        &'a self,
        binding: usize,
        operation: &'a str,
        resource: ResourceTarget<'a>,
        input_bytes: u64,
        output_bytes: u64,
    ) -> Result<SealedPolicyDecision<'a>, PlatformError> {
        self.decision_with_streaming(
            binding,
            operation,
            resource,
            (input_bytes, output_bytes),
            false,
        )
    }
    pub(super) fn decision_with_streaming<'a>(
        &'a self,
        binding: usize,
        operation: &'a str,
        resource: ResourceTarget<'a>,
        dimensions: (u64, u64),
        streaming: bool,
    ) -> Result<SealedPolicyDecision<'a>, PlatformError> {
        self.check()?;
        self.policy_decision(binding, operation, resource, dimensions, streaming)
    }

    pub(super) fn retired_blob_decision<'a>(
        &'a self,
        binding: usize,
        namespace: &'a str,
        dimensions: (u64, u64),
    ) -> Result<SealedPolicyDecision<'a>, PlatformError> {
        self.policy_decision(
            binding,
            "open",
            ResourceTarget::Blob { namespace },
            dimensions,
            false,
        )
    }

    fn policy_decision<'a>(
        &'a self,
        binding: usize,
        operation: &'a str,
        resource: ResourceTarget<'a>,
        dimensions: (u64, u64),
        streaming: bool,
    ) -> Result<SealedPolicyDecision<'a>, PlatformError> {
        let (input_bytes, output_bytes) = dimensions;
        let binding = &self.plan.bindings[binding];
        let remaining_time = self
            .deadline
            .remaining_at(self.owner.clock.monotonic_now())
            .map_or(300_000, |d| {
                u64::try_from(d.as_nanos().div_ceil(1_000_000))
                    .unwrap_or(300_000)
                    .min(300_000)
            });
        binding.policies.authorize(
            EvaluationInput {
                principal: &self.principal,
                service: &self.plan.target.service.0,
                publication: self.plan.target.publication.as_str(),
                capability: &binding.provider.capability,
                operation,
                resource,
            },
            &CallRestrictions {
                imported_operations: &binding.operations,
                deployment: &binding.deployment,
                provider_configuration: &binding.provider.restriction,
                provider_profile: &binding.provider.profile,
                configuration_digest: &binding.provider.digest,
                configuration_epoch: binding.provider.epoch,
                remaining: CapabilityCeiling {
                    operations: 1,
                    input_bytes: self.owner.limits.maximum_input_bytes as u64
                        + if streaming {
                            self.owner.limits.maximum_stream_input_bytes
                        } else {
                            0
                        },
                    output_bytes: self.owner.limits.maximum_output_bytes as u64
                        + if streaming {
                            self.owner.limits.maximum_stream_output_bytes
                        } else {
                            0
                        },
                    wall_time_millis: remaining_time,
                },
                input_bytes,
                output_bytes,
            },
            &self.plan.publication,
        )
    }
}
impl CapabilitySession {
    #[must_use]
    pub fn matches_activation(&self, activation: &latent_core::ActivationId) -> bool {
        &self.core.activation_id == activation
    }

    /// Compare aliases of the original host session; this grants no authority.
    #[must_use]
    pub fn is_same_session(&self, other: &Self) -> bool {
        Shared::ptr_eq(&self.core, &other.core)
    }

    /// Describes the original plan target; this is not a currentness grant.
    #[must_use]
    pub fn uses_publication(&self, publication: &str) -> bool {
        self.core.plan.target.publication.as_str() == publication
    }

    /// Retain an original runtime operation's closed resource refusal in the
    /// existing activation journal before its frozen WIT error is returned.
    /// A caught refusal remains an observation, never a later terminal cause.
    pub fn observe_runtime_refusal(&self, error: &PlatformError) {
        if let Some(diagnostic) = latent_core::diagnostic::ActivationDiagnostic::from_error(error)
            .filter(latent_core::diagnostic::ActivationDiagnostic::is_runtime_resource_refusal)
        {
            self.core.observe_diagnostic(diagnostic);
        }
    }

    /// Verified web projections expose their own invocation context as core ABI.
    /// This does not authorize a provider or another activation's context.
    pub fn uses_core_web_context(&self, output_bytes: usize) -> Result<bool, PlatformError> {
        self.core.check()?;
        if self.core.web_context && output_bytes > self.core.owner.limits.maximum_output_bytes {
            return Err(capacity());
        }
        Ok(self.core.web_context)
    }

    pub fn reserve_resource_table(
        &self,
        bytes: usize,
    ) -> Result<SessionResourceTableReservation, PlatformError> {
        if bytes == 0 || bytes > 65536 {
            return Err(capacity());
        }
        let _state = self.core.state.try_lock().map_err(|_| busy())?;
        self.core.check()?;
        if self.core.stats.handles.load(Ordering::Acquire)
            >= self.core.owner.limits.maximum_handles_per_session
        {
            return Err(capacity());
        }
        let slot = self.core.owner.counters.acquire(Kind::Handle, 1)?;
        let metadata = self.core.owner.counters.acquire(Kind::Metadata, bytes)?;
        self.core.stats.handles.fetch_add(1, Ordering::AcqRel);
        Ok(SessionResourceTableReservation {
            core: self.core.clone(),
            _metadata: metadata,
            _slot: slot,
        })
    }

    pub(super) fn with_work_scope<T>(
        core: SessionCoreOwner,
        inspect: impl FnOnce(&Self) -> T,
    ) -> T {
        inspect(&Self {
            core,
            close_on_drop: false,
        })
    }
    /// Trusted adapter selection only; the later broker dispatch still checks
    /// every grant and currentness fence. No public descriptor grants authority.
    pub fn uses_provider(
        &self,
        provider: &super::ProviderReference,
    ) -> Result<bool, PlatformError> {
        self.core.check()?;
        Ok(self
            .core
            .plan
            .bindings
            .iter()
            .any(|binding| Arc::ptr_eq(&binding.provider, &provider.entry)))
    }
    pub fn deadline(&self) -> Result<std::time::Instant, PlatformError> {
        self.core.check()?;
        self.core.deadline.monotonic().ok_or_else(denied)
    }
    /// Check cancellation, closure and an optional deadline. This does not
    /// authorize a provider call or refresh its pinned grants.
    pub fn check_liveness(&self) -> Result<(), PlatformError> {
        self.core.check()
    }

    #[must_use]
    pub fn captures_audit(&self) -> bool {
        self.core.owner.audit.is_some()
    }
    #[must_use]
    pub fn observer(&self) -> CapabilitySessionObserver {
        CapabilitySessionObserver {
            stats: self.core.stats.clone(),
            owner: Arc::downgrade(&self.core.owner),
        }
    }
    pub fn bind(
        &self,
        capability: &str,
        operation: &str,
        resource: ResourceTarget<'_>,
    ) -> Result<GuestCapabilityHandle, PlatformError> {
        let result = self.bind_inner(capability, operation, resource);
        super::audit::observe_grant(
            &self.core,
            capability,
            operation,
            resource,
            result.as_ref().map(|_| ()),
        );
        result
    }
    fn bind_inner(
        &self,
        capability: &str,
        operation: &str,
        resource: ResourceTarget<'_>,
    ) -> Result<GuestCapabilityHandle, PlatformError> {
        let live = self.core.owner.live.try_read().map_err(|_| busy())?;
        if !*live {
            return Err(denied());
        }
        let index = self
            .core
            .plan
            .bindings
            .iter()
            .position(|b| b.provider.capability == capability)
            .ok_or_else(|| {
                use latent_core::diagnostic::{
                    ActivationDiagnostic as D, DiagnosticReason as R, DiagnosticStage as S,
                };
                D::new(S::Binding, R::BindingAbsent).attach(super::error(
                    latent_core::PlatformErrorCode::PermissionDenied,
                    "capability-binding-absent",
                ))
            })?;
        let binding = &self.core.plan.bindings[index];
        let installed = binding.provider.live.try_read().map_err(|_| busy())?;
        if !*installed {
            return Err(denied());
        }
        let mut state = self.core.state.try_lock().map_err(|_| busy())?;
        self.core.check()?;
        if self.core.stats.handles.load(Ordering::Acquire)
            >= self.core.owner.limits.maximum_handles_per_session
        {
            return Err(capacity());
        }
        let slot = state
            .slots
            .iter()
            .position(Option::is_none)
            .ok_or_else(capacity)?;
        let charge = self.core.owner.counters.acquire(Kind::Handle, 1)?;
        let metadata = self.core.owner.counters.acquire(Kind::Metadata, 8192)?;
        let decision = self.core.decision(index, operation, resource, 0, 0)?;
        let native = native_handle::Prepared::reserve(&self.core.budget, operation, resource)?;
        let id = GuestCapabilityHandle {
            slot: u16::try_from(slot).map_err(|_| capacity())?,
            incarnation: next_incarnation()?,
        };
        let row = native.allocate(HandleEntry {
            id,
            binding: index,
            operation: checked_text(operation)?,
            resource: own_resource(resource),
            _metadata: metadata,
            _slot: charge,
            lifetime: HandleLifetime {
                stats: self.core.stats.clone(),
                counted: AtomicBool::new(false),
            },
            _native_owned: None,
        });
        self.core.plan.with_routes(&mut || {
            self.core.owner.policies.with_current_dependencies(
                &decision,
                self.core.plan.dependencies_for(index),
                &mut |_, _| {
                    self.core.check()?;
                    row.lifetime.counted.store(true, Ordering::Release);
                    self.core.stats.handles.fetch_add(1, Ordering::AcqRel);
                    state.slots[slot] = Some(row.clone());
                    Ok(())
                },
            )
        })?;
        Ok(id)
    }
    /// Closing a handle never refunds work or responses which still retain it.
    pub fn close_handle(&self, handle: GuestCapabilityHandle) -> Result<(), PlatformError> {
        let mut state = self.core.state.try_lock().map_err(|_| busy())?;
        let slot = state
            .slots
            .get_mut(usize::from(handle.slot))
            .ok_or_else(denied)?;
        if slot.as_ref().is_none_or(|row| row.id != handle) {
            return Err(denied());
        }
        *slot = None;
        Ok(())
    }
    /// The state lock defines close versus new-call start. Actual provider work
    /// observes cancellation and retains its own resources after this returns.
    pub fn close(&self) {
        let _scope = self
            .core
            .active_call_scope
            .write()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let mut state = self
            .core
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        self.core.stats.closed.store(true, Ordering::Release);
        state.slots.clear();
    }

    /// The original execution owner consumes the guest session after it has
    /// severed guest access. A previously cancelled or explicitly closed
    /// session cannot produce completion custody.
    pub fn retire_for_completion(mut self) -> Result<RetiredCapabilitySession, PlatformError> {
        if !self.close_on_drop {
            return Err(denied());
        }
        {
            let _scope = self
                .core
                .active_call_scope
                .try_write()
                .map_err(|_| busy())?;
            let mut state = self.core.state.try_lock().map_err(|_| busy())?;
            self.core.check()?;
            self.core.stats.closed.store(true, Ordering::Release);
            state.slots.clear();
        }
        self.close_on_drop = false;
        Ok(RetiredCapabilitySession {
            core: self.core.clone(),
        })
    }
    pub(super) fn row(
        &self,
        handle: GuestCapabilityHandle,
    ) -> Result<HandleEntryOwner, PlatformError> {
        let state = self.core.state.try_lock().map_err(|_| busy())?;
        self.core.check()?;
        state
            .slots
            .get(usize::from(handle.slot))
            .and_then(Option::as_ref)
            .filter(|row| row.id == handle)
            .cloned()
            .ok_or_else(denied)
    }
}
impl Drop for CapabilitySession {
    fn drop(&mut self) {
        if self.close_on_drop {
            self.close();
        }
    }
}
pub(super) fn next_incarnation() -> Result<u64, PlatformError> {
    static NEXT: AtomicU64 = AtomicU64::new(1);
    issue_incarnation(&NEXT)
}
pub(super) fn issue_incarnation(counter: &AtomicU64) -> Result<u64, PlatformError> {
    let mut current = counter.load(Ordering::Acquire);
    for _ in 0..16 {
        let next = current.checked_add(1).ok_or_else(capacity)?;
        match counter.compare_exchange_weak(current, next, Ordering::AcqRel, Ordering::Acquire) {
            Ok(_) => return Ok(current),
            Err(actual) => current = actual,
        }
    }
    Err(busy())
}
// Called only after PolicySnapshot::authorize has validated every borrowed fact.
fn own_resource(resource: ResourceTarget<'_>) -> ResourceRequest {
    match resource {
        ResourceTarget::Context => ResourceRequest::Context,
        ResourceTarget::Clock => ResourceRequest::Clock,
        ResourceTarget::Random => ResourceRequest::Random,
        ResourceTarget::Log { level } => ResourceRequest::Log {
            level: level.to_owned(),
        },
        ResourceTarget::Http {
            origin,
            method,
            path,
        } => ResourceRequest::Http {
            origin: origin.clone(),
            method: method.to_owned(),
            path: path.to_owned(),
        },
        ResourceTarget::Stream { endpoint } => ResourceRequest::Stream {
            endpoint: endpoint.clone(),
        },
        ResourceTarget::Blob { namespace } => ResourceRequest::Blob {
            namespace: namespace.to_owned(),
        },
        ResourceTarget::Secrets { reference } => ResourceRequest::Secrets {
            reference: reference.to_owned(),
        },
        ResourceTarget::Events { subject } => ResourceRequest::Events {
            subject: subject.to_owned(),
        },
        ResourceTarget::Telemetry { name } => ResourceRequest::Telemetry {
            name: name.to_owned(),
        },
        ResourceTarget::Service {
            service,
            publication,
        } => ResourceRequest::Service {
            service: service.to_owned(),
            publication: publication.to_owned(),
        },
        ResourceTarget::State {
            namespace,
            incarnation,
            entity,
            recovery_kind,
            recovery_scope,
            result_policy,
        } => ResourceRequest::State {
            namespace: namespace.into(),
            incarnation,
            entity: entity.map(str::to_owned),
            recovery_kind,
            recovery_scope: recovery_scope.into(),
            result_policy: result_policy.into(),
        },
    }
}

impl CapabilitySession {
    /// Admit the exact future backing before its source-owned builder runs.
    pub fn prepare_io_future<Make, F>(
        &self,
        make: Make,
    ) -> Result<crate::broker::io::PreparedIoFuture<Make, F>, PlatformError>
    where
        Make: FnOnce() -> F,
    {
        crate::broker::io::PreparedIoFuture::new(&self.core.budget, make)
    }
    /// Admit F before creating/moving effectful Args; factory itself stays private.
    pub fn prepare_io_future_with<Make, F, Args>(
        &self,
        make: Make,
    ) -> Result<crate::broker::io::PreparedIoFutureWith<Make, F, Args>, PlatformError>
    where
        Make: FnOnce(Args) -> F,
    {
        crate::broker::io::PreparedIoFutureWith::new(&self.core.budget, make)
    }

    /// Admit the stream future and its same fixed-row owner before creation.
    pub fn prepare_stream_io_future_with<Make, F, Args>(
        &self,
        provider: &super::ProviderReference,
        make: Make,
    ) -> Result<crate::broker::io::PreparedStreamIoFutureWith<Make, F, Args>, PlatformError>
    where
        Make: FnOnce(Args) -> (F, crate::broker::io::StreamRetirementGuard),
    {
        if provider.capability() != super::network::STREAM_CAPABILITY
            || provider.profile() != super::network::STREAM_PROFILE
            || !self.uses_provider(provider)?
        {
            return Err(super::denied());
        }
        crate::broker::io::PreparedStreamIoFutureWith::new(&self.core.budget, make)
    }
}
