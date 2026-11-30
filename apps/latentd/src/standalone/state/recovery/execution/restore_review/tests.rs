//! Real embedded-store review transitions; these are not signed-node receipts.
use super::*;
use latent_state::{
    embedded::FencedStoreError,
    namespace::compatibility::{RetainedCount, RetainedFormat, RetainedKind},
};
use std::cell::Cell;

mod fixture;
use fixture::Fixture;

const REVIEW: [u8; 32] = [4; 32];

#[test]
fn first_review_and_replay_keep_original_identity_and_never_resume_the_namespace() {
    let fixture = Fixture::new();
    let initial = fixture.guard();
    assert_eq!(
        status(&initial)["acceptedReviewDigest"],
        serde_json::Value::Null
    );
    let checked = Cell::new(0);
    let prepared = fixture
        .prepare(&RetainedInventory::default(), || {
            checked.set(checked.get() + 1);
            Ok(())
        })
        .unwrap();
    assert_eq!(prepared.batch.mutations.len(), 1);
    let first = prepared.report;
    assert_eq!(
        first,
        serde_json::json!({
            "action": "review",
            "restoreOperationDigest": digest([1; 32]),
            "snapshotDigest": fixture.snapshot,
            "windowDigest": fixture.window,
            "reviewDigest": digest(REVIEW),
            "replay": false,
        })
    );
    fixture.store.apply(prepared.batch).unwrap();
    assert_eq!(checked.get(), 1);
    let accepted = fixture.guard();
    assert_eq!(accepted.status(), RecoveryStatus::ReviewAccepted);
    assert_eq!(accepted.operation_digest(), initial.operation_digest());
    assert_eq!(accepted.snapshot_digest(), initial.snapshot_digest());
    assert_eq!(accepted.window_digest(), initial.window_digest());
    assert_eq!(accepted.review_digest(), REVIEW);
    assert_eq!(status(&accepted)["acceptedReviewDigest"], digest(REVIEW));

    let replay = fixture
        .prepare(&RetainedInventory::default(), || {
            checked.set(checked.get() + 1);
            Ok(())
        })
        .unwrap();
    assert_eq!(checked.get(), 2);
    assert!(replay.batch.mutations.is_empty());
    let mut expected = first;
    expected["replay"] = true.into();
    assert_eq!(replay.report, expected);
    let view = fixture.store.snapshot().unwrap();
    for key in [&fixture.namespace_key, &fixture.history_key, &guard_key()] {
        assert!(replay
            .batch
            .expectations
            .iter()
            .any(|row| &row.key == key && row.value == view.get(key).unwrap()));
    }
    let observed = fixture.observed(&view);
    assert_eq!(observed.namespace.status, NamespaceStatus::Quiescing);
    assert_eq!(
        observed.history.status,
        HistoryStatus::ReconciliationRequired
    );
    assert_eq!(observed.view_token().unwrap(), fixture.expected_view);
    assert!(matches!(
        latent_state::recovery::require_namespace_ready(
            &view,
            &observed.namespace.tenant,
            &observed.namespace.id,
            observed.namespace.version.incarnation,
        ),
        Err(StoreError::Unavailable)
    ));
    drop(view);
    let fenced = Cell::new(false);
    fixture
        .store
        .apply_fenced(replay.batch, || {
            fenced.set(true);
            Ok::<_, StoreError>(())
        })
        .unwrap();
    assert!(fenced.get());
    assert_eq!(fixture.guard(), accepted);
}

#[test]
fn initial_and_replayed_reviews_reject_wrong_view_snapshot_window_and_malformed_digests() {
    for replay in [false, true] {
        let fixture = Fixture::new();
        if replay {
            fixture.accept();
        }
        let original = fixture.guard();
        let view = fixture.store.snapshot().unwrap();
        let observed = fixture.observed(&view);
        let foreign = digest([9; 32]);
        let mut stale_view = fixture.expected_view.clone();
        stale_view[43] ^= 1;
        for input in [
            ReviewInput {
                expected_view: &[],
                ..fixture.input()
            },
            ReviewInput {
                expected_view: &stale_view,
                ..fixture.input()
            },
            ReviewInput {
                snapshot: &foreign,
                ..fixture.input()
            },
            ReviewInput {
                acknowledged_window: &foreign,
                ..fixture.input()
            },
            ReviewInput {
                snapshot: "sha256:00",
                ..fixture.input()
            },
            ReviewInput {
                acknowledged_window: "sha256:00",
                ..fixture.input()
            },
        ] {
            let checked = Cell::new(false);
            assert!(prepare_selected(
                &view,
                &observed,
                &RetainedInventory::default(),
                input,
                || {
                    checked.set(true);
                    Ok(())
                },
            )
            .is_err());
            assert!(!checked.get());
        }
        drop(view);
        assert_eq!(fixture.guard(), original);
    }
}

#[test]
fn both_review_paths_require_drained_work_and_current_authority() {
    let mut unresolved = RetainedInventory::default();
    unresolved
        .observe(
            RetainedFormat {
                kind: RetainedKind::EffectEnvelope,
                identity: "pending-effect-v1".into(),
            },
            RetainedCount {
                rows: 1,
                bytes: 1,
                unresolved: 1,
            },
        )
        .unwrap();
    for replay in [false, true] {
        let fixture = Fixture::new();
        if replay {
            fixture.accept();
        }
        let original = fixture.guard();
        assert!(matches!(
            fixture.prepare(&unresolved, || Ok(())),
            Err(StoreError::Unavailable)
        ));
        let checked = Cell::new(false);
        assert!(matches!(
            fixture.prepare(&RetainedInventory::default(), || {
                checked.set(true);
                Err(StoreError::SnapshotExpired)
            }),
            Err(StoreError::SnapshotExpired)
        ));
        assert!(checked.get());
        assert_eq!(fixture.guard(), original);
    }
}

#[test]
fn replay_cannot_replace_the_original_review_or_bypass_the_final_authority_fence() {
    let fixture = Fixture::new();
    fixture.accept();
    let original = fixture.guard();
    let view = fixture.store.snapshot().unwrap();
    let observed = fixture.observed(&view);
    assert!(matches!(
        prepare_selected(
            &view,
            &observed,
            &RetainedInventory::default(),
            ReviewInput {
                review: [9; 32],
                ..fixture.input()
            },
            || Ok(()),
        ),
        Err(StoreError::Conflict)
    ));
    drop(view);
    let prepared = fixture
        .prepare(&RetainedInventory::default(), || Ok(()))
        .unwrap();
    assert!(matches!(
        fixture
            .store
            .apply_fenced(prepared.batch, || Err(StoreError::Unavailable)),
        Err(FencedStoreError::Fence(StoreError::Unavailable))
    ));
    assert_eq!(fixture.guard(), original);
}

#[test]
fn initial_and_replayed_review_batches_conflict_when_any_reviewed_row_changes() {
    for replay in [false, true] {
        for row in ["namespace", "history", "guard"] {
            let fixture = Fixture::new();
            if replay {
                fixture.accept();
            }
            let prepared = fixture
                .prepare(&RetainedInventory::default(), || Ok(()))
                .unwrap();
            let view = fixture.store.snapshot().unwrap();
            let mut observed = fixture.observed(&view);
            drop(view);
            let (key, bytes) = match row {
                "namespace" => {
                    observed.namespace.version.generation += 1;
                    (
                        fixture.namespace_key.clone(),
                        observed.namespace.encode().unwrap(),
                    )
                }
                "history" => {
                    observed.history.epochs.recovery += 1;
                    (
                        fixture.history_key.clone(),
                        observed.history.encode().unwrap(),
                    )
                }
                "guard" => (
                    guard_key(),
                    RecoveryGuard::staging([9; 32], [2; 32], [3; 32])
                        .unwrap()
                        .encode()
                        .unwrap(),
                ),
                _ => unreachable!(),
            };
            fixture.replace(key.clone(), Some(bytes.clone()));
            assert!(matches!(
                fixture.store.apply(prepared.batch),
                Err(StoreError::Conflict)
            ));
            assert_eq!(
                fixture.store.snapshot().unwrap().get(&key).unwrap(),
                Some(bytes)
            );
        }
    }
}

#[test]
fn stale_observations_cannot_approve_replacement_rows_with_the_same_view_token() {
    for replay in [false, true] {
        for row in ["namespace", "history", "guard"] {
            let fixture = Fixture::new();
            if replay {
                fixture.accept();
            }
            let view = fixture.store.snapshot().unwrap();
            let observed = fixture.observed(&view);
            drop(view);
            let (key, bytes) = match row {
                "namespace" => {
                    let mut namespace = observed.namespace.clone();
                    namespace.pins.retained_results += 1;
                    (
                        fixture.namespace_key.clone(),
                        namespace.encode().unwrap(),
                    )
                }
                "history" => {
                    let mut history = observed.history.clone();
                    history.status = HistoryStatus::Ready;
                    (fixture.history_key.clone(), history.encode().unwrap())
                }
                "guard" => (
                    guard_key(),
                    RecoveryGuard::staging([9; 32], [2; 32], [3; 32])
                        .unwrap()
                        .encode()
                        .unwrap(),
                ),
                _ => unreachable!(),
            };
            fixture.replace(key, Some(bytes));
            let current = fixture.store.snapshot().unwrap();
            assert!(matches!(
                prepare_selected(
                    &current,
                    &observed,
                    &RetainedInventory::default(),
                    fixture.input(),
                    || Ok(()),
                ),
                Err(StoreError::Conflict)
            ));
        }
    }
}

#[test]
fn absent_incomplete_or_unpaused_restore_never_becomes_an_accepted_review() {
    for case in ["absent", "staging", "active", "ready"] {
        let fixture = Fixture::new();
        let view = fixture.store.snapshot().unwrap();
        let mut observed = fixture.observed(&view);
        drop(view);
        match case {
            "absent" => fixture.replace(guard_key(), None),
            "staging" => fixture.replace(
                guard_key(),
                Some(
                    RecoveryGuard::staging([1; 32], [2; 32], [3; 32])
                        .unwrap()
                        .encode()
                        .unwrap(),
                ),
            ),
            "active" => {
                observed.namespace.status = NamespaceStatus::Active;
                fixture.replace(
                    fixture.namespace_key.clone(),
                    Some(observed.namespace.encode().unwrap()),
                );
            }
            "ready" => {
                observed.history.status = HistoryStatus::Ready;
                fixture.replace(
                    fixture.history_key.clone(),
                    Some(observed.history.encode().unwrap()),
                );
            }
            _ => unreachable!(),
        }
        assert!(fixture
            .prepare(&RetainedInventory::default(), || Ok(()))
            .is_err());
    }
}
