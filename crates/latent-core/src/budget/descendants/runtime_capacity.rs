use super::ActivationBudget;
use std::sync::{
    atomic::{AtomicU32, AtomicU64, Ordering},
    Arc, OnceLock,
};

#[derive(Debug, Default)]
pub(super) struct Capacity {
    limits: OnceLock<[u32; 7]>,
    slots: [SlotCounter; 7],
    lifecycle: AtomicU32,
    closed_counts: OnceLock<Arc<[AtomicU64; 5]>>,
}

// A single modification order splits events at session destruction. The
// closing thread counts earlier bits, and each first later event counts itself.
const SESSION_CLOSED: u32 = 1 << 31;

fn increment(counter: &AtomicU64) {
    let _ = counter.fetch_update(Ordering::Relaxed, Ordering::Relaxed, |n| n.checked_add(1));
}

#[derive(Debug, Default)]
struct SlotCounter(AtomicU32);

impl SlotCounter {
    const CURRENT: u32 = u16::MAX as u32;
    // Bits 16..30 hold the high water mark. Refusal is sticky for this
    // activation tree only, including after the last owner settles.
    const REFUSED: u32 = 1 << 31;

    fn sample(&self) -> (u32, u32, bool) {
        let value = self.0.load(Ordering::Acquire);
        (
            value & Self::CURRENT,
            (value & !Self::REFUSED) >> 16,
            value & Self::REFUSED != 0,
        )
    }

    fn reserve(&self, limit: u32) -> Result<(), (u32, u32)> {
        self.0
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |value| {
                let used = value & Self::CURRENT;
                let next = used + 1;
                let peak = ((value & !Self::REFUSED) >> 16).max(next);
                (next <= limit && next < (Self::REFUSED >> 16))
                    .then_some((value & Self::REFUSED) | (peak << 16) | next)
            })
            .map(|_| ())
            .map_err(|value| (limit, value & Self::CURRENT))
    }

    fn release(&self) {
        let previous = self.0.fetch_sub(1, Ordering::AcqRel);
        assert_ne!(previous & Self::CURRENT, 0, "runtime capacity underflow");
    }
}

#[must_use]
pub(crate) struct PendingSlot<'a> {
    counter: Option<&'a SlotCounter>,
}

impl PendingSlot<'_> {
    pub(crate) fn commit(mut self) {
        self.counter = None;
    }
}

impl Drop for PendingSlot<'_> {
    fn drop(&mut self) {
        if let Some(counter) = self.counter {
            counter.release();
        }
    }
}

impl ActivationBudget {
    /// Once per root, including events in delegated budgets. The five flags
    /// record drain entry, cancellation, stale wake rejection, retirement
    /// blocked by owners, and completed retirement, respectively. They can
    /// overlap and never authorize reuse or change capacity.
    #[must_use]
    pub fn root_runtime_lifecycle(&self) -> Option<[bool; 5]> {
        let lineage = self.inner.lineage.get()?;
        if lineage.parent.is_some() {
            return None;
        }
        let capacity = &lineage.tree.runtime;
        capacity.limits.get()?;
        let bits = capacity.lifecycle.load(Ordering::Relaxed);
        Some(std::array::from_fn(|i| bits & (1 << i) != 0))
    }

    /// Attach only the node counters. The last session reference can disappear
    /// before the backend checks the original runtime after Store destruction.
    /// No broker, session or application work is retained for reporting.
    pub fn report_closed_runtime(&self, counts: &Arc<[AtomicU64; 5]>) {
        let Some(lineage) = self.inner.lineage.get() else {
            return;
        };
        let capacity = &lineage.tree.runtime;
        if lineage.parent.is_some()
            || capacity.limits.get().is_none()
            || capacity.closed_counts.set(Arc::clone(counts)).is_err()
        {
            return;
        }
        let seen = capacity
            .lifecycle
            .fetch_or(SESSION_CLOSED, Ordering::Release);
        for (index, counter) in counts.iter().enumerate() {
            if seen & (1 << index) != 0 {
                increment(counter);
            }
        }
    }

    pub(crate) fn observe_runtime_event(&self, event: crate::activation_runtime::RuntimeEvent) {
        let capacity = self.runtime_capacity();
        let index = event as usize;
        let bit = 1 << index;
        let previous = capacity.lifecycle.fetch_or(bit, Ordering::Acquire);
        if previous & (SESSION_CLOSED | bit) == SESSION_CLOSED {
            if let Some(counts) = capacity.closed_counts.get() {
                increment(&counts[index]);
            }
        }
    }

    /// Sample live reservations across a root and its descendants. A delegated
    /// budget shares this tree and must not contribute a second sample.
    /// The order is tasks, executors, queued work, waits, timers, results and
    /// native owners. Each count is atomic, the group is not a transaction.
    #[must_use]
    pub fn root_runtime_reservations(&self) -> Option<[u32; 7]> {
        self.root_runtime_samples()
            .map(|samples| samples.map(|(current, _, _)| current))
    }

    /// Return (current, peak, capacity refused) from one atomic read per
    /// root bucket. A failed preflight also counts, even at a zero limit.
    /// The peak includes provisional reservations and lasts only for this tree.
    #[must_use]
    pub fn root_runtime_samples(&self) -> Option<[(u32, u32, bool); 7]> {
        self.root_runtime_pressure()
            .map(|samples| samples.map(|(used, peak, refused, _)| (used, peak, refused)))
    }

    /// Pair each root sample with its immutable tree ceiling. The ceiling
    /// includes all delegated Stores, even those with smaller local limits.
    #[must_use]
    pub fn root_runtime_pressure(&self) -> Option<[(u32, u32, bool, u32); 7]> {
        let lineage = self.inner.lineage.get()?;
        if lineage.parent.is_some() {
            return None;
        }
        let capacity = &lineage.tree.runtime;
        let limits = capacity.limits.get()?;
        Some(std::array::from_fn(|i| {
            let (used, peak, refused) = capacity.slots[i].sample();
            (used, peak, refused, limits[i])
        }))
    }

    fn runtime_capacity(&self) -> &Capacity {
        &self
            .inner
            .lineage
            .get()
            .expect("installed runtime lineage")
            .tree
            .runtime
    }

    pub fn bind_runtime_profile(&self, limits: crate::activation_runtime::RuntimeLimits) {
        if self.profile() == crate::BudgetProfile::Phase3 && limits.validate().is_ok() {
            if let Some(lineage) = self.inner.lineage.get() {
                lineage.tree.runtime.limits.get_or_init(|| limits.values());
            }
        }
    }

    pub(crate) fn runtime_limits(&self, local: [u32; 7]) -> [u32; 7] {
        let bound = self.runtime_capacity().limits.get_or_init(|| local);
        std::array::from_fn(|i| local[i].min(bound[i]))
    }

    pub(crate) fn runtime_occupancy(&self, index: usize) -> (u32, u32) {
        let (limit, used, _) = self.runtime_slot_counts(index);
        (limit, used)
    }

    pub(crate) fn runtime_slot_counts(&self, index: usize) -> (u32, u32, u32) {
        let capacity = self.runtime_capacity();
        let limit = capacity.limits.get().expect("installed runtime limits")[index];
        let (reserved, peak, _) = capacity.slots[index].sample();
        (limit, reserved, peak)
    }

    pub(crate) fn record_runtime_refusal(&self, index: usize) {
        self.runtime_capacity().slots[index]
            .0
            .fetch_or(SlotCounter::REFUSED, Ordering::AcqRel);
    }

    pub(crate) fn reserve_runtime_slot(&self, index: usize) -> Result<PendingSlot<'_>, (u32, u32)> {
        let capacity = self.runtime_capacity();
        let limit = capacity.limits.get().expect("installed runtime limits")[index];
        let counter = &capacity.slots[index];
        counter
            .reserve(limit)
            .inspect_err(|_| self.record_runtime_refusal(index))?;
        Ok(PendingSlot {
            counter: Some(counter),
        })
    }

    pub(crate) fn release_runtime_slot(&self, index: usize) {
        self.runtime_capacity().slots[index].release();
    }
}
