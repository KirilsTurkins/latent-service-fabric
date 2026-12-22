use super::*;
use std::fs::OpenOptions;

mod compaction;
mod format;
mod measurement;
mod reclamation;
mod writers;

#[test]
fn exhausted_backing_file_refuses_before_acceptance_and_keeps_preceding_commits() {
    check_backing_file_pressure(4 * 1024 * 1024, None);
}

#[test]
fn filesystem_full_or_over_quota_refuses_before_acceptance_and_requires_reopen() {
    for kind in [ErrorKind::StorageFull, ErrorKind::QuotaExceeded] {
        check_backing_file_pressure(32 * 1024 * 1024, Some(kind));
    }
}

fn check_backing_file_pressure(maximum: u64, failing_growth: Option<ErrorKind>) {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("capacity.redb");
    let (store, file_status) =
        EmbeddedStore::open_bounded_file(file(&path), StoreLimits::default(), maximum).unwrap();
    let value = vec![7; 256 * 1024];
    let history = key(Family::State, "fill/history");
    let mut previous = None;
    let mut last_commit = store.logical_capacity().unwrap();
    let mut refused = None;
    for sequence in 0_u32..64 {
        let data = key(Family::State, &format!("fill/{sequence:03}"));
        let next = sequence.to_le_bytes().to_vec();
        let batch = AtomicBatch {
            expectations: vec![ExpectedRow {
                key: history.clone(),
                value: previous.clone(),
            }],
            mutations: vec![
                RowMutation {
                    key: history.clone(),
                    value: Some(next.clone()),
                },
                RowMutation {
                    key: data.clone(),
                    value: Some(value.clone()),
                },
            ],
        };
        let mut accepted = false;
        if let Some(kind) = failing_growth.filter(|_| sequence == 1) {
            file_status.fail_next_growth(kind);
        }
        match store.apply_fenced(batch, || {
            accepted = true;
            Ok::<_, std::convert::Infallible>(())
        }) {
            Ok(()) => {
                previous = Some(next);
                last_commit = store.logical_capacity().unwrap();
            }
            Err(FencedStoreError::Store(StoreError::Capacity)) => {
                assert!(!accepted);
                refused = Some((sequence, data));
                break;
            }
            Err(error) => panic!("unexpected write failure: {error:?}"),
        }
    }
    let (sequence, data) = refused.expect("backing file growth was refused");
    assert!(sequence > 0);
    assert!(std::fs::metadata(&path).unwrap().len() <= maximum);
    assert!(matches!(store.snapshot(), Err(StoreError::Unavailable)));
    assert_eq!(store.logical_capacity(), Err(StoreError::Unavailable));
    drop(store);
    let (store, _) =
        EmbeddedStore::open_bounded_file(file(&path), StoreLimits::default(), maximum).unwrap();
    assert_eq!(store.logical_capacity().unwrap(), last_commit);
    let view = store.snapshot().unwrap();
    assert_eq!(view.get(&history).unwrap(), previous);
    assert_eq!(view.get(&data).unwrap(), None);
    assert_eq!(
        view.get(&key(Family::State, &format!("fill/{:03}", sequence - 1)))
            .unwrap(),
        Some(value),
    );
}

#[test]
fn promised_disposition_capacity_cannot_be_consumed_by_unrelated_writers() {
    use crate::reservation::{reservation_key, LogicalReservation};
    let dir = tempfile::tempdir().unwrap();
    let store = EmbeddedStore::open_file(
        file(&dir.path().join("reserved.redb")),
        StoreLimits {
            maximum_logical_bytes: 4096,
            ..StoreLimits::default()
        },
    )
    .unwrap();
    let reserved_key = reservation_key(b"admitted-command").unwrap();
    let reserved = LogicalReservation {
        generation: 1,
        bytes: 3000,
    }
    .encode()
    .unwrap();
    store
        .apply(AtomicBatch {
            expectations: vec![ExpectedRow {
                key: reserved_key.clone(),
                value: None,
            }],
            mutations: vec![RowMutation {
                key: reserved_key.clone(),
                value: Some(reserved.clone()),
            }],
        })
        .unwrap();
    let before = store.logical_capacity().unwrap();
    assert_eq!(
        before.charged_bytes,
        reserved_key.key.len() + 1 + reserved.len() + 3000
    );
    assert_eq!(before.value_bytes, reserved.len());
    let unrelated = AtomicBatch {
        expectations: vec![],
        mutations: vec![RowMutation {
            key: key(Family::State, "unrelated"),
            value: Some(vec![9; 2000]),
        }],
    };
    assert_eq!(store.apply(unrelated), Err(StoreError::Capacity));
    assert_eq!(store.logical_capacity().unwrap(), before);
    assert_eq!(
        store
            .snapshot()
            .unwrap()
            .get(&key(Family::State, "unrelated")),
        Ok(None)
    );
    store
        .apply(AtomicBatch {
            expectations: vec![ExpectedRow {
                key: reserved_key.clone(),
                value: Some(reserved),
            }],
            mutations: vec![
                RowMutation {
                    key: reserved_key.clone(),
                    value: None,
                },
                RowMutation {
                    key: key(Family::Result, "terminal-rejection"),
                    value: Some(vec![7; 2000]),
                },
            ],
        })
        .unwrap();
    assert_eq!(store.snapshot().unwrap().get(&reserved_key), Ok(None));
    let after = store.logical_capacity().unwrap();
    assert_eq!(after.rows, 1);
    assert_eq!(after.value_bytes, 2000);
    assert_eq!(after.charged_bytes, 2000 + 1 + b"terminal-rejection".len());
    assert_eq!(
        store
            .snapshot()
            .unwrap()
            .get(&key(Family::Result, "terminal-rejection"))
            .unwrap()
            .unwrap()
            .len(),
        2000
    );
}

#[test]
fn reservation_generations_fence_stale_release_and_capacity_survives_reopen() {
    use crate::reservation::{reservation_key, LogicalReservation};
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("reserved.redb");
    let reserved_key = reservation_key(b"command").unwrap();
    let first = LogicalReservation {
        generation: 1,
        bytes: 2000,
    }
    .encode()
    .unwrap();
    let next = LogicalReservation {
        generation: 2,
        bytes: 3000,
    }
    .encode()
    .unwrap();
    let limits = StoreLimits {
        maximum_logical_bytes: 4096,
        ..StoreLimits::default()
    };
    let store = EmbeddedStore::open_file(file(&path), limits).unwrap();
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: reserved_key.clone(),
                value: Some(first.clone()),
            }],
        })
        .unwrap();
    store
        .apply(AtomicBatch {
            expectations: vec![ExpectedRow {
                key: reserved_key.clone(),
                value: Some(first.clone()),
            }],
            mutations: vec![RowMutation {
                key: reserved_key.clone(),
                value: Some(next.clone()),
            }],
        })
        .unwrap();
    assert_eq!(
        store.apply(AtomicBatch {
            expectations: vec![ExpectedRow {
                key: reserved_key.clone(),
                value: Some(first)
            }],
            mutations: vec![RowMutation {
                key: reserved_key.clone(),
                value: None
            }]
        }),
        Err(StoreError::Conflict)
    );
    drop(store);
    let reopened = EmbeddedStore::open_file(file(&path), limits).unwrap();
    assert_eq!(
        reopened.snapshot().unwrap().get(&reserved_key),
        Ok(Some(next))
    );
    assert_eq!(
        reopened.apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: key(Family::Command, "other"),
                value: Some(vec![1; 2000])
            }]
        }),
        Err(StoreError::Capacity)
    );
}

#[test]
fn malformed_or_unsupported_reservations_never_publish_or_enable_readiness() {
    use crate::reservation::{reservation_key, LogicalReservation};
    let dir = tempfile::tempdir().unwrap();
    let store = EmbeddedStore::open_file(
        file(&dir.path().join("reserved.redb")),
        StoreLimits::default(),
    )
    .unwrap();
    let reserved_key = reservation_key(b"command").unwrap();
    let mut unsupported = LogicalReservation {
        generation: 1,
        bytes: 10,
    }
    .encode()
    .unwrap();
    unsupported[3] = 2;
    for (bytes, expected) in [
        (vec![0; 19], StoreError::Corrupt),
        (unsupported, StoreError::UnsupportedFormat),
        (vec![0; 20], StoreError::UnsupportedFormat),
    ] {
        assert_eq!(
            store.apply(AtomicBatch {
                expectations: vec![],
                mutations: vec![RowMutation {
                    key: reserved_key.clone(),
                    value: Some(bytes)
                }]
            }),
            Err(expected)
        );
        assert_eq!(store.snapshot().unwrap().get(&reserved_key), Ok(None));
    }
    assert_eq!(
        LogicalReservation {
            generation: 0,
            bytes: 10
        }
        .encode(),
        Err(StoreError::Invalid)
    );
    assert_eq!(reservation_key(b""), Err(StoreError::Invalid));
}

#[test]
fn aggregate_reservations_charge_once_and_orphan_accounted_markers_refuse_every_writer() {
    use crate::reservation::{
        reservation_key, LogicalReservation, QUOTA_BYTES, QUOTA_MAGIC, QUOTA_PREFIX,
    };
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("aggregate-reserved.redb");
    let limits = StoreLimits {
        maximum_logical_bytes: 10_000,
        ..StoreLimits::default()
    };
    let store = EmbeddedStore::open_file(file(&path), limits).unwrap();
    let marker_key = reservation_key(b"physical-command").unwrap();
    let marker = LogicalReservation {
        generation: 1,
        bytes: 8_000,
    }
    .encode_accounted()
    .unwrap();
    let mut key_bytes = QUOTA_PREFIX.to_vec();
    key_bytes.extend_from_slice(
        &crate::namespace::namespace_record_key(
            &latent_core::TenantId("tenant".into()),
            &latent_core::StateNamespaceId("aggregate".into()),
        )
        .unwrap(),
    );
    key_bytes.extend_from_slice(&1u64.to_le_bytes());
    let quota_key = RowKey {
        family: Family::Maintenance,
        key: key_bytes,
    };
    let mut quota = QUOTA_MAGIC.to_vec();
    for amount in [1u64, 8_000, 0, 0, 0, 8_000, 8_000] {
        quota.extend_from_slice(&amount.to_le_bytes());
    }
    quota.resize(QUOTA_BYTES, 0);
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![
                RowMutation {
                    key: marker_key.clone(),
                    value: Some(marker.clone()),
                },
                RowMutation {
                    key: quota_key.clone(),
                    value: Some(quota.clone()),
                },
            ],
        })
        .unwrap();
    assert_eq!(
        store.apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: key(Family::Command, "pressure"),
                value: Some(vec![0; 3_000])
            },]
        }),
        Err(StoreError::Capacity)
    );
    assert_eq!(
        store.apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: quota_key.clone(),
                value: None
            },]
        }),
        Err(StoreError::UnsupportedFormat)
    );
    drop(store);
    let store = EmbeddedStore::open_file(file(&path), limits).unwrap();
    assert_eq!(
        store.snapshot().unwrap().get(&marker_key).unwrap(),
        Some(marker)
    );
    assert_eq!(
        store.snapshot().unwrap().get(&quota_key).unwrap(),
        Some(quota)
    );
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![
                RowMutation {
                    key: marker_key,
                    value: None,
                },
                RowMutation {
                    key: quota_key,
                    value: None,
                },
            ],
        })
        .unwrap();
}

fn file(path: &std::path::Path) -> File {
    OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(path)
        .unwrap()
}
fn key(family: Family, id: &str) -> RowKey {
    RowKey {
        family,
        key: id.as_bytes().to_vec(),
    }
}
fn bundle(value: &str) -> AtomicBatch {
    AtomicBatch {
        expectations: vec![],
        mutations: [Family::State, Family::Command, Family::Outbox]
            .into_iter()
            .map(|family| RowMutation {
                key: key(family, "command-1"),
                value: Some(value.as_bytes().to_vec()),
            })
            .collect(),
    }
}

#[test]
fn outbox_observations_follow_publication_and_are_local_to_an_open_store() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("observation.redb");
    let open = || EmbeddedStore::open_file(file(&path), StoreLimits::default()).unwrap();
    let store = open();
    let empty = store.outbox_observation().unwrap();
    let change = |family, value| AtomicBatch {
        expectations: vec![],
        mutations: vec![RowMutation {
            key: key(family, "command-1"),
            value,
        }],
    };
    store.apply(change(Family::State, Some(vec![1]))).unwrap();
    assert!(store.outbox_observation().unwrap() == empty);
    assert_eq!(
        store.apply_fenced(bundle("aborted"), || {
            assert!(store.outbox_observation().is_none());
            Err("revoked")
        }),
        Err(FencedStoreError::Fence("revoked"))
    );
    assert!(store.outbox_observation().unwrap() == empty);
    store.apply(bundle("first")).unwrap();
    let inserted = store.outbox_observation().unwrap();
    assert!(inserted != empty);
    store.apply(bundle("other")).unwrap();
    let replaced = store.outbox_observation().unwrap();
    assert!(replaced != inserted);
    store.apply(change(Family::Outbox, None)).unwrap();
    assert!(store.outbox_observation().unwrap() != replaced);
    drop(store);
    assert!(open().outbox_observation().unwrap() != empty);
}

#[test]
fn final_acceptance_rejection_aborts_every_staged_family_before_flush() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("fenced.redb");
    let store = EmbeddedStore::open_file(file(&path), StoreLimits::default()).unwrap();
    let mut accepted = 0;
    assert_eq!(
        store.apply_fenced(bundle("must-not-persist"), || {
            accepted += 1;
            Err("revoked")
        }),
        Err(FencedStoreError::Fence("revoked"))
    );
    assert_eq!(accepted, 1);
    for family in [Family::State, Family::Command, Family::Outbox] {
        assert_eq!(
            store.snapshot().unwrap().get(&key(family, "command-1")),
            Ok(None)
        );
    }
    drop(store);
    let reopened = EmbeddedStore::open_file(file(&path), StoreLimits::default()).unwrap();
    assert_eq!(
        reopened
            .snapshot()
            .unwrap()
            .get(&key(Family::Command, "command-1")),
        Ok(None)
    );
    reopened
        .apply_fenced(bundle("accepted"), || Ok::<(), &str>(()))
        .unwrap();
    assert_eq!(
        reopened
            .snapshot()
            .unwrap()
            .get(&key(Family::Outbox, "command-1")),
        Ok(Some(b"accepted".to_vec()))
    );
}

#[test]
fn occ_and_capacity_failures_do_not_consume_final_commit_acceptance() {
    let dir = tempfile::tempdir().unwrap();
    let store = EmbeddedStore::open_file(
        file(&dir.path().join("fenced.redb")),
        StoreLimits {
            maximum_rows: 3,
            ..StoreLimits::default()
        },
    )
    .unwrap();
    store.apply(bundle("first")).unwrap();
    let calls = std::cell::Cell::new(0);
    let mut conflicting = bundle("second");
    conflicting.expectations.push(ExpectedRow {
        key: key(Family::Command, "command-1"),
        value: None,
    });
    assert_eq!(
        store.apply_fenced(conflicting, || {
            calls.set(calls.get() + 1);
            Ok::<(), &str>(())
        }),
        Err(FencedStoreError::Store(StoreError::Conflict))
    );
    let excessive = AtomicBatch {
        expectations: vec![],
        mutations: vec![RowMutation {
            key: key(Family::State, "extra"),
            value: Some(vec![1]),
        }],
    };
    assert_eq!(
        store.apply_fenced(excessive, || {
            calls.set(calls.get() + 1);
            Ok::<(), &str>(())
        }),
        Err(FencedStoreError::Store(StoreError::Capacity))
    );
    assert_eq!(calls.get(), 0);
    assert_eq!(
        store.snapshot().unwrap().get(&key(Family::State, "extra")),
        Ok(None)
    );
}

#[test]
fn coherent_prefix_pages_resume_exactly_and_refuse_unrepresentable_first_row() {
    let dir = tempfile::tempdir().unwrap();
    let store =
        EmbeddedStore::open_file(file(&dir.path().join("pages.redb")), StoreLimits::default())
            .unwrap();
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: ["aa", "ab", "ac", "b"]
                .into_iter()
                .map(|id| RowMutation {
                    key: key(Family::State, id),
                    value: Some(vec![1; 3]),
                })
                .collect(),
        })
        .unwrap();
    let view = store.snapshot().unwrap();
    let first = view.scan_after(Family::State, b"a", None, 1, 100).unwrap();
    assert_eq!(first.rows[0].0.key, b"aa");
    assert_eq!(first.resume.as_deref(), Some(b"aa".as_slice()));
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: key(Family::State, "ad"),
                value: Some(vec![2]),
            }],
        })
        .unwrap();
    let second = view
        .scan_after(Family::State, b"a", first.resume.as_deref(), 2, 100)
        .unwrap();
    assert_eq!(
        second
            .rows
            .iter()
            .map(|(key, _)| key.key.clone())
            .collect::<Vec<_>>(),
        vec![b"ab".to_vec(), b"ac".to_vec()]
    );
    assert_eq!(second.resume, None);
    assert_eq!(
        view.scan_after(Family::State, b"a", Some(b"b"), 1, 100),
        Err(StoreError::Invalid)
    );
    assert_eq!(
        view.scan_after(Family::State, b"a", None, 1, 5),
        Err(StoreError::Capacity)
    );
    assert!(view
        .scan_after(Family::State, b"z", None, 1, 5)
        .unwrap()
        .rows
        .is_empty());
}

#[test]
fn state_command_and_outbox_have_one_atomic_snapshot_and_reopen_identity() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("store.redb");
    let store = EmbeddedStore::open_file(file(&path), StoreLimits::default()).unwrap();
    let before = store.snapshot().unwrap();
    store.apply(bundle("committed")).unwrap();
    for family in [Family::State, Family::Command, Family::Outbox] {
        assert_eq!(before.get(&key(family, "command-1")), Ok(None));
    }
    let after = store.snapshot().unwrap();
    for family in [Family::State, Family::Command, Family::Outbox] {
        assert_eq!(
            after.get(&key(family, "command-1")),
            Ok(Some(b"committed".to_vec()))
        );
    }
    drop(before);
    drop(after);
    drop(store);
    let store = EmbeddedStore::open_file(file(&path), StoreLimits::default()).unwrap();
    assert_eq!(
        store
            .snapshot()
            .unwrap()
            .get(&key(Family::Command, "command-1")),
        Ok(Some(b"committed".to_vec()))
    );
}

#[test]
fn conflicting_and_over_budget_batches_abort_all_families() {
    let dir = tempfile::tempdir().unwrap();
    let limits = StoreLimits {
        maximum_rows: 3,
        ..StoreLimits::default()
    };
    let store = EmbeddedStore::open_file(file(&dir.path().join("store.redb")), limits).unwrap();
    store.apply(bundle("first")).unwrap();
    let mut wrong = bundle("wrong");
    wrong.expectations.push(ExpectedRow {
        key: key(Family::State, "command-1"),
        value: Some(b"stale".to_vec()),
    });
    assert_eq!(store.apply(wrong), Err(StoreError::Conflict));
    let mut over = bundle("wrong");
    over.mutations.push(RowMutation {
        key: key(Family::Inbox, "receipt"),
        value: Some(vec![1]),
    });
    assert_eq!(store.apply(over), Err(StoreError::Capacity));
    let snapshot = store.snapshot().unwrap();
    for family in [Family::State, Family::Command, Family::Outbox] {
        assert_eq!(
            snapshot.get(&key(family, "command-1")),
            Ok(Some(b"first".to_vec()))
        );
    }
    assert_eq!(snapshot.get(&key(Family::Inbox, "receipt")), Ok(None));
}

#[test]
fn typed_read_honors_the_smaller_of_codec_and_engine_limits() {
    let dir = tempfile::tempdir().unwrap();
    let store = EmbeddedStore::open_file(
        file(&dir.path().join("typed-read.redb")),
        StoreLimits {
            maximum_value_bytes: 128,
            ..StoreLimits::default()
        },
    )
    .unwrap();
    let row = key(Family::State, "typed");
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: row.clone(),
                value: Some(vec![7; 16]),
            }],
        })
        .unwrap();
    let view = store.snapshot().unwrap();
    assert_eq!(view.get_typed_bounded(&row, 2048), Ok(Some(vec![7; 16])));
    assert_eq!(view.get_typed_bounded(&row, 15), Err(StoreError::Corrupt));
    assert_eq!(view.get_typed_bounded(&row, 0), Err(StoreError::Invalid));
}

#[test]
fn read_views_duplicates_and_prefix_scan_are_bounded() {
    let dir = tempfile::tempdir().unwrap();
    let limits = StoreLimits {
        maximum_read_views: 1,
        ..StoreLimits::default()
    };
    let store = EmbeddedStore::open_file(file(&dir.path().join("store.redb")), limits).unwrap();
    let view = store.snapshot().unwrap();
    assert!(matches!(store.snapshot(), Err(StoreError::Capacity)));
    assert_eq!(store.live_views(), 1);
    drop(view);
    assert_eq!(store.live_views(), 0);
    let mut duplicate = bundle("x");
    duplicate.mutations.push(duplicate.mutations[0].clone());
    assert_eq!(store.apply(duplicate), Err(StoreError::Invalid));
    store.apply(bundle("x")).unwrap();
    let view = store.snapshot().unwrap();
    assert_eq!(
        view.scan(Family::State, b"command", 1, 1024).unwrap().len(),
        1
    );
    assert!(view
        .scan(Family::State, b"other", 1, 1024)
        .unwrap()
        .is_empty());
    assert_eq!(
        view.scan(Family::State, b"", 257, 1024),
        Err(StoreError::Invalid)
    );
}

#[test]
fn corrupt_bytes_and_concurrent_process_ownership_never_reset_the_store() {
    use std::io::Write;
    let dir = tempfile::tempdir().unwrap();
    let bad = dir.path().join("bad.redb");
    file(&bad).write_all(b"existing corrupt record").unwrap();
    assert!(matches!(
        EmbeddedStore::open_file(file(&bad), StoreLimits::default()),
        Err(StoreError::Corrupt)
    ));
    assert_eq!(std::fs::read(&bad).unwrap(), b"existing corrupt record");
    let path = dir.path().join("store.redb");
    let store = EmbeddedStore::open_file(file(&path), StoreLimits::default()).unwrap();
    assert!(EmbeddedStore::open_file(file(&path), StoreLimits::default()).is_err());
    store.apply(bundle("still-owned")).unwrap();
}

#[test]
fn closed_store_backup_compaction_and_independent_writer_rows_preserve_receipts() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("store.redb");
    let mut store = EmbeddedStore::open_file(file(&path), StoreLimits::default()).unwrap();
    store.apply(bundle("first")).unwrap();
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: key(Family::State, "independent"),
                value: Some(b"second".to_vec()),
            }],
        })
        .unwrap();
    let view = store.snapshot().unwrap();
    assert_eq!(store.compact(), Err(StoreError::Capacity));
    drop(view);
    store.compact().unwrap();
    drop(store);
    let backup = dir.path().join("backup.redb");
    std::fs::copy(&path, &backup).unwrap();
    let restored = EmbeddedStore::open_file(file(&backup), StoreLimits::default()).unwrap();
    assert_eq!(
        restored
            .snapshot()
            .unwrap()
            .get(&key(Family::Command, "command-1")),
        Ok(Some(b"first".to_vec()))
    );
    assert_eq!(
        restored
            .snapshot()
            .unwrap()
            .get(&key(Family::State, "independent")),
        Ok(Some(b"second".to_vec()))
    );
}

// Invoked only as a bounded owned child by the test below. This is a test-only
// barrier at the physical transaction boundary, not a production failpoint.
#[test]
fn owned_commit_child() {
    let Ok(root) = std::env::var("LATENT_STORE_CHILD_ROOT") else {
        return;
    };
    let after = std::env::var("LATENT_STORE_CHILD_AFTER").unwrap() == "true";
    let store = EmbeddedStore::open_file(
        file(&std::path::Path::new(&root).join("store.redb")),
        StoreLimits::default(),
    )
    .unwrap();
    store
        .apply_with_checkpoint(bundle("durable"), |committed| {
            if committed == after {
                use std::io::Write;
                println!("STORE_COMMIT_READY");
                std::io::stdout().flush().unwrap();
                std::thread::park_timeout(Duration::from_secs(30));
            }
        })
        .unwrap();
}

#[tokio::test]
async fn owned_process_termination_before_and_after_commit_recovers_all_or_none() {
    use latent_test_process::process::{OwnedProcess, ProcessLimits};
    use std::process::Command;
    for after in [false, true] {
        let dir = tempfile::tempdir().unwrap();
        let mut command = Command::new(std::env::current_exe().unwrap());
        command
            .args([
                "--exact",
                "embedded::tests::owned_commit_child",
                "--nocapture",
            ])
            .env("LATENT_STORE_CHILD_ROOT", dir.path())
            .env("LATENT_STORE_CHILD_AFTER", after.to_string());
        let child = OwnedProcess::spawn(command, ProcessLimits::default()).unwrap();
        let deadline = Instant::now() + Duration::from_secs(4);
        loop {
            let stdout = child.stdout_snapshot().unwrap();
            if stdout
                .windows(b"STORE_COMMIT_READY".len())
                .any(|v| v == b"STORE_COMMIT_READY")
            {
                break;
            }
            assert!(
                Instant::now() < deadline,
                "owned child did not reach commit barrier"
            );
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        let retired = child.terminate().await.unwrap();
        assert!(!retired.status.success());
        let store =
            EmbeddedStore::open_file(file(&dir.path().join("store.redb")), StoreLimits::default())
                .unwrap();
        let view = store.snapshot().unwrap();
        for family in [Family::State, Family::Command, Family::Outbox] {
            assert_eq!(
                view.get(&key(family, "command-1")),
                Ok(after.then(|| b"durable".to_vec()))
            );
        }
    }
}
