//! A borrowed range belongs to one open snapshot and a single synchronous
//! scan call. Neither a database guard nor a reference crosses the host ABI.
use super::{Family, ReadView, ReadableTable, StoreError};
use std::ops::Bound;

type Bytes<'a> = redb::AccessGuard<'a, &'static [u8]>;
type Raw<'a> = (Bytes<'a>, Bytes<'a>);
type BorrowedRow<'a> = (&'a [u8], &'a [u8]);

pub(super) struct Rows<'a> {
    view: &'a ReadView,
    start: Vec<u8>,
    range: redb::Range<'a, &'static [u8], &'static [u8]>,
}

impl ReadView {
    pub(super) fn prefix_rows(
        &self,
        family: Family,
        prefix: &[u8],
        exclusive_after: Option<&[u8]>,
    ) -> Result<Rows<'_>, StoreError> {
        if self.opened.elapsed() > self.limits.maximum_view_age {
            return Err(StoreError::SnapshotExpired);
        }
        if prefix.len() > self.limits.maximum_key_bytes
            || exclusive_after.is_some_and(|key| {
                !key.starts_with(prefix) || key.len() > self.limits.maximum_key_bytes
            })
        {
            return Err(StoreError::Invalid);
        }
        let family = [family as u8];
        let start = [family.as_slice(), prefix].concat();
        let after;
        let lower = if let Some(key) = exclusive_after {
            after = [family.as_slice(), key].concat();
            Bound::Excluded(after.as_slice())
        } else {
            Bound::Included(start.as_slice())
        };
        let range = self
            .rows
            .as_ref()
            .expect("retained view")
            .range((lower, Bound::Unbounded))
            .map_err(|_| StoreError::Corrupt)?;
        Ok(Rows {
            view: self,
            start,
            range,
        })
    }

    pub(crate) fn state_rows(
        &self,
        prefix: &[u8],
        after: Option<&[u8]>,
    ) -> Result<StateRows<'_>, StoreError> {
        let mut rows = self.prefix_rows(Family::State, prefix, after)?;
        let current = rows.read()?;
        Ok(StateRows {
            rows,
            current,
            next: None,
            needs_lookahead: true,
        })
    }
}

impl<'a> Rows<'a> {
    pub(super) fn read(&mut self) -> Result<Option<Raw<'a>>, StoreError> {
        let Some(row) = self.range.next() else {
            return Ok(None);
        };
        let (key, value) = row.map_err(|_| StoreError::Corrupt)?;
        let limits = self.view.limits;
        if !key.value().starts_with(&self.start) {
            return Ok(None);
        }
        if key.value().len() < 2
            || key.value().len() > limits.maximum_key_bytes + 1
            || value.value().len() > limits.maximum_value_bytes
        {
            return Err(StoreError::Corrupt);
        }
        Ok(Some((key, value)))
    }
}

/// Preserve the original single-row scan and one-row structural lookahead.
/// A staged key may precede the current row. Do not advance it in that case.
pub(crate) struct StateRows<'a> {
    rows: Rows<'a>,
    current: Option<Raw<'a>>,
    next: Option<Raw<'a>>,
    needs_lookahead: bool,
}

impl StateRows<'_> {
    pub(crate) fn front(
        &mut self,
        maximum_bytes: usize,
    ) -> Result<Option<BorrowedRow<'_>>, StoreError> {
        let view = self.rows.view;
        if view.opened.elapsed() > view.limits.maximum_view_age {
            return Err(StoreError::SnapshotExpired);
        }
        let Some((key, value)) = &self.current else {
            return Ok(None);
        };
        if key
            .value()
            .len()
            .checked_add(value.value().len())
            .is_none_or(|size| size > maximum_bytes)
        {
            return Err(StoreError::Capacity);
        }
        if self.needs_lookahead {
            self.needs_lookahead = false;
            self.next = self.rows.read()?;
        }
        Ok(Some((&key.value()[1..], value.value())))
    }

    pub(crate) fn advance(&mut self) {
        self.current = self.next.take();
        self.needs_lookahead = true;
    }
}
