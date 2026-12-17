//! Count original ledgers without retaining any budget, broker or authority.
use super::ActivationBudget;
use std::sync::Arc;

#[derive(Debug, Default)]
struct Slot {
    tenant: [u8; 32],
    marker: Arc<()>,
}

/// Bounded, preallocated observation for a broker with tenant reporting enabled.
/// The broker serializes registration and sampling with session publication.
/// The last budget reference may disappear on any thread without a lock.
#[derive(Debug)]
pub struct TenantLedgers {
    slots: Vec<Slot>,
    overflow: Arc<()>,
}

impl TenantLedgers {
    #[must_use]
    pub fn new(limit: usize) -> Self {
        Self {
            slots: std::iter::repeat_with(Slot::default).take(limit).collect(),
            overflow: Arc::default(),
        }
    }

    /// The tenant key is a digest of the authenticated session tenant. One
    /// marker is attached per original ledger, regardless of budget clones.
    pub fn track(&mut self, tenant: [u8; 32], budget: &ActivationBudget) {
        budget.inner.tenant_ledger.get_or_init(|| {
            if let Some(slot) = self.slots.iter().find(|slot| slot.tenant == tenant) {
                return Arc::clone(&slot.marker);
            }
            for slot in &mut self.slots {
                if Arc::get_mut(&mut slot.marker).is_some() {
                    slot.tenant = tenant;
                    return Arc::clone(&slot.marker);
                }
            }
            // Late owners can span more distinct tenants than active cells.
            // Never reject admission or lose the uncertainty on slot reuse.
            Arc::clone(&self.overflow)
        });
    }

    /// None while a ledger could not be attributed. Never substitute zero.
    #[must_use]
    pub fn outstanding(&self, tenant: [u8; 32]) -> Option<usize> {
        if Arc::strong_count(&self.overflow) != 1 {
            return None;
        }
        Some(
            self.slots
                .iter()
                .find(|slot| slot.tenant == tenant)
                .map_or(0, |slot| Arc::strong_count(&slot.marker) - 1),
        )
    }
}
