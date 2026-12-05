use super::{RowMutation, StoreError, StoreLimits};
use redb::ReadableTable;

/// Exact logical usage of the last committed row table. Rebuilt on open and
/// updated by the serialized engine writer from the old and new row images.
#[derive(Clone, Copy, Default)]
pub(super) struct Charge {
    rows: usize,
    bytes: usize,
    value_bytes: usize,
    promised: usize,
    covered: usize,
}

impl Charge {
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
    ) -> Result<Self, StoreError> {
        for mutation in mutations {
            let key = mutation.key.encoded(limits)?;
            let old = table.get(key.as_slice()).map_err(|_| StoreError::Corrupt)?;
            let before = old
                .map(|value| Self::row(limits, &key, value.value()))
                .transpose()?
                .unwrap_or_default();
            let after = mutation
                .value
                .as_deref()
                .map(|value| Self::row(limits, &key, value))
                .transpose()?
                .unwrap_or_default();
            self.replace(before, after)?;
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
            bytes: (key.len() + value.len())
                .checked_add(reservation.reserved)
                .ok_or(StoreError::Capacity)?,
            value_bytes: value.len(),
            promised: reservation.promised,
            covered: reservation.covered,
        })
    }

    fn replace(&mut self, old: Self, new: Self) -> Result<(), StoreError> {
        self.rows = replace(self.rows, old.rows, new.rows)?;
        self.bytes = replace(self.bytes, old.bytes, new.bytes)?;
        self.value_bytes = replace(self.value_bytes, old.value_bytes, new.value_bytes)?;
        self.promised = replace(self.promised, old.promised, new.promised)?;
        self.covered = replace(self.covered, old.covered, new.covered)?;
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

fn replace(total: usize, old: usize, new: usize) -> Result<usize, StoreError> {
    total
        .checked_sub(old)
        .ok_or(StoreError::Corrupt)?
        .checked_add(new)
        .ok_or(StoreError::Capacity)
}
