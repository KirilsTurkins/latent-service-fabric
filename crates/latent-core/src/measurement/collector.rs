use super::Stage;
use std::hash::{BuildHasher, RandomState};
use std::io::{self, Write};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

static RUN: OnceLock<Run> = OnceLock::new();

#[derive(Clone, Copy)]
pub(super) struct Id {
    key: u64,
    batch: u32,
    attempt: u32,
}

struct Row {
    id: Id,
    stage: Stage,
    started: Instant,
    value: u64,
}

struct Run {
    origin: Instant,
    seed: RandomState,
    stride: u32,
    limit: usize,
    entries: Mutex<Vec<Row>>,
    contention: AtomicU64,
    overflow: AtomicU64,
    unattributed: AtomicU64,
}

/// One process-local clock domain. No threads, queues or file handles per service.
pub fn begin(stride: u32, limit: usize) -> bool {
    if !(1..=1_000_000).contains(&stride) || !(1..=131_072).contains(&limit) {
        return false;
    }
    RUN.set(Run::new(stride, limit)).is_ok()
}

impl Run {
    fn new(stride: u32, limit: usize) -> Self {
        Self {
            origin: Instant::now(),
            seed: RandomState::new(),
            stride,
            limit,
            entries: Mutex::new(Vec::with_capacity(limit)),
            contention: AtomicU64::new(0),
            overflow: AtomicU64::new(0),
            unattributed: AtomicU64::new(0),
        }
    }

    fn push(&self, row: Row) {
        // Never block a runtime worker, a cancellation path or a cell release.
        let Ok(mut rows) = self.entries.try_lock() else {
            self.contention.fetch_add(1, Ordering::Relaxed);
            return;
        };
        if rows.len() == self.limit {
            self.overflow.fetch_add(1, Ordering::Relaxed);
        } else {
            rows.push(row);
        }
    }

    fn export(&self, out: &mut impl Write) -> io::Result<()> {
        let entries = self.entries.lock().unwrap_or_else(|e| e.into_inner());
        writeln!(
            out,
            "lsf.stages.v1\t{}\t{}\t{}\t{}",
            self.stride,
            self.contention.load(Ordering::Relaxed),
            self.overflow.load(Ordering::Relaxed),
            self.unattributed.load(Ordering::Relaxed)
        )?;
        for entry in entries.iter() {
            let id = entry.id;
            writeln!(
                out,
                "{}\t{}\t{}\t{:?}\t{}\t{}",
                id.key,
                id.batch,
                id.attempt,
                entry.stage,
                entry
                    .started
                    .saturating_duration_since(self.origin)
                    .as_nanos(),
                entry.value
            )?;
        }
        Ok(())
    }
}

/// Export after the server and its owners stop. Never write on a hot path.
pub fn write(mut out: impl Write) -> io::Result<()> {
    if let Some(run) = RUN.get() {
        run.export(&mut out)?;
    }
    out.flush()
}

// Only export the public driver's two bounded decimal indices. Arbitrary labels,
// tenant names, payloads, headers and client-chosen activation IDs never leave.
fn measured(value: &str) -> Option<(u32, u32)> {
    let (batch, index) = value.strip_prefix('w')?.split_once("-measured-")?;
    if batch.len() != 6
        || index.len() > 5
        || !batch
            .bytes()
            .chain(index.bytes())
            .all(|b| b.is_ascii_digit())
    {
        return None;
    }
    let batch = batch.parse().ok()?;
    let index = index.parse().ok()?;
    (batch != 0 && index < 30_000).then_some((batch, index))
}

pub(super) fn key(value: &str) -> Option<u64> {
    let run = RUN.get()?;
    if value.is_empty() || value.len() > 1024 {
        run.unattributed.fetch_add(1, Ordering::Relaxed);
        return None;
    }
    Some(run.seed.hash_one(value))
}

pub(super) fn effect(value: &str) -> Option<Id> {
    let run = RUN.get()?;
    if value.is_empty() || value.len() > 1024 {
        run.unattributed.fetch_add(1, Ordering::Relaxed);
        return None;
    }
    let key = run.seed.hash_one(("effect", value));
    key.is_multiple_of(u64::from(run.stride)).then_some(Id {
        key,
        batch: 0,
        attempt: 0,
    })
}

pub(super) fn id(value: &str) -> Option<Id> {
    let run = RUN.get()?;
    let key = key(value)?;
    let (batch, attempt) = measured(value).unwrap_or_default();
    let ordinal = if batch == 0 { key } else { u64::from(attempt) };
    ordinal.is_multiple_of(u64::from(run.stride)).then_some(Id {
        key,
        batch,
        attempt,
    })
}

pub(super) fn record(id: Id, stage: Stage, started: Instant, value: u64) {
    if let Some(run) = RUN.get() {
        run.push(Row {
            id,
            stage,
            started,
            value,
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identities_are_bounded_and_only_public_ordinals_are_correlated() {
        assert_eq!(measured("w000015-measured-707"), Some((15, 707)));
        for bad in [
            "w000123-warmup-0",
            "alice",
            "w000001-measured-30000",
            "w000001-measured-+1",
        ] {
            assert!(measured(bad).is_none());
        }
    }

    #[test]
    fn contention_and_overflow_never_wait_for_a_reader_or_erase_zero() {
        let run = Run::new(1, 1);
        let push = || {
            run.push(Row {
                id: Id {
                    key: 12,
                    batch: 1,
                    attempt: 9,
                },
                stage: Stage::Guest,
                started: run.origin,
                value: 0,
            })
        };
        let lock = run.entries.lock().unwrap();
        push();
        drop(lock);
        push();
        push();
        let mut bytes = vec![];
        run.export(&mut bytes).unwrap();
        assert_eq!(bytes, b"lsf.stages.v1\t1\t1\t1\t0\n12\t1\t9\tGuest\t0\t0\n");
    }
}
