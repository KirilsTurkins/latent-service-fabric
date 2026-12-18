use super::*;
use crate::atomic::record::result_row_key;

mod clocks;
mod compaction;
mod linked_dispatch;
#[cfg(target_os = "linux")]
mod mixed;
mod ownership;
mod review;

fn observation(now: u64, elapsed: u64) -> MaintenanceClock {
    MaintenanceClock {
        time: time(now),
        boot: [7; 32],
        monotonic_millis: elapsed,
    }
}
fn maintenance(record: Option<&CommandRecord>) -> Result<(), AtomicError> {
    permission(CommandAccess::Replay, record)
}
fn completed(store: &EmbeddedStore, effects: &EffectAuthorityOwner, key: &str) -> CommandRecord {
    let mut request = input(key);
    request.inbox = Some(InboxIdentity {
        provider: "events".into(),
        binding: "inbox".into(),
        message: key.into(),
        payload_digest: Identity::derive(b"test-input", &[key.as_bytes()]),
    });
    let owner = claim(store, request);
    let view = store.snapshot().unwrap();
    confirm(
        CompleteEnvelope::success(
            &view,
            owner,
            None,
            vec![intent()],
            value(&[42; 512]),
            effects,
            time(101),
        )
        .unwrap(),
        store,
        effects,
    )
}
fn result_bytes(store: &EmbeddedStore, record: &CommandRecord) -> Vec<u8> {
    store
        .snapshot()
        .unwrap()
        .get(&result_row_key(record.id, record.attempt))
        .unwrap()
        .unwrap()
}

#[test]
fn paused_namespace_history_and_restore_hold_expiry_without_progress_or_body_changes() {
    for changed in 0..3 {
        let (_dir, store, effects) = setup();
        let record = completed(&store, &effects, "paused-linked-expiry");
        let owner = ResultMaintenanceOwner::default();
        let progress = owner
            .anchor(&store, None, observation(1000, 0), maintenance)
            .unwrap();
        let view = store.snapshot().unwrap();
        let body = result_bytes(&store, &record);
        let namespace = latent_state::namespace::NamespaceRecord::decode(
            &view.get(&namespace_key()).unwrap().unwrap(),
        )
        .unwrap();
        let mutation = match changed {
            0 => {
                let mut namespace = namespace.clone();
                namespace.status = latent_state::namespace::NamespaceStatus::Quiescing;
                RowMutation {
                    key: namespace_key(),
                    value: Some(namespace.encode().unwrap()),
                }
            }
            1 => {
                let mut history =
                    latent_state::namespace::history::NamespaceHistory::initial(&namespace);
                history.status =
                    latent_state::namespace::history::HistoryStatus::ReconciliationRequired;
                RowMutation {
                    key: latent_state::namespace::history::history_key(
                        &namespace.tenant,
                        &namespace.id,
                        namespace.version.incarnation,
                    )
                    .unwrap(),
                    value: Some(history.encode().unwrap()),
                }
            }
            _ => latent_state::recovery::RecoveryGuard::staging([1; 32], [2; 32], [3; 32])
                .unwrap()
                .prepare_staging()
                .unwrap()
                .mutations
                .remove(0),
        };
        store
            .apply(AtomicBatch {
                expectations: vec![],
                mutations: vec![mutation],
            })
            .unwrap();
        assert_eq!(
            owner.step(&store, observation(1100, 100), maintenance),
            Err(AtomicError::Unavailable)
        );
        assert_eq!(result_bytes(&store, &record), body);
        assert_eq!(
            MaintenanceProgress::decode(
                &store
                    .snapshot()
                    .unwrap()
                    .get(&MaintenanceProgress::key())
                    .unwrap()
                    .unwrap(),
            )
            .unwrap(),
            progress
        );
    }
}

#[test]
fn response_expiry_preserves_uncertain_effect_inbox_source_and_original_key_after_reopen() {
    let (dir, mut store, effects) = setup();
    let record = completed(&store, &effects, "linked-expiry");
    let old = store.snapshot().unwrap();
    let effect_key =
        latent_effects::dispatch_store::effect_row_key(&record.effects[0].hex()).unwrap();
    let payload_key =
        latent_effects::dispatch_store::effect_payload_key(&record.effects[0].hex()).unwrap();
    let inbox_key = record.inbox.as_ref().unwrap().row_key(&record.key).unwrap();
    let linked = [effect_key, payload_key, inbox_key, namespace_key()];
    let before: Vec<_> = linked.iter().map(|key| old.get(key).unwrap()).collect();
    let old_body = old
        .get(&result_row_key(record.id, record.attempt))
        .unwrap()
        .unwrap();
    let owner = ResultMaintenanceOwner::default();
    owner
        .anchor(&store, None, observation(1000, 0), maintenance)
        .unwrap();
    let progress = owner
        .step(&store, observation(1100, 100), maintenance)
        .unwrap();
    assert_eq!((progress.visited, progress.retired), (1, 1));
    let marker = result_bytes(&store, &record);
    assert!(marker.starts_with(b"LCE\0\x01"));
    assert_eq!(
        progress.reclaimed_bytes,
        (old_body.len() - marker.len()) as u64
    );
    assert_eq!(
        old.get(&result_row_key(record.id, record.attempt)).unwrap(),
        Some(old_body)
    );
    assert_eq!(
        store.compact(),
        Err(latent_state::embedded::StoreError::Capacity)
    );
    let current = store.snapshot().unwrap();
    for (key, bytes) in linked.iter().zip(before) {
        assert_eq!(current.get(key).unwrap(), bytes);
    }
    let (protected, response) = inspect(&current, &record.key, time(1100), permission).unwrap();
    assert!(response.is_none());
    assert_eq!(protected.source, record.source);
    assert_eq!(protected.fingerprint, record.fingerprint);
    assert_eq!(protected.result_policy, record.result_policy);
    assert_eq!(protected.effects, record.effects);
    assert_eq!(protected.identity_expires, record.identity_expires);
    drop(current);
    drop(old);
    drop(store);
    let reopened = open(&dir.path().join("state.redb"));
    let view = reopened.snapshot().unwrap();
    validate_view(&view, foreign_codec).unwrap();
    let mut redelivery = input("linked-expiry");
    redelivery.inbox = record.inbox.clone();
    assert!(matches!(
        PreparedAdmission::prepare(&view, redelivery, time(2200), permission),
        Ok(AdmissionDecision::Existing(_))
    ));
    let mut changed = input("linked-expiry");
    changed.inbox = record.inbox;
    changed.fingerprint.input = value(b"changed");
    assert!(matches!(
        PreparedAdmission::prepare(&view, changed, time(2200), permission),
        Err(AtomicError::Conflict)
    ));
}

#[test]
fn result_expiry_works_when_engine_value_limit_is_below_codec_limit() {
    let dir = tempfile::tempdir().unwrap();
    let file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(dir.path().join("state.redb"))
        .unwrap();
    let store = EmbeddedStore::open_file(
        file,
        StoreLimits {
            maximum_key_bytes: 4096,
            maximum_value_bytes: 64 * 1024,
            maximum_batch_rows: 1024,
            ..StoreLimits::default()
        },
    )
    .unwrap();
    let effects = seed(&store);
    let record = completed(&store, &effects, "small-engine-result-expiry");
    let owner = ResultMaintenanceOwner::default();
    owner
        .anchor(&store, None, observation(1000, 0), maintenance)
        .unwrap();
    let progress = owner
        .step(&store, observation(1100, 100), maintenance)
        .unwrap();
    assert_eq!((progress.visited, progress.retired), (1, 1));
    assert!(result_bytes(&store, &record).starts_with(b"LCE\0\x01"));
}

#[test]
fn oversized_result_refuses_expiry_without_advancing_maintenance_or_replacing_the_row() {
    let (_dir, store, effects) = setup();
    let record = completed(&store, &effects, "oversized-result");
    let owner = ResultMaintenanceOwner::default();
    let initial = owner
        .anchor(&store, None, observation(1000, 0), maintenance)
        .unwrap();
    let key = result_row_key(record.id, record.attempt);
    let oversized = vec![0_u8; crate::atomic::codec::RESULT_BYTES + 1];
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: key.clone(),
                value: Some(oversized.clone()),
            }],
        })
        .unwrap();
    assert_eq!(
        owner.step(&store, observation(1100, 100), maintenance),
        Err(AtomicError::Corrupt)
    );
    let view = store.snapshot().unwrap();
    assert_eq!(view.get(&key).unwrap(), Some(oversized));
    let progress = view.get(&MaintenanceProgress::key()).unwrap().unwrap();
    assert_eq!(MaintenanceProgress::decode(&progress).unwrap(), initial);
}

#[test]
fn current_policy_revocation_at_retention_fence_keeps_body_and_progress_unchanged() {
    let (_dir, store, effects) = setup();
    let record = completed(&store, &effects, "revoke-maintenance");
    let owner = ResultMaintenanceOwner::default();
    let initial = owner
        .anchor(&store, None, observation(1000, 0), maintenance)
        .unwrap();
    let body = result_bytes(&store, &record);
    let mut calls = 0;
    assert_eq!(
        owner.step(&store, observation(1100, 100), |record| {
            calls += 1;
            if calls == 3 {
                Err(AtomicError::PermissionDenied)
            } else {
                maintenance(record)
            }
        }),
        Err(AtomicError::PermissionDenied)
    );
    assert_eq!(calls, 3);
    assert_eq!(result_bytes(&store, &record), body);
    let checkpoint = store
        .snapshot()
        .unwrap()
        .get(&MaintenanceProgress::key())
        .unwrap()
        .unwrap();
    assert_eq!(MaintenanceProgress::decode(&checkpoint).unwrap(), initial);
}

#[test]
fn corrupt_missing_payload_dependency_refuses_reclamation_without_advancing_progress() {
    let (_dir, store, effects) = setup();
    let record = completed(&store, &effects, "missing-link");
    let owner = ResultMaintenanceOwner::default();
    let initial = owner
        .anchor(&store, None, observation(1000, 0), maintenance)
        .unwrap();
    let body = result_bytes(&store, &record);
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: latent_effects::dispatch_store::effect_payload_key(&record.effects[0].hex())
                    .unwrap(),
                value: None,
            }],
        })
        .unwrap();
    assert_eq!(
        owner.step(&store, observation(1100, 100), maintenance),
        Err(AtomicError::Corrupt)
    );
    assert_eq!(result_bytes(&store, &record), body);
    let checkpoint = store
        .snapshot()
        .unwrap()
        .get(&MaintenanceProgress::key())
        .unwrap()
        .unwrap();
    assert_eq!(MaintenanceProgress::decode(&checkpoint).unwrap(), initial);
}
