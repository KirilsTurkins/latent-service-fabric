//! Read-only escaped recovery custody. Every clone shares the original paid
//! Pending allocation and graph; the bounded container is entirely inline.
use super::{AuditArc, AuditOperationAttempt, CriticalSlot, Ordering, Pending, MAX_PENDING};

#[derive(Clone)]
pub struct AuditPendingAttemptView {
    pending: AuditArc<Pending>,
    sequence: u64,
}
impl AuditPendingAttemptView {
    #[must_use]
    pub fn sequence(&self) -> u64 {
        self.sequence
    }
    #[must_use]
    pub fn attempt(&self) -> &AuditOperationAttempt {
        &self.pending.attempt
    }
}

#[derive(Clone, Default)]
pub struct AuditPendingAttempts([Option<AuditPendingAttemptView>; MAX_PENDING]);
impl AuditPendingAttempts {
    pub(super) fn from_slots(slots: &[CriticalSlot; MAX_PENDING]) -> Self {
        let mut views = std::array::from_fn(|i| {
            let pending = slots[i].pending.as_ref()?;
            let sequence = pending.sequence.load(Ordering::Acquire);
            (sequence > 0).then(|| AuditPendingAttemptView {
                pending: pending.clone(),
                sequence,
            })
        });
        views.sort_unstable_by_key(|row| row.as_ref().map_or((true, 0), |p| (false, p.sequence)));
        Self(views)
    }
    #[must_use]
    pub fn len(&self) -> usize {
        self.0.iter().flatten().count()
    }
    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.first().is_none()
    }
    #[must_use]
    pub fn first(&self) -> Option<&AuditPendingAttemptView> {
        self.0[0].as_ref()
    }
}
impl IntoIterator for AuditPendingAttempts {
    type Item = AuditPendingAttemptView;
    type IntoIter =
        std::iter::Flatten<std::array::IntoIter<Option<AuditPendingAttemptView>, MAX_PENDING>>;
    fn into_iter(self) -> Self::IntoIter {
        self.0.into_iter().flatten()
    }
}
