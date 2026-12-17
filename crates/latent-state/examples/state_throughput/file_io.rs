//! Serial controls use the same file and record only the measured interval.
use super::{elapsed_nanos, storage, summarize, Observation, SAMPLES, WARMUP};
use latent_state::embedded::{StoreError, StoreFileActivity, StoreFileStatus};
use serde::Serialize;
use std::{io, time::Instant};

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct BackingFile {
    reads: u64,
    read_bytes: u64,
    writes: u64,
    written_bytes: u64,
    failed_operations: u64,
    failed_syncs: u64,
    syncs: u64,
    sync_nanos: u64,
    sync_latency: Option<SyncLatency>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct SyncLatency {
    #[serde(rename = "p50Nanos")]
    p50: u64,
    #[serde(rename = "p95Nanos")]
    p95: u64,
    #[serde(rename = "p99Nanos")]
    p99: u64,
}

pub(super) fn measure(
    status: &StoreFileStatus,
    durable: bool,
    mut step: impl FnMut() -> Result<(), StoreError>,
) -> io::Result<(Observation, BackingFile)> {
    for _ in 0..WARMUP {
        step().map_err(storage)?;
    }
    let initial = status.activity().map_err(storage)?;
    let mut before = initial;
    let mut elapsed = [0; SAMPLES];
    let mut syncs = Vec::new();
    for sample in &mut elapsed {
        let start = Instant::now();
        step().map_err(storage)?;
        *sample = elapsed_nanos(start)?;
        let after = status.activity().map_err(storage)?;
        if after.failed_operations != before.failed_operations
            || (durable && after.successful_syncs == before.successful_syncs)
        {
            return Err(io::Error::other(
                "backing I/O failure or missing commit sync",
            ));
        }
        // The per-file ring bounds the number collected on each of SAMPLES steps.
        syncs.extend(
            after
                .syncs_since(before.successful_syncs)
                .ok_or_else(|| io::Error::other("incomplete sync observations"))?,
        );
        before = after;
    }
    let total = sum(&elapsed)?;
    Ok((
        summarize(&mut elapsed, total),
        interval(&initial, &before, &mut syncs)?,
    ))
}

fn sum(values: &[u64]) -> io::Result<u64> {
    values
        .iter()
        .try_fold(0_u64, |total, sample| total.checked_add(*sample))
        .ok_or_else(|| io::Error::other("duration exceeds counter capacity"))
}

fn interval(
    first: &StoreFileActivity,
    last: &StoreFileActivity,
    syncs: &mut [u64],
) -> io::Result<BackingFile> {
    let count = last.successful_syncs - first.successful_syncs;
    let nanos = last.sync_nanos - first.sync_nanos;
    if first.saturated || last.saturated || count != syncs.len() as u64 || sum(syncs)? != nanos {
        return Err(io::Error::other("unreconciled file observations"));
    }
    let sync_latency = (!syncs.is_empty()).then(|| {
        let summary = summarize(syncs, nanos);
        SyncLatency {
            p50: summary.p50_nanos,
            p95: summary.p95_nanos,
            p99: summary.p99_nanos,
        }
    });
    Ok(BackingFile {
        reads: last.reads - first.reads,
        read_bytes: last.read_bytes - first.read_bytes,
        writes: last.writes - first.writes,
        written_bytes: last.written_bytes - first.written_bytes,
        failed_operations: last.failed_operations - first.failed_operations,
        failed_syncs: last.failed_syncs - first.failed_syncs,
        syncs: count,
        sync_nanos: nanos,
        sync_latency,
    })
}
