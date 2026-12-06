//! Exercise the real backing-file cap without filling the host filesystem.
use super::{elapsed_nanos, storage};
use latent_state::embedded::{
    AtomicBatch, EmbeddedStore, ExpectedRow, Family, FencedStoreError, RowKey, RowMutation,
    StoreError, StoreLimits,
};
use serde::Serialize;
use std::{fs::OpenOptions, io, path::Path, time::Instant};

const FILE_LIMIT: u64 = 4 * 1024 * 1024;
const FILL_BYTES: usize = 256 * 1024;
const MAX_ATTEMPTS: u32 = 64;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct DiskPressure {
    file_limit_bytes: u64,
    bytes_per_fill: usize,
    file_bytes_at_refusal: u64,
    committed_before_refusal: u32,
    refusal_after_acceptance: bool,
    storage_error: String,
    refusal_nanos: u64,
    reopen_and_verify_nanos: u64,
    recovered_commits: u32,
}

pub(super) fn measure(path: &Path) -> io::Result<DiskPressure> {
    let (store, status) = open(path, true)?;
    let fill = vec![0x5c; FILL_BYTES];
    let ledger = state_key(b"pressure/ledger".to_vec());
    let mut previous = None;
    for sequence in 0..MAX_ATTEMPTS {
        let marker = sequence + 1;
        let next = marker.to_le_bytes().to_vec();
        let data = fill_key(sequence);
        let batch = AtomicBatch {
            expectations: vec![
                ExpectedRow {
                    key: ledger.clone(),
                    value: previous.clone(),
                },
                ExpectedRow {
                    key: data.clone(),
                    value: None,
                },
            ],
            mutations: vec![
                RowMutation {
                    key: ledger.clone(),
                    value: Some(next.clone()),
                },
                RowMutation {
                    key: data.clone(),
                    value: Some(fill.clone()),
                },
            ],
        };
        let began = Instant::now();
        let mut accepted = false;
        match store.apply_fenced(batch, || {
            accepted = true;
            Ok::<(), std::convert::Infallible>(())
        }) {
            Ok(()) => previous = Some(next),
            Err(FencedStoreError::Store(
                error @ (StoreError::Capacity
                | StoreError::Unavailable
                | StoreError::CommitUncertain),
            )) => {
                let refusal_nanos = elapsed_nanos(began)?;
                let file_bytes_at_refusal = std::fs::metadata(path)?.len();
                if sequence == 0
                    || file_bytes_at_refusal > FILE_LIMIT
                    || accepted != (error == StoreError::CommitUncertain)
                {
                    return Err(io::Error::other("unexpected bounded-file pressure"));
                }
                drop(store);
                if !status.close_observed() || status.close_failed() {
                    return Err(io::Error::other("bounded file did not close cleanly"));
                }
                let began = Instant::now();
                let (reopened, _) = open(path, false)?;
                let view = reopened.snapshot().map_err(storage)?;
                let observed = view.get(&ledger).map_err(storage)?;
                let newest = view.get(&data).map_err(storage)?;
                let recovered_commits = if accepted
                    && error == StoreError::CommitUncertain
                    && observed.as_deref() == Some(next.as_slice())
                    && newest.as_deref() == Some(fill.as_slice())
                {
                    marker
                } else if observed == previous && newest.is_none() {
                    sequence
                } else {
                    return Err(io::Error::other("pressure damaged an atomic batch"));
                };
                for committed in 0..sequence {
                    if view.get(&fill_key(committed)).map_err(storage)?.as_deref()
                        != Some(fill.as_slice())
                    {
                        return Err(io::Error::other(
                            "pressure damaged preceding committed data",
                        ));
                    }
                }
                return Ok(DiskPressure {
                    file_limit_bytes: FILE_LIMIT,
                    bytes_per_fill: FILL_BYTES,
                    file_bytes_at_refusal,
                    committed_before_refusal: sequence,
                    refusal_after_acceptance: accepted,
                    storage_error: format!("{error:?}"),
                    refusal_nanos,
                    reopen_and_verify_nanos: elapsed_nanos(began)?,
                    recovered_commits,
                });
            }
            Err(error) => return Err(io::Error::other(format!("pressure write: {error:?}"))),
        }
    }
    Err(io::Error::other(
        "bounded file never refused physical growth",
    ))
}

fn open(
    path: &Path,
    fresh: bool,
) -> io::Result<(EmbeddedStore, latent_state::embedded::StoreFileStatus)> {
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(fresh)
        .open(path)?;
    EmbeddedStore::open_bounded_file(file, StoreLimits::default(), FILE_LIMIT).map_err(storage)
}

fn state_key(key: Vec<u8>) -> RowKey {
    RowKey {
        family: Family::State,
        key,
    }
}

fn fill_key(sequence: u32) -> RowKey {
    state_key(format!("pressure/rows/{sequence:03}").into_bytes())
}
