//! Conserved child reservations on the original activation ledgers. Retained
//! ancestry consists only of bounded accounting and cancellation metadata.
mod admission;
mod memory;
#[cfg(test)]
mod native_retirement_tests;
#[cfg(test)]
mod publication_tests;
mod retirement;
mod runtime_capacity;
#[cfg(test)]
mod tests;
mod watcher;

use super::{
    AccountingState, ActivationBudget, ActivationBudgetInner, BudgetConsumption, BudgetDimension,
    BudgetFinalization, BudgetProfile, BudgetReservationGroup, ClockSample,
    EffectiveActivationBudget, HostMemoryAccounting, ResourceBudget,
};
use crate::{PlatformError, PlatformErrorCode};
use std::{
    fmt,
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc, Mutex,
    },
    time::Instant,
};
pub use watcher::{DescendantCancellation, OwnedCancellationFuture};

/// A bounded nonblocking probe of the actual execution cancellation owner.
/// It must not retain this budget or its descendants (which would form a cycle).
/// Each accepted ledger needs its own terminal signal, even when cancellation
/// originates from a shared source. Waiters must wake on cancellation or terminal
/// publication; neither operation may acquire an accounting lock or run work.
pub trait BudgetCancellationProbe: Send + Sync {
    fn is_cancelled(&self) -> bool;
    fn cancelled(&self) -> crate::BoxFuture<'_, ()>;

    /// Construct an owned, original-ledger-charged cancellation future.
    ///
    /// Existing implementations retain their borrowed API. An implementation
    /// without an owned factory fails closed before child admission. A trusted
    /// implementation must reserve with `OwnedCancellationFuture::new` before
    /// constructing its future or doing any allocation or work.
    fn cancelled_owned(
        self: Arc<Self>,
        _budget: &ActivationBudget,
    ) -> Result<OwnedCancellationFuture, PlatformError> {
        Err(failure(
            PlatformErrorCode::Unavailable,
            "descendant-owned-cancellation-unavailable",
        ))
    }
    fn mark_terminal(&self);
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DelegationLimits {
    pub maximum_depth: u8,
    pub maximum_live_descendants: u16,
    pub maximum_live_children: u16,
}
impl Default for DelegationLimits {
    fn default() -> Self {
        Self {
            maximum_depth: 8,
            maximum_live_descendants: 64,
            maximum_live_children: 8,
        }
    }
}
impl DelegationLimits {
    pub fn validate(self) -> Result<(), PlatformError> {
        if self.maximum_depth == 0
            || self.maximum_depth > 16
            || self.maximum_live_descendants == 0
            || self.maximum_live_descendants > 256
            || self.maximum_live_children == 0
            || self.maximum_live_children > 32
            || self.maximum_live_children > self.maximum_live_descendants
        {
            return Err(failure(
                PlatformErrorCode::InvalidArgument,
                "descendant-limits",
            ));
        }
        Ok(())
    }
}
#[derive(Debug)]
struct Tree {
    limits: DelegationLimits,
    live: AtomicUsize,
    runtime: runtime_capacity::Capacity,
}
pub(super) struct Lineage {
    tree: Arc<Tree>,
    depth: u8,
    live_children: AtomicUsize,
    cancellation: Arc<dyn BudgetCancellationProbe>,
    parent: Option<ParentReservation>,
}
impl fmt::Debug for Lineage {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Lineage")
            .field("depth", &self.depth)
            .field("live_children", &self.live_children)
            .finish_non_exhaustive()
    }
}
impl Lineage {
    pub(super) fn mark_terminal(&self) {
        self.cancellation.mark_terminal();
    }
}
struct CapacityClaim {
    parent: HostMemoryAccounting,
    tree: Arc<Tree>,
}
struct ParentReservation {
    capacity: CapacityClaim,
    cumulative: Mutex<Option<BudgetReservationGroup>>,
    memory: u64,
    accepted: bool,
}
impl ParentReservation {
    fn parent(&self) -> &ActivationBudgetInner {
        &self.capacity.parent.inner
    }
}

impl ActivationBudgetInner {
    // Runtime publication has already made its tentative write under the
    // original state/accounting locks. Visit only immutable, retained lineage
    // links: no ancestor accounting lock, callback, allocation or destructor.
    // Since closed flags never reopen, successful child-to-root RMWs establish
    // that all were open at the first RMW. Missing/excess lineage fails closed.
    pub(super) fn commit_ancestry_while_open(
        &self,
        #[cfg(test)] mut after_flag: impl FnMut(u8),
    ) -> bool {
        let mut cursor = self;
        let Some(mut expected_depth) = cursor.lineage.get().map(|lineage| lineage.depth) else {
            return false;
        };
        if expected_depth > 16 {
            return false;
        }
        for _ in 0..=16 {
            let Some(lineage) = cursor.lineage.get() else {
                return false;
            };
            if lineage.depth != expected_depth {
                return false;
            }
            if cursor
                .closed
                .compare_exchange(false, false, Ordering::AcqRel, Ordering::Acquire)
                .is_err()
            {
                return false;
            }
            #[cfg(test)]
            after_flag(lineage.depth);
            let Some(parent) = &lineage.parent else {
                return expected_depth == 0;
            };
            if expected_depth == 0 {
                return false;
            }
            expected_depth -= 1;
            cursor = parent.parent();
        }
        false
    }
}

/// Affine pre-admission reservation. Its public grant is only descriptive;
/// copying that grant cannot manufacture another accepted child owner.
#[derive(Debug)]
pub struct ChildBudgetDelegation {
    budget: Option<ActivationBudget>,
}
/// Actual child execution retains this owner or its original ledger until all
/// child/provider/result ownership ends. Dropping an awaiter cannot refund it.
#[derive(Debug)]
pub struct ChildBudgetOwner {
    budget: ActivationBudget,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DescendantBudgetSnapshot {
    pub depth: u8,
    pub live_descendants: usize,
    pub live_children: usize,
    pub reserved_memory_bytes: u64,
    pub live_observed_child_memory_bytes: u64,
    pub closed: bool,
}
impl ActivationBudget {
    pub(in crate::budget) fn has_budget_parent(&self) -> bool {
        self.inner
            .lineage
            .get()
            .is_some_and(|lineage| lineage.parent.is_some())
    }
    /// Cancel delegation and accepted descendant work under this original
    /// ledger. This only closes authority and wakes its bounded owner signals;
    /// it does not finalize consumption, refund capacity or retire any owner.
    pub fn cancel_descendants(&self) -> Result<(), PlatformError> {
        let lineage = self.inner.lineage.get().ok_or_else(denied)?;
        self.inner.closed.store(true, Ordering::Release);
        lineage.mark_terminal();
        Ok(())
    }

    /// Wait on at most seventeen original owner signals (root plus depth limit).
    /// The caller owns this future; no task or waiter is retained by the tree.
    pub async fn descendant_cancelled(&self) {
        let mut signals = Vec::new();
        let mut cursor = self.inner.as_ref();
        for _ in 0..=16 {
            let Some(lineage) = cursor.lineage.get() else {
                return;
            };
            signals.push(lineage.cancellation.cancelled());
            let Some(parent) = &lineage.parent else {
                break;
            };
            cursor = parent.parent();
        }
        std::future::poll_fn(|context| {
            if self.descendant_is_cancelled() {
                return std::task::Poll::Ready(());
            }
            for signal in &mut signals {
                if signal.as_mut().poll(context).is_ready() {
                    return std::task::Poll::Ready(());
                }
            }
            std::task::Poll::Pending
        })
        .await;
    }

    /// Bind the trusted cancellation owner and immutable finite tree limits to
    /// this original Phase 3 root ledger exactly once. No background task.
    pub fn enable_descendants(
        &self,
        limits: DelegationLimits,
        cancellation: Arc<dyn BudgetCancellationProbe>,
    ) -> Result<(), PlatformError> {
        limits.validate()?;
        if !self.profile().supports_descendants()
            || self.inner.closed.load(Ordering::Acquire)
            || self.deadline().monotonic().is_none()
        {
            return Err(denied());
        }
        self.inner
            .lineage
            .set(Lineage {
                tree: Arc::new(Tree {
                    limits,
                    live: AtomicUsize::new(0),
                    runtime: runtime_capacity::Capacity::default(),
                }),
                depth: 0,
                live_children: AtomicUsize::new(0),
                cancellation,
                parent: None,
            })
            .map_err(|_| denied())
    }
    /// Bounded ancestry observation for a linked execution probe. Terminal or
    /// cancelled ancestors close new delegation and cancel accepted descendants.
    #[must_use]
    pub fn descendant_is_cancelled(&self) -> bool {
        let mut cursor = self.inner.as_ref();
        for _ in 0..=16 {
            let Some(lineage) = cursor.lineage.get() else {
                return true;
            };
            if cursor.closed.load(Ordering::Acquire) || lineage.cancellation.is_cancelled() {
                return true;
            }
            let Some(parent) = &lineage.parent else {
                return false;
            };
            cursor = parent.parent();
        }
        true
    }

    /// Observe only this original ledger's and its ancestors' terminal flags.
    /// Unlike `descendant_is_cancelled`, this never calls a cancellation probe
    /// and is safe while a runtime mutation lock is held. An external probe may
    /// change independently; this observation does not serialize with it.
    pub(crate) fn descendant_ledger_is_closed(&self) -> bool {
        let mut cursor = self.inner.as_ref();
        for _ in 0..=16 {
            let Some(lineage) = cursor.lineage.get() else {
                return true;
            };
            if cursor.closed.load(Ordering::Acquire) {
                return true;
            }
            let Some(parent) = &lineage.parent else {
                return false;
            };
            cursor = parent.parent();
        }
        true
    }

    /// Observe original cancellation for already-owned completion/response data.
    /// Only this ledger's terminal accounting flag is ignored: the original
    /// deadline, real cancellation probe and every terminal/cancelled ancestor
    /// still deny use. This grants no spending, allocation or delegation.
    #[must_use]
    pub fn retained_authority_is_cancelled_at(&self, now: Instant) -> bool {
        if self.deadline().is_expired_at(now) {
            return true;
        }
        let mut cursor = self.inner.as_ref();
        for depth in 0..=16 {
            let Some(lineage) = cursor.lineage.get() else {
                return true;
            };
            if (depth != 0 && cursor.closed.load(Ordering::Acquire))
                || lineage.cancellation.is_cancelled()
            {
                return true;
            }
            let Some(parent) = &lineage.parent else {
                return false;
            };
            cursor = parent.parent();
        }
        true
    }
    pub fn descendant_snapshot(&self) -> Result<DescendantBudgetSnapshot, PlatformError> {
        let lineage = self.inner.lineage.get().ok_or_else(denied)?;
        Ok(self.descendant_usage(lineage, &self.lock_state()))
    }

    /// Management inspection must not wait behind child admission or settlement.
    /// Only ledgers without delegation return an absent snapshot.
    pub fn try_descendant_snapshot(
        &self,
    ) -> Result<Option<DescendantBudgetSnapshot>, PlatformError> {
        let Some(lineage) = self.inner.lineage.get() else {
            return Ok(None);
        };
        let state =
            self.inner.state.try_lock().map_err(|_| {
                failure(PlatformErrorCode::Unavailable, "descendant-accounting-busy")
            })?;
        Ok(Some(self.descendant_usage(lineage, &state)))
    }

    fn descendant_usage(
        &self,
        lineage: &Lineage,
        state: &AccountingState,
    ) -> DescendantBudgetSnapshot {
        DescendantBudgetSnapshot {
            depth: lineage.depth,
            live_descendants: lineage.tree.live.load(Ordering::Acquire),
            live_children: lineage.live_children.load(Ordering::Acquire),
            reserved_memory_bytes: state.child_reserved_memory,
            live_observed_child_memory_bytes: state.child_observed_memory,
            closed: self.inner.closed.load(Ordering::Acquire),
        }
    }
    fn check_delegation(&self, now: Instant) -> Result<(), PlatformError> {
        if self.descendant_is_cancelled() {
            return Err(failure(
                PlatformErrorCode::Cancelled,
                "descendant-parent-closed",
            ));
        }
        self.check_deadline_at(now)
            .map_err(|e| e.to_platform_error())
    }
}
impl ChildBudgetDelegation {
    #[must_use]
    pub fn grant(&self) -> EffectiveActivationBudget {
        let budget = self.budget.as_ref().expect("affine delegation");
        EffectiveActivationBudget {
            budget: budget.granted().clone(),
            deadline: budget.deadline().clone(),
        }
    }
    /// The normal node admission result may narrow the reserved grant. This
    /// consumes the sole reservation; admitted descendants cannot be cloned.
    pub fn accept(
        mut self,
        admitted: &EffectiveActivationBudget,
        cancellation: Arc<dyn BudgetCancellationProbe>,
        now: Instant,
    ) -> Result<ChildBudgetOwner, PlatformError> {
        let mut budget = self.budget.take().expect("affine delegation");
        budget.check_delegation(now)?;
        if admitted.budget.intersect(budget.granted()) != admitted.budget
            || admitted.deadline.monotonic().is_none_or(|d| {
                d > budget.deadline().monotonic().expect("finite parent") || d <= now
            })
            || admitted.deadline.admitted_at_monotonic() < budget.inner.started_at
            || admitted.deadline.admitted_at_monotonic() > now
            || cancellation.is_cancelled()
        {
            return Err(denied());
        }
        admitted
            .require_executable_capacity()
            .map_err(|e| e.to_platform_error())?;
        let inner = Arc::get_mut(&mut budget.inner).expect("pre-admission ledger is private");
        inner.granted.clone_from(&admitted.budget);
        inner.deadline.clone_from(&admitted.deadline);
        inner.started_at = admitted.deadline.admitted_at_monotonic();
        let lineage = inner.lineage.get_mut().expect("reserved lineage");
        lineage.cancellation = cancellation;
        lineage.parent.as_mut().expect("child reservation").accepted = true;
        Ok(ChildBudgetOwner { budget })
    }
}
impl ChildBudgetOwner {
    #[must_use]
    pub fn accounting(&self) -> &ActivationBudget {
        &self.budget
    }
    /// Called after the execution owner has established actual completion.
    /// Ordinary retained accounting owners still hold cumulative reservations.
    /// Memory-only owners retain physical capacity until their actual drop.
    #[must_use]
    pub fn finish(self, reported: Option<&BudgetConsumption>, now: Instant) -> BudgetFinalization {
        self.budget.finalize_at(reported, now)
    }
}
fn failure(code: PlatformErrorCode, message: &'static str) -> PlatformError {
    PlatformError {
        code,
        message: message.into(),
        retryable: false,
        details: vec![],
    }
}
fn denied() -> PlatformError {
    failure(
        PlatformErrorCode::PermissionDenied,
        "descendant-grant-invalid",
    )
}
fn capacity() -> PlatformError {
    failure(PlatformErrorCode::ResourceExhausted, "descendant-capacity")
}
