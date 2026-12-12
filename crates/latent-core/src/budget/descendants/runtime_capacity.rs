use super::ActivationBudget;
use std::sync::{
    atomic::{AtomicU32, Ordering},
    OnceLock,
};

#[derive(Debug, Default)]
pub(super) struct Capacity {
    limits: OnceLock<[u32; 7]>,
    slots: [SlotCounter; 7],
}

#[derive(Debug, Default)]
struct SlotCounter(AtomicU32);

impl SlotCounter {
    const CURRENT: u32 = u16::MAX as u32;

    fn sample(&self) -> (u32, u32) {
        let value = self.0.load(Ordering::Acquire);
        (value & Self::CURRENT, value >> 16)
    }

    fn reserve(&self, limit: u32) -> Result<(), (u32, u32)> {
        self.0
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |value| {
                let used = value & Self::CURRENT;
                let next = used + 1;
                let peak = (value >> 16).max(next);
                (next <= limit && next <= Self::CURRENT).then_some((peak << 16) | next)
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
    /// Sample live reservations across a root and its descendants. A delegated
    /// budget shares this tree and must not contribute a second sample.
    /// The order is tasks, executors, queued work, waits, timers, results and
    /// native owners. Each count is atomic, the group is not a transaction.
    #[must_use]
    pub fn root_runtime_reservations(&self) -> Option<[u32; 7]> {
        self.root_runtime_samples()
            .map(|samples| samples.map(|(current, _)| current))
    }

    /// Return (current, peak) from one atomic read per root bucket. The peak
    /// includes provisional reservations and lasts only as long as this tree.
    #[must_use]
    pub fn root_runtime_samples(&self) -> Option<[(u32, u32); 7]> {
        let lineage = self.inner.lineage.get()?;
        if lineage.parent.is_some() {
            return None;
        }
        let capacity = &lineage.tree.runtime;
        capacity.limits.get()?;
        Some(std::array::from_fn(|i| capacity.slots[i].sample()))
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
        let (reserved, peak) = capacity.slots[index].sample();
        (limit, reserved, peak)
    }

    pub(crate) fn reserve_runtime_slot(&self, index: usize) -> Result<PendingSlot<'_>, (u32, u32)> {
        let capacity = self.runtime_capacity();
        let limit = capacity.limits.get().expect("installed runtime limits")[index];
        let counter = &capacity.slots[index];
        counter.reserve(limit)?;
        Ok(PendingSlot {
            counter: Some(counter),
        })
    }

    pub(crate) fn release_runtime_slot(&self, index: usize) {
        self.runtime_capacity().slots[index].release();
    }
}
