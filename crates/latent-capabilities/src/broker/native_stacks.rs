//! Cumulative physical stack activity for one broker. The observer retains
//! only the four counters, so late releases cannot keep a session open.
use super::CapabilitySession;
use std::sync::{
    atomic::{AtomicU64, Ordering},
    Arc,
};

#[derive(Clone, Default)]
pub struct NativeStackMetrics(Arc<[AtomicU64; 4]>);

impl CapabilitySession {
    #[must_use]
    pub fn native_stack_metrics(&self) -> Option<NativeStackMetrics> {
        self.core.owner.native_stacks.clone()
    }
}

impl NativeStackMetrics {
    /// Record a successful mapping, including its guard page.
    pub fn mapped(&self, bytes: usize) {
        self.add(0, bytes);
    }

    /// Call only after the operating system releases the whole mapping.
    pub fn unmapped(&self, bytes: usize) {
        self.add(2, bytes);
    }

    fn add(&self, index: usize, bytes: usize) {
        for (i, amount) in [(index, 1), (index + 1, bytes as u64)] {
            let _ = self.0[i].fetch_update(Ordering::Release, Ordering::Relaxed, |n| {
                Some(n.saturating_add(amount))
            });
        }
    }

    pub(super) fn snapshot(&self) -> [u64; 4] {
        // Read releases first. Each precedes the corresponding map sample,
        // even if another stack is allocated while this inspection runs.
        let released = self.0[2].load(Ordering::Acquire);
        let released_bytes = self.0[3].load(Ordering::Acquire);
        [
            self.0[0].load(Ordering::Acquire),
            self.0[1].load(Ordering::Acquire),
            released,
            released_bytes,
        ]
    }
}
