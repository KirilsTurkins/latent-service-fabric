//! Activation-local logical ownership shared by language schedulers. This
//! module creates no executor, worker, guest Store, timer or capability grant.
use crate::{
    ActivationBudget, ActivationClock, HostMemoryReservation, PlatformError, PlatformErrorCode,
};
use std::sync::{
    atomic::{AtomicU64, Ordering},
    Arc, Mutex,
};
use std::time::Instant;

mod owner_refusal;

pub(crate) enum RuntimeEvent {
    Draining = 0,
    Cancelling = 1,
    StaleWake = 2,
    RetirementBlocked = 3,
    Retired = 4,
}
mod shared;
use shared::{Shared, SharedWeak};
mod timer;
pub use timer::{RuntimeTimer, TimerWait};

pub const PROFILE: &str = "activation-owned-v1";
/// Frozen capability identity and operation names shared by optional node
/// installation and language qualification. These constants grant no authority.
pub const CAPABILITY: &str = "latent:runtime/activation@0.1.0";
pub const OPERATIONS: [&str; 11] = [
    "register",
    "park",
    "wake",
    "settle",
    "close",
    "observe",
    "wait-for",
    "wait-until",
    "timer-start",
    "timer-next",
    "timer-stop",
];
static GENERATION: AtomicU64 = AtomicU64::new(1);
pub(crate) const MAX_OWNER_SLOTS: u16 = 8192;
const _: () = assert!(MAX_OWNER_SLOTS < (1 << 15));

/// Finite operator-selected ceilings. There is deliberately no product default:
/// language qualification determines the selected limits and native costs.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RuntimeLimits {
    pub tasks: u32,
    pub executors: u32,
    pub queued_work: u32,
    pub waits: u32,
    pub timers: u32,
    pub results: u32,
    pub native_owners: u32,
}
impl RuntimeLimits {
    pub fn validate(self) -> Result<(), PlatformError> {
        let total: u64 = self.values().into_iter().map(u64::from).sum();
        if total == 0 || total > u64::from(MAX_OWNER_SLOTS) {
            return Err(error(PlatformErrorCode::InvalidArgument, "runtime-limits"));
        }
        Ok(())
    }
    pub(crate) const fn values(self) -> [u32; 7] {
        [
            self.tasks,
            self.executors,
            self.queued_work,
            self.waits,
            self.timers,
            self.results,
            self.native_owners,
        ]
    }
    #[must_use]
    pub fn total(self) -> usize {
        self.values().into_iter().map(|n| n as usize).sum()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OwnerKind {
    Task,
    ManagedIdleWorker,
    Executor,
    QueuedWork,
    Wait,
    Timer,
    Result,
    Native,
}
impl OwnerKind {
    const fn limit_reason(self) -> crate::diagnostic::DiagnosticReason {
        use crate::diagnostic::DiagnosticReason as R;
        match self {
            Self::Task | Self::ManagedIdleWorker => R::RuntimeTaskLimit,
            Self::Executor => R::RuntimeExecutorLimit,
            Self::QueuedWork => R::RuntimeQueueLimit,
            Self::Wait => R::RuntimeWaitLimit,
            Self::Timer => R::RuntimeTimerLimit,
            Self::Result => R::RuntimeResultLimit,
            Self::Native => R::RuntimeNativeOwnerLimit,
        }
    }
    const fn index(self) -> usize {
        match self {
            Self::Task | Self::ManagedIdleWorker => 0,
            Self::Executor => 1,
            Self::QueuedWork => 2,
            Self::Wait => 3,
            Self::Timer => 4,
            Self::Result => 5,
            Self::Native => 6,
        }
    }

    fn exhausted(self, bound: u32, occupied: u32) -> PlatformError {
        let mut observed = crate::diagnostic::ActivationDiagnostic::new(
            crate::diagnostic::DiagnosticStage::Execution,
            self.limit_reason(),
        );
        observed.configured_bound = Some(u64::from(bound));
        observed.calculated_requirement = Some(u64::from(occupied) + 1);
        observed.attach(error(
            PlatformErrorCode::ResourceExhausted,
            "runtime-owner-limit",
        ))
    }
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RuntimePhase {
    Running,
    Waiting,
    Closing,
    Draining,
    Cancelling,
    Retired,
}

/// Descriptive token only. A matching token cannot create an owner or resurrect
/// settled work; every fresh Store has an independently allocated generation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RuntimeToken {
    pub generation: u64,
    pub id: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RuntimeSlotUsage {
    pub local_limit: u32,
    pub local_owners: u32,
    pub tree_limit: u32,
    pub tree_reservations: u32,
    pub peak_tree_reservations: u32,
    pub available_for_new_work: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RuntimeSnapshot {
    pub phase: RuntimePhase,
    pub owners: [u32; 7],
    pub parked_tasks: u32,
    pub managed_idle_workers: u32,
    pub host_memory_bytes: u64,
    pub admission_failures: u64,
    pub stale_wakes: u64,
}

#[derive(Debug, Clone)]
pub struct ActivationRuntime {
    inner: Shared<Inner>,
}
struct Inner {
    budget: ActivationBudget,
    clock: Option<Arc<dyn ActivationClock>>,
    limits: RuntimeLimits,
    generation: u64,
    state: Mutex<State>,
}
impl std::fmt::Debug for Inner {
    fn fmt(&self, out: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        out.debug_struct("Inner")
            .field("budget", &self.budget)
            .field("limits", &self.limits)
            .field("generation", &self.generation)
            .field("state", &self.state)
            .finish_non_exhaustive()
    }
}

impl Inner {
    fn start_cancelling(&self, state: &mut State) {
        state.phase = RuntimePhase::Cancelling;
        self.budget.observe_runtime_event(RuntimeEvent::Cancelling);
    }

    fn monotonic_now(&self) -> Instant {
        self.clock
            .as_deref()
            .map_or_else(Instant::now, ActivationClock::monotonic_now)
    }
}

#[derive(Debug)]
struct State {
    phase: RuntimePhase,
    next_id: u64,
    // Every count is bounded by the validated total of MAX_OWNER_SLOTS.
    owners: [u16; 7],
    parked_tasks: u16,
    managed_idle_workers: u16,
    slab: Option<Slab>,
    admission_failures: u64,
    stale_wakes: u64,
}
#[derive(Debug)]
struct Slab {
    // Only IDs escape the state lock. Settling one owner can move another
    // live record without changing its token or readiness.
    records: Vec<Record>,
    // Drop the real records/allocation before releasing its native charge.
    _allocation: HostMemoryReservation,
}
// The repository's native allocation model reserves this much bookkeeping for
// each backing allocation. It is a finite allowance, not an RSS measurement.
const SLAB_ALLOCATION_BOOKKEEPING: usize = 64;
#[derive(Debug, Clone, Copy)]
struct Record {
    id: u64,
    wait_generation: u32,
    kind: OwnerKind,
    parked: bool,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum AdmissionStep {
    CheckedBeforeAccounting,
    ChargedFuel,
    PreparedSlot,
    CheckedBeforePublication,
    #[cfg(test)]
    HoldingPublicationGuard,
    #[cfg(test)]
    TentativePublication,
    #[cfg(test)]
    CommittedPublication,
}

#[cfg(test)]
#[derive(Clone, Copy, PartialEq, Eq)]
enum ReadinessStep {
    Checked,
    Guarded,
    Tentative,
    Committed,
}

/// This affine owner must remain with actual logical work/native ownership.
/// A detached provider keeps its own owner, independently of a dropped waiter.
#[derive(Debug)]
#[must_use = "retain with accepted work until actual settlement"]
pub struct RuntimeOwner {
    inner: Shared<Inner>,
    token: RuntimeToken,
}

/// Non-owning readiness delivery. The weak header retains its original memory
/// charge until actual destruction, without retaining the runtime payload.
#[derive(Debug, Clone)]
pub struct RuntimeWake {
    inner: SharedWeak<Inner>,
    token: RuntimeToken,
    wait_generation: Option<u32>,
}

impl ActivationRuntime {
    pub fn new(budget: ActivationBudget, limits: RuntimeLimits) -> Result<Self, PlatformError> {
        Self::with_clock(budget, limits, None)
    }

    /// Enforce ownership and readiness against the clock that admitted this
    /// budget. A standalone runtime uses the ordinary system monotonic clock.
    pub fn with_clock(
        budget: ActivationBudget,
        limits: RuntimeLimits,
        clock: Option<Arc<dyn ActivationClock>>,
    ) -> Result<Self, PlatformError> {
        limits.validate()?;
        if budget.profile() != crate::BudgetProfile::Phase3 {
            return Err(error(
                PlatformErrorCode::PermissionDenied,
                "runtime-budget-profile",
            ));
        }
        budget.descendant_snapshot()?;
        let allocation = Shared::<Inner>::reserve(&budget)?;
        let generation = GENERATION
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |n| n.checked_add(1))
            .map_err(|_| {
                error(
                    PlatformErrorCode::ResourceExhausted,
                    "runtime-generation-exhausted",
                )
            })?;
        let [tasks, executors, queued_work, waits, timers, results, native_owners] =
            budget.runtime_limits(limits.values());
        let inner = allocation.allocate(Inner {
            budget,
            clock,
            limits: RuntimeLimits {
                tasks,
                executors,
                queued_work,
                waits,
                timers,
                results,
                native_owners,
            },
            generation,
            state: Mutex::new(State {
                phase: RuntimePhase::Running,
                next_id: 1,
                owners: [0; 7],
                parked_tasks: 0,
                managed_idle_workers: 0,
                slab: None,
                admission_failures: 0,
                stale_wakes: 0,
            }),
        });
        Ok(Self { inner })
    }

    #[must_use]
    pub fn effective_limits(&self) -> RuntimeLimits {
        self.inner.limits
    }

    /// Reserve native records before allocation/admission. Closing accepts only
    /// continuations of still-owned work under the same finite ceilings. It
    /// creates no new authority, deadline, fuel counter or physical cell.
    pub fn register(
        &self,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
    ) -> Result<RuntimeOwner, PlatformError> {
        self.register_after_live_check(kind, continuation, || {})
    }

    /// Check whether a host may prepare storage for a possible admission.
    /// This consumes original-ledger fuel for the bounded scan but does not
    /// reserve an owner, make a task runnable or promise admission will succeed.
    /// A terminal ledger still changes the phase to Cancelling as usual.
    /// Another thread may change the runtime immediately afterwards: callers
    /// must still use `register` and retain any prepared physical storage.
    pub fn preflight_registration(
        &self,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
    ) -> Result<(), PlatformError> {
        self.check_live()?;
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let result = self
            .validate_registration_locked(&state, kind, continuation)
            .and_then(|_| self.check_commit_ledger_locked(&mut state))
            .and_then(|()| {
                let scan = if continuation.is_some() {
                    self.inner.limits.total() as u64
                } else {
                    0
                };
                self.charge_admission_fuel_locked(&mut state, 100 + scan)
            });
        if result.is_err() {
            state.admission_failures = state.admission_failures.saturating_add(1);
        }
        result
    }

    /// Finish a failed host storage preparation without admitting an owner.
    /// Recheck the ordinary registration errors and charge its bounded scan
    /// under the same lock before returning the physical storage failure.
    /// This also accounts for the failed attempt in the original observation.
    pub fn reject_storage_preparation(
        &self,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
        storage_failure: PlatformError,
    ) -> PlatformError {
        if let Err(failure) = self.check_live() {
            return failure;
        }
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let result = self
            .validate_registration_locked(&state, kind, continuation)
            .and_then(|_| self.check_commit_ledger_locked(&mut state))
            .and_then(|()| {
                self.charge_admission_fuel_locked(
                    &mut state,
                    100 + self.inner.limits.total() as u64,
                )
            });
        state.admission_failures = state.admission_failures.saturating_add(1);
        result.err().unwrap_or(storage_failure)
    }

    fn register_after_live_check(
        &self,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
        after_check: impl FnOnce(),
    ) -> Result<RuntimeOwner, PlatformError> {
        self.check_live()?;
        after_check();
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let result = self.register_locked(&mut state, kind, continuation);
        if result.is_err() {
            state.admission_failures = state.admission_failures.saturating_add(1);
        }
        result
    }

    /// Admit support owned by a still-live original Task. Checking its kind
    /// and reserving the new record share the existing registration lock, so
    /// a wrong-kind, stale or settled token cannot start native child work.
    /// This grants no external authority and preserves normal phase/limits.
    pub fn register_from_task(
        &self,
        kind: OwnerKind,
        continuation: RuntimeToken,
    ) -> Result<RuntimeOwner, PlatformError> {
        self.register_from_task_after_live_check(kind, continuation, || {})
    }

    fn register_from_task_after_live_check(
        &self,
        kind: OwnerKind,
        continuation: RuntimeToken,
        after_check: impl FnOnce(),
    ) -> Result<RuntimeOwner, PlatformError> {
        self.check_live()?;
        after_check();
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let result = if self
            .record(&state, continuation)
            .is_some_and(|record| record.kind == OwnerKind::Task)
        {
            self.register_locked(&mut state, kind, Some(continuation))
        } else {
            Err(error(
                PlatformErrorCode::InvalidArgument,
                "runtime-task-continuation",
            ))
        };
        if result.is_err() {
            state.admission_failures = state.admission_failures.saturating_add(1);
        }
        result
    }

    fn register_locked(
        &self,
        state: &mut State,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
    ) -> Result<RuntimeOwner, PlatformError> {
        self.register_locked_with_hook(state, kind, continuation, |_| {})
    }

    fn validate_registration_locked(
        &self,
        state: &State,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
    ) -> Result<u64, PlatformError> {
        let inherited = match continuation {
            Some(token) if self.record(state, token).is_some() => true,
            Some(_) => return Err(error(PlatformErrorCode::InvalidArgument, "runtime-token")),
            None => false,
        };
        match state.phase {
            RuntimePhase::Running | RuntimePhase::Waiting => {}
            RuntimePhase::Closing | RuntimePhase::Draining if inherited => {}
            _ => {
                return Err(error(
                    PlatformErrorCode::Cancelled,
                    "runtime-admission-closed",
                ))
            }
        }
        let index = kind.index();
        let local = self.inner.limits.values()[index];
        if u32::from(state.owners[index]) >= local {
            self.inner.budget.record_runtime_refusal(index);
            return Err(kind.exhausted(local, u32::from(state.owners[index])));
        }
        let (bound, occupied) = self.inner.budget.runtime_occupancy(index);
        if occupied >= bound {
            self.inner.budget.record_runtime_refusal(index);
            return Err(kind.exhausted(bound, occupied));
        }
        state.next_id.checked_add(1).ok_or_else(|| {
            error(
                PlatformErrorCode::ResourceExhausted,
                "runtime-token-exhausted",
            )
        })
    }

    fn charge_admission_fuel_locked(
        &self,
        state: &mut State,
        amount: u64,
    ) -> Result<(), PlatformError> {
        // Scanning is bounded and charged on the original fuel ledger.
        self.inner
            .budget
            .consume_cpu_fuel(amount)
            .map_err(|failure| match failure {
                crate::BudgetError::AccountingFinalized => {
                    self.inner.start_cancelling(state);
                    error(PlatformErrorCode::Cancelled, "runtime-cancelled")
                }
                other => other.to_platform_error(),
            })
    }

    fn prepare_record_storage(&self, state: &mut State) -> Result<(), PlatformError> {
        if state.slab.is_none() {
            let count = self.inner.limits.total();
            let bytes = std::alloc::Layout::array::<Record>(count)
                .ok()
                .and_then(|layout| layout.size().checked_add(SLAB_ALLOCATION_BOOKKEEPING))
                .and_then(|bytes| u64::try_from(bytes).ok())
                .ok_or_else(|| {
                    error(
                        PlatformErrorCode::ResourceExhausted,
                        "runtime-record-allocation",
                    )
                })?;
            let mut allocation =
                self.inner
                    .budget
                    .reserve_host_memory(bytes)
                    .map_err(|failure| match failure {
                        crate::BudgetError::AccountingFinalized => {
                            self.inner.start_cancelling(state);
                            error(PlatformErrorCode::Cancelled, "runtime-cancelled")
                        }
                        other => other.to_host_memory_error(),
                    })?;
            let mut records = Vec::new();
            records.try_reserve_exact(count).map_err(|_| {
                error(
                    PlatformErrorCode::ResourceExhausted,
                    "runtime-record-allocation",
                )
            })?;
            allocation.confirm();
            // The pinned Global RawVec requests and records exactly `count`.
            // Refuse a changed allocator contract before publishing owners.
            if records.capacity() != count {
                return Err(error(
                    PlatformErrorCode::ResourceExhausted,
                    "runtime-record-capacity",
                ));
            }
            state.slab = Some(Slab {
                records,
                _allocation: allocation,
            });
        }
        Ok(())
    }

    fn register_locked_with_hook(
        &self,
        state: &mut State,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
        mut hook: impl FnMut(AdmissionStep),
    ) -> Result<RuntimeOwner, PlatformError> {
        let next_id = self.validate_registration_locked(state, kind, continuation)?;
        let index = kind.index();
        // Preserve the existing token, phase and capacity error precedence.
        // Then recheck before doing any new accounting/allocation: the first
        // liveness check preceded this lock and the original ledger may have
        // closed or reached its deadline while this operation waited.
        self.check_commit_ledger_locked(state)?;
        hook(AdmissionStep::CheckedBeforeAccounting);
        self.charge_admission_fuel_locked(state, 100 + self.inner.limits.total() as u64)?;
        hook(AdmissionStep::ChargedFuel);
        let slot = self
            .inner
            .budget
            .reserve_runtime_slot(index)
            .map_err(|(bound, occupied)| kind.exhausted(bound, occupied))?;
        self.prepare_record_storage(state)?;
        let token = RuntimeToken {
            generation: self.inner.generation,
            id: state.next_id,
        };
        let records = &state.slab.as_ref().expect("reserved slab").records;
        if records.len() == records.capacity() {
            return Err(error(
                PlatformErrorCode::ResourceExhausted,
                "runtime-record-limit",
            ));
        }
        hook(AdmissionStep::PreparedSlot);
        // A first admission can also have spent time allocating the bounded
        // slab. Recheck ledger closure and deadline;
        // the physical allocation remains prepaid until retirement.
        self.check_commit_ledger_locked(state)?;
        hook(AdmissionStep::CheckedBeforePublication);
        // Same-ledger finalization takes this accounting lock before closing.
        // Hold it through the owner write, with no production callback or
        // budget-locking operation here. External probes and clock passage
        // remain independent.
        let publication = self.inner.budget.runtime_publication_guard();
        self.check_commit_ledger_locked(state)?;
        #[cfg(test)]
        hook(AdmissionStep::HoldingPublicationGuard);
        state
            .slab
            .as_mut()
            .expect("reserved slab")
            .records
            .push(Record {
                id: token.id,
                wait_generation: 0,
                kind,
                parked: false,
            });
        state.next_id = next_id;
        state.owners[index] += 1;
        if matches!(state.phase, RuntimePhase::Waiting) {
            state.phase = RuntimePhase::Running;
        }
        #[cfg(test)]
        hook(AdmissionStep::TentativePublication);
        // The state lock keeps these tentative writes hidden. If the original
        // ledger or ancestor closed first, restore the identifier and count
        // without releasing the prepaid slab; no RuntimeOwner exists yet.
        if !publication.commit_while_open() {
            state.slab.as_mut().expect("reserved slab").records.pop();
            state.next_id = token.id;
            state.owners[index] -= 1;
            self.inner.start_cancelling(state);
            return Err(error(PlatformErrorCode::Cancelled, "runtime-cancelled"));
        }
        if kind == OwnerKind::ManagedIdleWorker {
            state.managed_idle_workers += 1;
        }
        slot.commit();
        #[cfg(test)]
        hook(AdmissionStep::CommittedPublication);
        Ok(RuntimeOwner {
            inner: self.inner.clone(),
            token,
        })
    }

    fn record<'a>(&self, state: &'a State, token: RuntimeToken) -> Option<&'a Record> {
        if token.generation != self.inner.generation {
            return None;
        }
        state
            .slab
            .as_ref()?
            .records
            .iter()
            .find(|r| r.id == token.id)
    }

    pub fn park(&self, token: RuntimeToken) -> Result<RuntimeWake, PlatformError> {
        self.park_with_after_live_check(token, || {})
    }

    fn park_with_after_live_check(
        &self,
        token: RuntimeToken,
        after_check: impl FnOnce(),
    ) -> Result<RuntimeWake, PlatformError> {
        self.park_with_hooks(
            token,
            after_check,
            #[cfg(test)]
            |_| {},
        )
    }

    fn park_with_hooks(
        &self,
        token: RuntimeToken,
        after_check: impl FnOnce(),
        #[cfg(test)] mut hook: impl FnMut(ReadinessStep),
    ) -> Result<RuntimeWake, PlatformError> {
        self.check_live()?;
        after_check();
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let phase = state.phase;
        if token.generation != self.inner.generation {
            return Err(error(PlatformErrorCode::InvalidArgument, "runtime-token"));
        }
        let slot = state
            .slab
            .as_ref()
            .and_then(|slab| slab.records.iter().position(|r| r.id == token.id))
            .ok_or_else(|| error(PlatformErrorCode::InvalidArgument, "runtime-token"))?;
        // Cancellation can win the state lock after check_live returns. Do not
        // publish a parked owner after that transition; already accepted work
        // may still park in Closing/Draining until cancellation actually wins.
        if matches!(phase, RuntimePhase::Cancelling | RuntimePhase::Retired) {
            return Err(error(PlatformErrorCode::Cancelled, "runtime-retired"));
        }
        self.check_commit_ledger_locked(&mut state)?;
        #[cfg(test)]
        hook(ReadinessStep::Checked);
        let record = state.slab.as_ref().expect("checked slab").records[slot];
        let newly_parked_task = record.kind.index() == 0 && !record.parked;
        let wait_generation = record
            .wait_generation
            .checked_add(u32::from(!record.parked))
            .ok_or_else(|| {
                error(
                    PlatformErrorCode::ResourceExhausted,
                    "runtime-wait-generation-exhausted",
                )
            })?;
        let should_wait = state.phase == RuntimePhase::Running
            && state.owners[0] == state.parked_tasks + u16::from(newly_parked_task);
        let publication = self.inner.budget.runtime_publication_guard();
        self.check_commit_ledger_locked(&mut state)?;
        #[cfg(test)]
        hook(ReadinessStep::Guarded);
        state.slab.as_mut().expect("checked slab").records[slot] = Record {
            parked: true,
            wait_generation,
            ..record
        };
        if should_wait {
            state.phase = RuntimePhase::Waiting;
        }
        #[cfg(test)]
        hook(ReadinessStep::Tentative);
        // The state mutex hides the provisional park. The ancestry RMWs order
        // it with closure; on failure retain the existing owner.
        if !publication.commit_while_open() {
            state.slab.as_mut().expect("checked slab").records[slot] = record;
            self.inner.start_cancelling(&mut state);
            drop(publication);
            return Err(error(PlatformErrorCode::Cancelled, "runtime-cancelled"));
        }
        state.parked_tasks += u16::from(newly_parked_task);
        #[cfg(test)]
        hook(ReadinessStep::Committed);
        drop(publication);
        Ok(RuntimeWake {
            inner: self.inner.downgrade(),
            token,
            wait_generation: Some(wait_generation),
        })
    }

    /// Deliver readiness without creating or changing logical ownership.
    #[must_use]
    pub fn wake(&self, token: RuntimeToken) -> bool {
        RuntimeWake {
            inner: self.inner.downgrade(),
            token,
            wait_generation: None,
        }
        .wake()
    }

    pub fn close(&self) {
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if matches!(state.phase, RuntimePhase::Running | RuntimePhase::Waiting) {
            state.phase = RuntimePhase::Closing;
        }
    }
    pub fn begin_drain(&self) {
        self.close();
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if state.phase == RuntimePhase::Closing {
            state.phase = RuntimePhase::Draining;
            self.inner
                .budget
                .observe_runtime_event(RuntimeEvent::Draining);
        }
    }
    pub fn cancel(&self) {
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if state.phase != RuntimePhase::Retired {
            self.inner.start_cancelling(&mut state);
            drop(state);
            // The original tree signals accepted child/provider work without
            // finalizing or releasing its actual reservations.
            let _ = self.inner.budget.cancel_descendants();
        }
    }

    /// Quiescence is based on actual settlement, never daemon/parked status or
    /// an empty logical executor queue. All native allocations remain owned
    /// through failure and are freed only with their actual Store/owners.
    pub fn retire(&self) -> Result<(), PlatformError> {
        self.close();
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if state.owners.iter().any(|n| *n != 0) {
            let owners = state.owners.map(u32::from);
            self.inner
                .budget
                .observe_runtime_event(RuntimeEvent::RetirementBlocked);
            drop(state);
            owner_refusal::record(owners);
            let failure = error(PlatformErrorCode::Internal, "runtime-lifecycle-unproven");
            return Err(
                crate::diagnostic::ActivationDiagnostic::runtime_owners_at_refusal(owners)
                    .attach(failure),
            );
        }
        state.phase = RuntimePhase::Retired;
        self.inner
            .budget
            .observe_runtime_event(RuntimeEvent::Retired);
        drop(state.slab.take());
        Ok(())
    }

    /// Commit elapsed readiness for an already-admitted plain wait. This does
    /// not dispatch guest work or settle its retained timer owner.
    pub fn commit_elapsed_timer_readiness(&self, token: RuntimeToken) -> Result<(), PlatformError> {
        self.commit_elapsed_timer_readiness_with_hooks(
            token,
            #[cfg(test)]
            |_| {},
        )
    }

    fn commit_elapsed_timer_readiness_with_hooks(
        &self,
        token: RuntimeToken,
        #[cfg(test)] mut hook: impl FnMut(ReadinessStep),
    ) -> Result<(), PlatformError> {
        // External cancellation probes run only before taking these locks.
        self.check_live()?;
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if matches!(
            state.phase,
            RuntimePhase::Cancelling | RuntimePhase::Retired
        ) {
            return Err(error(PlatformErrorCode::Cancelled, "runtime-retired"));
        }
        if !self
            .record(&state, token)
            .is_some_and(|record| record.kind == OwnerKind::Timer)
        {
            return Err(error(PlatformErrorCode::InvalidArgument, "runtime-token"));
        }
        self.check_commit_ledger_locked(&mut state)?;
        #[cfg(test)]
        hook(ReadinessStep::Checked);
        // Order this owner-bound readiness with same-ledger finalization and
        // the atomic closure flags of the bounded original ancestry. Neither
        // independent external probes nor later wall-clock passage is fenced.
        let publication = self.inner.budget.runtime_publication_guard();
        if let Err(failure) = self.check_commit_ledger_locked(&mut state) {
            drop(publication);
            drop(state);
            return Err(failure);
        }
        #[cfg(test)]
        hook(ReadinessStep::Guarded);
        if !publication.commit_while_open() {
            self.inner.start_cancelling(&mut state);
            drop(publication);
            drop(state);
            return Err(error(PlatformErrorCode::Cancelled, "runtime-cancelled"));
        }
        #[cfg(test)]
        hook(ReadinessStep::Committed);
        drop(publication);
        drop(state);
        Ok(())
    }

    pub fn check_live(&self) -> Result<(), PlatformError> {
        if self.inner.budget.finalized().is_some() || self.inner.budget.descendant_is_cancelled() {
            self.cancel();
            return Err(error(PlatformErrorCode::Cancelled, "runtime-cancelled"));
        }
        self.inner
            .budget
            .check_deadline_at(self.inner.monotonic_now())
            .map_err(|failure| failure.to_platform_error())?;
        let phase = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .phase;
        if matches!(phase, RuntimePhase::Cancelling | RuntimePhase::Retired) {
            return Err(error(PlatformErrorCode::Cancelled, "runtime-retired"));
        }
        Ok(())
    }

    // Called while the mutation lock is held, immediately before publication.
    // The immutable deadline and original/ancestor ledger atomic flags take no
    // locks. Do not call an external cancellation probe here: even the shipped
    // node probe takes a lifecycle mutex whose ordering is not guaranteed here.
    // This is an observation, not a handshake with a concurrent terminal event.
    fn check_commit_ledger(&self) -> Result<(), PlatformError> {
        if self.inner.budget.descendant_ledger_is_closed() {
            return Err(error(PlatformErrorCode::Cancelled, "runtime-cancelled"));
        }
        self.inner
            .budget
            .check_deadline_at(self.inner.monotonic_now())
            .map_err(|failure| failure.to_platform_error())
    }

    fn check_commit_ledger_locked(&self, state: &mut State) -> Result<(), PlatformError> {
        let result = self.check_commit_ledger();
        if result
            .as_ref()
            .is_err_and(|failure| failure.code == PlatformErrorCode::Cancelled)
            && state.phase != RuntimePhase::Retired
        {
            // The original/ancestor ledger owns terminal signalling. Do not
            // invoke that callback here: callers may hold other native locks.
            self.inner.start_cancelling(state);
        }
        result
    }

    #[must_use]
    pub fn slot_usage(&self, kind: OwnerKind) -> RuntimeSlotUsage {
        let index = kind.index();
        let budget = &self.inner.budget;
        let cancelled = budget.descendant_is_cancelled();
        let state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let (tree_limit, tree_reservations, peak_tree_reservations) =
            budget.runtime_slot_counts(index);
        let local_limit = self.inner.limits.values()[index];
        let local_owners = u32::from(state.owners[index]);
        let available_for_new_work = if !cancelled
            && matches!(state.phase, RuntimePhase::Running | RuntimePhase::Waiting)
            && self.check_commit_ledger().is_ok()
        {
            (local_limit - local_owners).min(tree_limit - tree_reservations)
        } else {
            0
        };
        RuntimeSlotUsage {
            local_limit,
            local_owners,
            tree_limit,
            tree_reservations,
            peak_tree_reservations,
            available_for_new_work,
        }
    }

    #[must_use]
    pub fn snapshot(&self) -> RuntimeSnapshot {
        let state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        RuntimeSnapshot {
            phase: state.phase,
            owners: state.owners.map(u32::from),
            parked_tasks: u32::from(state.parked_tasks),
            managed_idle_workers: u32::from(state.managed_idle_workers),
            host_memory_bytes: self.inner.budget.host_memory_bytes(),
            admission_failures: state.admission_failures,
            stale_wakes: state.stale_wakes,
        }
    }
}

impl RuntimeOwner {
    #[must_use]
    pub const fn token(&self) -> RuntimeToken {
        self.token
    }
    /// Explicit settlement has the same affine behavior as dropping the actual
    /// owner; a token, cancellation acknowledgement or root result cannot do it.
    pub fn settle(self) {
        drop(self);
    }
}
impl Drop for RuntimeOwner {
    fn drop(&mut self) {
        let mut state = self
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if let Some(record) = state.slab.as_mut().and_then(|slab| {
            let slot = slab.records.iter().position(|r| r.id == self.token.id)?;
            Some(slab.records.swap_remove(slot))
        }) {
            state.owners[record.kind.index()] -= 1;
            self.inner.budget.release_runtime_slot(record.kind.index());
            if record.kind == OwnerKind::ManagedIdleWorker {
                state.managed_idle_workers -= 1;
            }
            if record.kind.index() == 0 {
                if record.parked {
                    state.parked_tasks -= 1;
                } else if state.phase == RuntimePhase::Running
                    && state.parked_tasks != 0
                    && state.parked_tasks == state.owners[0]
                {
                    state.phase = RuntimePhase::Waiting;
                }
            }
        }
    }
}
impl RuntimeWake {
    /// Stale/foreign/retired completion cannot re-enter any activation. A wake
    /// reports readiness only; the language scheduler owns execution ordering.
    #[must_use]
    pub fn wake(&self) -> bool {
        self.wake_with_after_live_check(|| {})
    }

    fn wake_with_after_live_check(&self, after_check: impl FnOnce()) -> bool {
        self.wake_with_hooks(
            after_check,
            #[cfg(test)]
            |_| {},
        )
    }

    fn wake_with_hooks(
        &self,
        after_check: impl FnOnce(),
        #[cfg(test)] mut hook: impl FnMut(ReadinessStep),
    ) -> bool {
        let Some(inner) = self.inner.upgrade() else {
            return false;
        };
        let runtime = ActivationRuntime { inner };
        if runtime.check_live().is_err() {
            return false;
        }
        after_check();
        let mut state = runtime
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let phase = state.phase;
        let slot = state.slab.as_ref().and_then(|slab| {
            slab.records.iter().position(|r| {
                r.id == self.token.id
                    && self
                        .wait_generation
                        .is_none_or(|generation| generation == r.wait_generation)
            })
        });
        if self.token.generation != runtime.inner.generation || slot.is_none() {
            state.stale_wakes = state.stale_wakes.saturating_add(1);
            runtime
                .inner
                .budget
                .observe_runtime_event(RuntimeEvent::StaleWake);
            return false;
        }
        // Keep stale-token accounting above, then fence cancellation that won
        // the lock after the earlier liveness check. Closing/Draining still
        // allow already-owned work to receive readiness.
        if matches!(phase, RuntimePhase::Cancelling | RuntimePhase::Retired) {
            return false;
        }
        if runtime.check_commit_ledger_locked(&mut state).is_err() {
            return false;
        }
        #[cfg(test)]
        hook(ReadinessStep::Checked);
        let slot = slot.expect("checked slot");
        let publication = runtime.inner.budget.runtime_publication_guard();
        if let Err(failure) = runtime.check_commit_ledger_locked(&mut state) {
            drop(publication);
            drop(state);
            drop(failure);
            return false;
        }
        #[cfg(test)]
        hook(ReadinessStep::Guarded);
        let record = state.slab.as_ref().expect("checked slab").records[slot];
        state.slab.as_mut().expect("checked slab").records[slot].parked = false;
        if state.phase == RuntimePhase::Waiting {
            state.phase = RuntimePhase::Running;
        }
        #[cfg(test)]
        hook(ReadinessStep::Tentative);
        if !publication.commit_while_open() {
            state.slab.as_mut().expect("checked slab").records[slot].parked = record.parked;
            runtime.inner.start_cancelling(&mut state);
            return false;
        }
        if record.kind.index() == 0 && record.parked {
            state.parked_tasks -= 1;
        }
        #[cfg(test)]
        hook(ReadinessStep::Committed);
        drop(publication);
        true
    }
}

fn error(code: PlatformErrorCode, reason: &str) -> PlatformError {
    PlatformError {
        code,
        message: reason.into(),
        details: Vec::new(),
        retryable: false,
    }
}

#[cfg(test)]
mod tests;
