//! Fixed backing-file observations. No keys, paths, thread or caller identities.
use super::{StoreError, StoreFileStatus};
use std::time::Duration;

const WINDOW: usize = 32;

/// One engine-file lifetime. Durations measure synchronous backend calls, not
/// time in a queue or a guarantee about persistence beyond the operating system.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct StoreFileActivity {
    pub reads: u64,
    pub read_bytes: u64,
    pub writes: u64,
    pub written_bytes: u64,
    pub successful_syncs: u64,
    pub sync_nanos: u64,
    pub failed_operations: u64,
    pub failed_syncs: u64,
    pub saturated: bool,
    recent: [u64; WINDOW],
}

#[derive(Clone, Copy)]
pub(super) enum Completion {
    Read(usize),
    Write(usize),
    Sync(Duration),
    Metadata,
}

impl StoreFileStatus {
    /// A snapshot never waits for a live operation or reopens the store.
    /// Final counters remain available after close, independent of close success.
    pub fn activity(&self) -> Result<StoreFileActivity, StoreError> {
        self.io
            .try_lock()
            .map(|state| state.activity)
            .map_err(|_| StoreError::Unavailable)
    }
}

fn slot(index: u64) -> usize {
    usize::try_from(index % WINDOW as u64).expect("fixed observation window fits usize")
}

impl StoreFileActivity {
    /// Successful sync durations after a prior count on this same file. A
    /// lapped cursor or a saturated counter cannot yield a partial series.
    #[must_use]
    pub fn syncs_since(&self, after: u64) -> Option<impl Iterator<Item = u64> + '_> {
        let count = self.successful_syncs.checked_sub(after)?;
        if self.saturated || count > WINDOW as u64 {
            return None;
        }
        Some((after..self.successful_syncs).map(|i| self.recent[slot(i)]))
    }

    pub(super) fn record(&mut self, completed: Completion, success: bool) {
        let mut add = |value: &mut u64, increment: u64| {
            if let Some(next) = value.checked_add(increment) {
                *value = next;
            } else {
                *value = u64::MAX;
                self.saturated = true;
            }
        };
        if !success {
            add(&mut self.failed_operations, 1);
            if matches!(completed, Completion::Sync(_)) {
                add(&mut self.failed_syncs, 1);
            }
            return;
        }
        match completed {
            Completion::Read(bytes) => {
                add(&mut self.reads, 1);
                add(&mut self.read_bytes, bytes as u64);
            }
            Completion::Write(bytes) => {
                add(&mut self.writes, 1);
                add(&mut self.written_bytes, bytes as u64);
            }
            Completion::Sync(time) => {
                let elapsed = u64::try_from(time.as_nanos()).unwrap_or(u64::MAX);
                self.recent[slot(self.successful_syncs)] = elapsed;
                add(&mut self.successful_syncs, 1);
                add(&mut self.sync_nanos, elapsed);
                self.saturated |= time.as_nanos() > u128::from(u64::MAX);
            }
            Completion::Metadata => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn completion_window_rejects_lost_samples_and_does_not_count_failed_transfers() {
        let mut sample = StoreFileActivity::default();
        for nanos in 1..=35 {
            sample.record(Completion::Sync(Duration::from_nanos(nanos)), true);
        }
        sample.record(Completion::Sync(Duration::from_secs(3)), false);
        sample.record(Completion::Write(4096), false);
        sample.record(Completion::Read(512), true);
        assert!(sample.syncs_since(2).is_none());
        assert!(sample.syncs_since(36).is_none());
        assert!(sample.syncs_since(3).unwrap().eq(4..=35));
        assert_eq!(sample.sync_nanos, 630);
        assert_eq!((sample.failed_operations, sample.failed_syncs), (2, 1));
        assert_eq!((sample.read_bytes, sample.written_bytes), (512, 0));
        sample.writes = u64::MAX;
        sample.record(Completion::Write(42), true);
        assert!(sample.saturated && sample.syncs_since(34).is_none());
    }
}
