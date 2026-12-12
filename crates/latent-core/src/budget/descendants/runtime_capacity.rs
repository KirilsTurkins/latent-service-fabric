use super::ActivationBudget;
use std::sync::{
    atomic::{AtomicU16, Ordering},
    OnceLock,
};

#[derive(Debug, Default)]
pub(super) struct Capacity {
    limits: OnceLock<[u32; 7]>,
    occupied: [AtomicU16; 7],
}

#[must_use]
pub(crate) struct PendingSlot<'a> {
    counter: Option<&'a AtomicU16>,
}

impl PendingSlot<'_> {
    pub(crate) fn commit(mut self) {
        self.counter = None;
    }
}

impl Drop for PendingSlot<'_> {
    fn drop(&mut self) {
        if let Some(counter) = self.counter {
            release(counter);
        }
    }
}

fn release(counter: &AtomicU16) {
    let previous = counter.fetch_sub(1, Ordering::AcqRel);
    assert_ne!(previous, 0, "runtime capacity underflow");
}

impl ActivationBudget {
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
        let capacity = self.runtime_capacity();
        let limit = capacity.limits.get().expect("installed runtime limits")[index];
        (
            limit,
            u32::from(capacity.occupied[index].load(Ordering::Acquire)),
        )
    }

    pub(crate) fn reserve_runtime_slot(&self, index: usize) -> Result<PendingSlot<'_>, (u32, u32)> {
        let capacity = self.runtime_capacity();
        let limit = capacity.limits.get().expect("installed runtime limits")[index];
        let counter = &capacity.occupied[index];
        counter
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |used| {
                if u32::from(used) < limit {
                    used.checked_add(1)
                } else {
                    None
                }
            })
            .map_err(|used| (limit, u32::from(used)))?;
        Ok(PendingSlot {
            counter: Some(counter),
        })
    }

    pub(crate) fn release_runtime_slot(&self, index: usize) {
        release(&self.runtime_capacity().occupied[index]);
    }
}
