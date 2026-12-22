use super::{RowMutation, StoreError, StoreLimits};
use redb::ReadableTable;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc, Mutex,
};

/// Node-wide charge used by the writer for its next admission decision.
/// Includes encoded row keys, values and unconsumed logical reservations.
/// The physical file has independent COW, page and metadata costs.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct StoreLogicalCapacity {
    pub rows: usize,
    pub row_limit: usize,
    pub ordinary_row_limit: usize,
    pub charged_bytes: usize,
    pub byte_limit: usize,
    pub ordinary_byte_limit: usize,
    pub value_bytes: usize,
}

impl super::EmbeddedStore {
    /// Observe the last committed charge without a scan or waiting for the
    /// writer. No value is available across an uncertain commit or quarantine.
    /// This is a node observation, not an attribute of a caller's read view.
    pub fn logical_capacity(&self) -> Result<StoreLogicalCapacity, StoreError> {
        self.charge.snapshot(self.limits)
    }

    pub(crate) fn logical_observer(&self) -> LogicalObserver {
        LogicalObserver(Arc::downgrade(&self.charge))
    }
}

/// A status reader never holds a database, view, or storage operation alive.
/// The quarantine bit belongs to the same writer generation as its charge.
#[derive(Clone)]
pub(crate) struct LogicalObserver(std::sync::Weak<WriterCharge>);

impl LogicalObserver {
    pub(crate) fn snapshot(&self, limits: StoreLimits) -> Result<StoreLogicalCapacity, StoreError> {
        self.0
            .upgrade()
            .ok_or(StoreError::Unavailable)?
            .snapshot(limits)
    }
}

pub(super) struct WriterCharge {
    pub(super) committed: Mutex<Charge>,
    pub(super) quarantined: AtomicBool,
}

impl WriterCharge {
    fn snapshot(&self, limits: StoreLimits) -> Result<StoreLogicalCapacity, StoreError> {
        let charge = self.committed.try_lock().map_err(|error| match error {
            std::sync::TryLockError::WouldBlock => StoreError::Capacity,
            std::sync::TryLockError::Poisoned(_) => StoreError::Unavailable,
        })?;
        if self.quarantined.load(Ordering::Acquire) {
            return Err(StoreError::Unavailable);
        }
        let (ordinary_row_limit, ordinary_byte_limit) = charge.ordinary_limits(limits);
        Ok(StoreLogicalCapacity {
            ordinary_row_limit,
            ordinary_byte_limit,
            rows: charge.rows,
            row_limit: limits.maximum_rows,
            charged_bytes: charge.bytes,
            byte_limit: limits.maximum_logical_bytes,
            value_bytes: charge.value_bytes,
        })
    }
}

/// Exact logical usage of the last committed row table. Rebuilt on open and
/// updated by the serialized engine writer from the old and new row images.
#[derive(Clone, Copy, Default)]
pub(super) struct Charge {
    rows: usize,
    bytes: usize,
    value_bytes: usize,
    promised: usize,
    covered: usize,
    dispatcher_owners: usize,
    outbox_changes: u64,
}

impl Charge {
    pub(super) fn outbox_changes(self) -> Option<u64> {
        (self.outbox_changes != u64::MAX).then_some(self.outbox_changes)
    }

    pub(super) fn value_bytes(self) -> usize {
        self.value_bytes
    }

    pub(super) fn scan(
        limits: StoreLimits,
        table: &impl ReadableTable<&'static [u8], &'static [u8]>,
        mut check_live: impl FnMut() -> Result<(), StoreError>,
    ) -> Result<Self, StoreError> {
        let mut charge = Self::default();
        for row in table.iter().map_err(|_| StoreError::Corrupt)? {
            check_live()?;
            let (key, value) = row.map_err(|_| StoreError::Corrupt)?;
            charge.replace(
                Self::default(),
                Self::row(limits, key.value(), value.value())?,
            )?;
            charge.check_limits(limits)?;
        }
        charge.check_coverage()?;
        Ok(charge)
    }

    pub(super) fn after_changes(
        mut self,
        limits: StoreLimits,
        table: &impl ReadableTable<&'static [u8], &'static [u8]>,
        mutations: &[RowMutation],
        key: &mut Vec<u8>,
    ) -> Result<Self, StoreError> {
        for mutation in mutations {
            mutation.key.encode_into(limits, key)?;
            let old = table.get(key.as_slice()).map_err(|_| StoreError::Corrupt)?;
            let before = old
                .map(|value| Self::row(limits, key, value.value()))
                .transpose()?
                .unwrap_or_default();
            let after = mutation
                .value
                .as_deref()
                .map(|value| Self::row(limits, key, value))
                .transpose()?
                .unwrap_or_default();
            self.replace(before, after)?;
            if mutation.key.family == super::Family::Outbox {
                self.outbox_changes = self.outbox_changes.saturating_add(1);
            }
        }
        // Check the whole batch. Replacing a reservation and its covering
        // ledger can temporarily exceed the limit in either mutation order.
        self.check_limits(limits)?;
        self.check_coverage()?;
        Ok(self)
    }

    fn row(limits: StoreLimits, key: &[u8], value: &[u8]) -> Result<Self, StoreError> {
        if key.len() < 2
            || key.len() > limits.maximum_key_bytes + 1
            || !(1..=10).contains(&key[0])
            || value.len() > limits.maximum_value_bytes
        {
            return Err(StoreError::Corrupt);
        }
        let reservation = crate::reservation::reservation_charge(key, value)?;
        Ok(Self {
            rows: 1,
            outbox_changes: 0,
            bytes: (key.len() + value.len())
                .checked_add(reservation.reserved)
                .ok_or(StoreError::Capacity)?,
            value_bytes: value.len(),
            promised: reservation.promised,
            covered: reservation.covered,
            dispatcher_owners: usize::from(
                key[0] == super::Family::Maintenance as u8
                    && &key[1..] == crate::tenant::DISPATCH_OWNER,
            ),
        })
    }

    fn replace(&mut self, old: Self, new: Self) -> Result<(), StoreError> {
        self.rows = replace(self.rows, old.rows, new.rows)?;
        self.bytes = replace(self.bytes, old.bytes, new.bytes)?;
        self.value_bytes = replace(self.value_bytes, old.value_bytes, new.value_bytes)?;
        self.promised = replace(self.promised, old.promised, new.promised)?;
        self.covered = replace(self.covered, old.covered, new.covered)?;
        self.dispatcher_owners = replace(
            self.dispatcher_owners,
            old.dispatcher_owners,
            new.dispatcher_owners,
        )?;
        Ok(())
    }

    fn ordinary_limits(self, limits: StoreLimits) -> (usize, usize) {
        if self.dispatcher_owners == 0 {
            return (limits.maximum_rows, limits.maximum_logical_bytes);
        }
        (
            limits
                .maximum_rows
                .saturating_sub(crate::tenant::PAUSE_ROWS),
            limits
                .maximum_logical_bytes
                .saturating_sub(crate::tenant::PAUSE_BYTES),
        )
    }

    /// The absolute checks also apply to pauses and reopened legacy stores.
    /// After a pause, or when opening older data already over the ordinary
    /// threshold, permit non-growing replacements and reclamation. A resume
    /// always has to restore both margins before its acceptance fence.
    pub(super) fn check_growth(
        self,
        old: Self,
        limits: StoreLimits,
        control: Option<crate::tenant::GlobalControlAction>,
    ) -> Result<(), StoreError> {
        use crate::tenant::GlobalControlAction;
        if control == Some(GlobalControlAction::Pause) {
            return Ok(());
        }
        let (rows, bytes) = self.ordinary_limits(limits);
        let resume = control == Some(GlobalControlAction::Resume);
        if (self.rows > rows && (resume || self.rows > old.rows))
            || (self.bytes > bytes && (resume || self.bytes > old.bytes))
        {
            return Err(StoreError::Capacity);
        }
        Ok(())
    }

    fn check_limits(self, limits: StoreLimits) -> Result<(), StoreError> {
        if self.rows > limits.maximum_rows || self.bytes > limits.maximum_logical_bytes {
            return Err(StoreError::Capacity);
        }
        Ok(())
    }

    fn check_coverage(self) -> Result<(), StoreError> {
        if self.promised > self.covered {
            return Err(StoreError::UnsupportedFormat);
        }
        Ok(())
    }
}

#[test]
fn saturated_outbox_changes_cannot_certify_stability() {
    let charge = Charge {
        outbox_changes: u64::MAX,
        ..Charge::default()
    };
    assert_eq!(charge.outbox_changes(), None);
}

fn replace(total: usize, old: usize, new: usize) -> Result<usize, StoreError> {
    total
        .checked_sub(old)
        .ok_or(StoreError::Corrupt)?
        .checked_add(new)
        .ok_or(StoreError::Capacity)
}
