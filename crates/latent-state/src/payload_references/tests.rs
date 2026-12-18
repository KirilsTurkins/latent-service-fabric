use super::*;
use crate::embedded::{EmbeddedStore, FencedStoreError, StoreLimits};
fn store(root: &std::path::Path, fresh: bool) -> EmbeddedStore {
    let file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(fresh)
        .open(root.join("payload-references.redb"))
        .unwrap();
    EmbeddedStore::open_file(
        file,
        StoreLimits {
            cache_bytes: 1024 * 1024,
            ..StoreLimits::default()
        },
    )
    .unwrap()
}
fn reference(kind: PayloadOwnerKind, identity: u8) -> PayloadReference {
    PayloadReference {
        owner: PayloadOwner {
            tenant: "tenant-a".into(),
            namespace: "business".into(),
            incarnation: 1,
            kind,
            identity: [identity; 32],
            generation: 1,
            format: "application-v1".into(),
        },
        payload: LocalPayloadIdentity {
            tenant: "tenant-a".into(),
            provider: "local-payloads".into(),
            provider_epoch: 1,
            provider_configuration: [3; 32],
            blob_namespace: "owned".into(),
            digest: [4; 32],
            size: 64,
            media_type: "application/octet-stream".into(),
        },
    }
}
fn update(
    store: &EmbeddedStore,
    before: Option<PayloadReference>,
    after: Option<PayloadReference>,
) {
    let view = store.snapshot().unwrap();
    let plan = PreparedPayloadReferences::prepare(&view, &[(before, after)]).unwrap();
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch).unwrap();
    drop(view);
    store.apply(batch).unwrap();
}

#[test]
fn retired_payload_page_limits_head_visits_and_skips_active_owners() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    for id in 1..=19 {
        let mut item = reference(PayloadOwnerKind::Result, id);
        item.payload.digest = [id; 32];
        update(&database, None, Some(item.clone()));
        if id != 9 {
            update(&database, Some(item), None);
        }
    }
    let view = database.snapshot().unwrap();
    let tenant = latent_core::TenantId("tenant-a".into());
    let first = retired_payload_heads(&view, &tenant, None).unwrap();
    assert!(first.payloads.len() <= 16);
    let after = first.resume.as_deref().unwrap();
    let second = retired_payload_heads(&view, &tenant, Some(after)).unwrap();
    assert!(second.resume.is_none());
    let mut ids = first
        .payloads
        .into_iter()
        .chain(second.payloads)
        .map(|item| item.digest[0])
        .collect::<Vec<_>>();
    ids.sort_unstable();
    assert_eq!(ids, (1..=19).filter(|id| *id != 9).collect::<Vec<_>>());
    let other = latent_core::TenantId("tenant-b".into());
    assert!(matches!(
        retired_payload_heads(&view, &other, Some(after)),
        Err(StoreError::Conflict)
    ));
}

#[test]
fn physical_inventory_fences_changed_generation_and_detects_missing_index() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let first = reference(PayloadOwnerKind::Result, 1);
    let second = reference(PayloadOwnerKind::Effect, 2);
    update(&database, None, Some(first.clone()));
    update(&database, None, Some(second.clone()));
    let view = database.snapshot().unwrap();
    let mut inventory = PhysicalInventory::begin(&view, &first.payload).unwrap();
    let (page, finished) = inventory.next_page(&view, 1, MAX_REFERENCE_BYTES).unwrap();
    assert_eq!(page.len(), 1);
    assert!(!finished);
    drop(view);
    let third = reference(PayloadOwnerKind::Snapshot, 3);
    update(&database, None, Some(third));
    let view = database.snapshot().unwrap();
    assert!(matches!(
        inventory.next_page(&view, 1, MAX_REFERENCE_BYTES),
        Err(StoreError::Conflict)
    ));
    let mut inventory = PhysicalInventory::begin(&view, &first.payload).unwrap();
    let mut count = 0;
    loop {
        let (page, done) = inventory.next_page(&view, 1, MAX_REFERENCE_BYTES).unwrap();
        count += page.len();
        if done {
            break;
        }
    }
    assert_eq!(count, 3);
    let heads = view
        .scan_after(
            Family::PayloadReference,
            b"immutable-payload-retention-head-v1\0",
            None,
            4,
            4 * MAX_REFERENCE_BYTES,
        )
        .unwrap();
    let (head_key, head_bytes) = &heads.rows[0];
    assert!(validate_physical_inventory_head(&view, head_key, head_bytes).unwrap());
    assert!(matches!(
        inventory.next_page(&view, 1, MAX_REFERENCE_BYTES),
        Err(StoreError::Invalid)
    ));
    drop(view);
    database
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: second.physical_key().unwrap(),
                value: None,
            }],
        })
        .unwrap();
    let view = database.snapshot().unwrap();
    let mut inventory = PhysicalInventory::begin(&view, &first.payload).unwrap();
    assert!(matches!(
        inventory.next_page(&view, 8, 8 * MAX_REFERENCE_BYTES),
        Err(StoreError::Corrupt)
    ));
    assert!(matches!(
        inventory.next_page(&view, 8, 8 * MAX_REFERENCE_BYTES),
        Err(StoreError::Invalid)
    ));
    let heads = view
        .scan_after(
            Family::PayloadReference,
            b"immutable-payload-retention-head-v1\0",
            None,
            4,
            4 * MAX_REFERENCE_BYTES,
        )
        .unwrap();
    let (head_key, head_bytes) = &heads.rows[0];
    assert_eq!(
        validate_physical_inventory_head(&view, head_key, head_bytes),
        Err(StoreError::Corrupt)
    );
}

#[test]
fn recovery_pages_fence_the_physical_identity_and_same_count_owner_replacement() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let mut references = (0..=u8::try_from(MAX_REFERENCE_UPDATES).unwrap())
        .map(|id| reference(PayloadOwnerKind::Result, id))
        .collect::<Vec<_>>();
    let payload = references[0].payload.clone();
    for group in references.chunks(MAX_REFERENCE_UPDATES) {
        let updates = group
            .iter()
            .cloned()
            .map(|item| (None, Some(item)))
            .collect::<Vec<_>>();
        let mut batch = AtomicBatch::default();
        PreparedPayloadReferences::prepare(&database.snapshot().unwrap(), &updates)
            .unwrap()
            .append_to(&mut batch)
            .unwrap();
        database.apply(batch).unwrap();
    }
    let view = database.snapshot().unwrap();
    let (page, generation) = review_physical_owner_page(&view, &payload, None).unwrap();
    assert_eq!(page.references.len(), MAX_REFERENCE_UPDATES);
    let after = page.resume.unwrap();
    let continuation = Some((generation.unwrap(), after.as_slice()));
    let (remaining, _) = review_physical_owner_page(&view, &payload, continuation).unwrap();
    assert_eq!(remaining.references.len(), 1);
    assert!(remaining.resume.is_none());
    let mut other = payload.clone();
    other.tenant = "tenant-b".into();
    assert!(matches!(
        review_physical_owner_page(&view, &other, continuation),
        Err(StoreError::Conflict)
    ));
    let before = references.pop().unwrap();
    let replacement = reference(PayloadOwnerKind::Effect, 255);
    let mut batch = AtomicBatch::default();
    PreparedPayloadReferences::prepare(&view, &[(Some(before), None), (None, Some(replacement))])
        .unwrap()
        .append_to(&mut batch)
        .unwrap();
    drop(view);
    database.apply(batch).unwrap();
    let view = database.snapshot().unwrap();
    assert_eq!(
        physical_owner_count(&view, &payload).unwrap(),
        Some((MAX_REFERENCE_UPDATES + 1) as u64)
    );
    assert!(matches!(
        review_physical_owner_page(&view, &payload, continuation),
        Err(StoreError::Conflict)
    ));
}

#[test]
fn physical_inventory_rechecks_view_after_final_checkpoint() {
    let root = tempfile::tempdir().unwrap();
    let file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(true)
        .open(root.path().join("state.redb"))
        .unwrap();
    let database = EmbeddedStore::open_file(
        file,
        StoreLimits {
            cache_bytes: 1024 * 1024,
            maximum_view_age: std::time::Duration::from_secs(1),
            ..StoreLimits::default()
        },
    )
    .unwrap();
    update(
        &database,
        None,
        Some(reference(PayloadOwnerKind::Result, 1)),
    );
    let view = database.snapshot().unwrap();
    let heads = view
        .scan_after(
            Family::PayloadReference,
            b"immutable-payload-retention-head-v1\0",
            None,
            2,
            2 * MAX_REFERENCE_BYTES,
        )
        .unwrap();
    let (key, bytes) = &heads.rows[0];
    let mut checkpoints = 0;
    let result = validate_physical_inventory_head_with_checkpoint(&view, key, bytes, &mut || {
        checkpoints += 1;
        if checkpoints == 3 {
            std::thread::sleep(std::time::Duration::from_millis(1100));
        }
        Ok(())
    });
    assert_eq!(checkpoints, 3);
    assert_eq!(result, Err(StoreError::SnapshotExpired));
}

#[test]
fn physical_inventory_stops_when_original_checkpoint_expires_between_pages() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    for identity in 1..=(u8::try_from(MAX_REFERENCE_UPDATES + 1).unwrap()) {
        update(
            &database,
            None,
            Some(reference(PayloadOwnerKind::Result, identity)),
        );
    }
    let view = database.snapshot().unwrap();
    let heads = view
        .scan_after(
            Family::PayloadReference,
            b"immutable-payload-retention-head-v1\0",
            None,
            2,
            2 * MAX_REFERENCE_BYTES,
        )
        .unwrap();
    let (key, bytes) = &heads.rows[0];
    let mut checkpoints = 0;
    let result = validate_physical_inventory_head_with_checkpoint(&view, key, bytes, &mut || {
        checkpoints += 1;
        if checkpoints == 3 {
            Err(StoreError::Unavailable)
        } else {
            Ok(())
        }
    });
    assert_eq!(result, Err(StoreError::Unavailable));
    assert_eq!(checkpoints, 3);
    assert!(validate_physical_inventory_head(&view, key, bytes).unwrap());
}

#[test]
fn physical_inventory_rejects_another_engine_with_identical_head() {
    let first_root = tempfile::tempdir().unwrap();
    let other_root = tempfile::tempdir().unwrap();
    let first_store = store(first_root.path(), true);
    let other_store = store(other_root.path(), true);
    let first = reference(PayloadOwnerKind::Result, 1);
    let second = reference(PayloadOwnerKind::Effect, 2);
    for database in [&first_store, &other_store] {
        update(database, None, Some(first.clone()));
        update(database, None, Some(second.clone()));
    }
    let first_view = first_store.snapshot().unwrap();
    let mut inventory = PhysicalInventory::begin(&first_view, &first.payload).unwrap();
    assert!(
        !inventory
            .next_page(&first_view, 1, MAX_REFERENCE_BYTES)
            .unwrap()
            .1
    );
    // A second snapshot of the same engine and unchanged head is still not
    // the original coherent observation used to produce the first page.
    let another_view = first_store.snapshot().unwrap();
    assert!(matches!(
        inventory.next_page(&another_view, 1, MAX_REFERENCE_BYTES),
        Err(StoreError::Conflict)
    ));
    assert!(matches!(
        inventory.next_page(&first_view, 1, MAX_REFERENCE_BYTES),
        Err(StoreError::Invalid)
    ));
    let mut inventory = PhysicalInventory::begin(&first_view, &first.payload).unwrap();
    assert!(
        !inventory
            .next_page(&first_view, 1, MAX_REFERENCE_BYTES)
            .unwrap()
            .1
    );
    let other_view = other_store.snapshot().unwrap();
    assert!(matches!(
        inventory.next_page(&other_view, 1, MAX_REFERENCE_BYTES),
        Err(StoreError::Conflict)
    ));
    assert!(matches!(
        inventory.next_page(&first_view, 1, MAX_REFERENCE_BYTES),
        Err(StoreError::Invalid)
    ));
    let mut inventory = PhysicalInventory::begin(&first_view, &first.payload).unwrap();
    assert!(
        !inventory
            .next_page(&first_view, 1, MAX_REFERENCE_BYTES)
            .unwrap()
            .1
    );
    assert!(
        inventory
            .next_page(&first_view, 1, MAX_REFERENCE_BYTES)
            .unwrap()
            .1
    );
}

#[test]
fn state_link_cannot_name_an_unplanned_owner() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let first = reference(PayloadOwnerKind::State, 11);
    let other = reference(PayloadOwnerKind::State, 12);
    let view = database.snapshot().unwrap();
    let mut plan = PreparedPayloadReferences::prepare(&view, &[(None, Some(first))]).unwrap();
    let link = StatePayloadLink {
        reference: other,
        cell_key: RowKey {
            family: Family::State,
            key: b"cell".to_vec(),
        },
    };
    assert_eq!(
        plan.replace_state_link(&view, None, Some(&link)),
        Err(StoreError::Conflict)
    );
}

#[test]
fn closure_cannot_name_an_unplanned_owner() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let result = reference(PayloadOwnerKind::Result, 11);
    let effect = reference(PayloadOwnerKind::Effect, 12);
    let view = database.snapshot().unwrap();
    let mut plan =
        PreparedPayloadReferences::prepare(&view, &[(None, Some(result.clone()))]).unwrap();
    let dangling = PayloadLinks {
        anchor: result.owner.clone(),
        references: vec![result.clone(), effect],
    };
    assert_eq!(
        plan.replace_links(&view, None, Some(&dangling)),
        Err(StoreError::Corrupt)
    );
    let valid = PayloadLinks {
        anchor: result.owner.clone(),
        references: vec![result],
    };
    plan.replace_links(&view, None, Some(&valid)).unwrap();
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch).unwrap();
    drop(view);
    database.apply(batch).unwrap();
    let view = database.snapshot().unwrap();
    valid.verify_rows(&view).unwrap();
    let unrelated = reference(PayloadOwnerKind::State, 13);
    let mut plan = PreparedPayloadReferences::prepare(&view, &[(None, Some(unrelated))]).unwrap();
    assert_eq!(
        plan.replace_links(&view, Some(&valid), None),
        Err(StoreError::Conflict)
    );
}

#[test]
fn closure_retained_owner_is_fenced_until_commit() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let result = reference(PayloadOwnerKind::Result, 11);
    let effect = reference(PayloadOwnerKind::Effect, 12);
    let both = PayloadLinks {
        anchor: result.owner.clone(),
        references: vec![result.clone(), effect.clone()],
    };
    let remaining = PayloadLinks {
        anchor: result.owner.clone(),
        references: vec![effect.clone()],
    };
    let view = database.snapshot().unwrap();
    let mut initial = PreparedPayloadReferences::prepare(
        &view,
        &[(None, Some(result.clone())), (None, Some(effect.clone()))],
    )
    .unwrap();
    initial.replace_links(&view, None, Some(&both)).unwrap();
    let mut batch = AtomicBatch::default();
    initial.append_to(&mut batch).unwrap();
    drop(view);
    database.apply(batch).unwrap();

    let view = database.snapshot().unwrap();
    let mut plan = PreparedPayloadReferences::prepare(&view, &[(Some(result), None)]).unwrap();
    plan.replace_links(&view, Some(&both), Some(&remaining))
        .unwrap();
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch).unwrap();
    drop(view);
    database
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: effect.owner_key().unwrap(),
                value: None,
            }],
        })
        .unwrap();
    assert_eq!(database.apply(batch), Err(StoreError::Conflict));
}

#[test]
fn physical_count_and_attempt_closure_keep_effect_after_result_expiry() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let result = reference(PayloadOwnerKind::Result, 11);
    let effect = reference(PayloadOwnerKind::Effect, 12);
    let both = PayloadLinks {
        anchor: result.owner.clone(),
        references: vec![result.clone(), effect.clone()],
    };
    let effect_only = PayloadLinks {
        anchor: result.owner.clone(),
        references: vec![effect.clone()],
    };
    let view = database.snapshot().unwrap();
    let mut plan = PreparedPayloadReferences::prepare(
        &view,
        &[(None, Some(result.clone())), (None, Some(effect.clone()))],
    )
    .unwrap();
    plan.replace_links(&view, None, Some(&both)).unwrap();
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch).unwrap();
    drop(view);
    database.apply(batch).unwrap();
    let view = database.snapshot().unwrap();
    assert_eq!(
        physical_owner_count(&view, &result.payload).unwrap(),
        Some(2)
    );
    both.verify_rows(&view).unwrap();
    let mut plan =
        PreparedPayloadReferences::prepare(&view, &[(Some(result.clone()), None)]).unwrap();
    plan.replace_links(&view, Some(&both), Some(&effect_only))
        .unwrap();
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch).unwrap();
    drop(view);
    database.apply(batch).unwrap();
    let view = database.snapshot().unwrap();
    assert_eq!(
        physical_owner_count(&view, &result.payload).unwrap(),
        Some(1)
    );
    assert_eq!(
        required_physical_page(&view, &result.payload, None, 2, 2 * MAX_REFERENCE_BYTES)
            .unwrap()
            .references,
        vec![effect.clone()]
    );
    assert!(both.verify_rows(&view).is_err());
    effect_only.verify_rows(&view).unwrap();
    let mut plan =
        PreparedPayloadReferences::prepare(&view, &[(Some(effect.clone()), None)]).unwrap();
    plan.replace_links(&view, Some(&effect_only), None).unwrap();
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch).unwrap();
    drop(view);
    database.apply(batch).unwrap();
    let view = database.snapshot().unwrap();
    assert_eq!(
        physical_owner_count(&view, &effect.payload).unwrap(),
        Some(0)
    );
    assert!(
        required_physical_page(&view, &effect.payload, None, 1, MAX_REFERENCE_BYTES)
            .unwrap()
            .references
            .is_empty()
    );
}
#[test]
fn result_expiry_preserves_effect_and_snapshot_owners_across_reopen() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let result = reference(PayloadOwnerKind::Result, 1);
    let effect = reference(PayloadOwnerKind::Effect, 2);
    let snapshot = reference(PayloadOwnerKind::Snapshot, 3);
    for owner in [&result, &effect, &snapshot] {
        update(&database, None, Some(owner.clone()));
    }
    update(&database, Some(result.clone()), None);
    let view = database.snapshot().unwrap();
    let page = required_page(&view, &effect.payload, None, 1, MAX_REFERENCE_BYTES).unwrap();
    assert_eq!(page.references.len(), 1);
    assert!(page.resume.is_some());
    let next = required_page(
        &view,
        &effect.payload,
        page.resume.as_deref(),
        1,
        MAX_REFERENCE_BYTES,
    )
    .unwrap();
    assert_eq!(next.references.len(), 1);
    assert!(next.resume.is_none());
    assert!(view.get(&result.owner_key().unwrap()).unwrap().is_none());
    drop(view);
    drop(database);
    let database = store(root.path(), false);
    let view = database.snapshot().unwrap();
    let retained = required_page(&view, &effect.payload, None, 4, 4 * MAX_REFERENCE_BYTES).unwrap();
    assert_eq!(retained.references.len(), 2);
    assert!(retained.references.contains(&effect) && retained.references.contains(&snapshot));
    for reference in retained.references {
        validate_row(
            &view,
            &reference.owner_key().unwrap(),
            &reference.encode().unwrap(),
        )
        .unwrap();
        validate_row(
            &view,
            &reference.object_key().unwrap(),
            &reference.encode().unwrap(),
        )
        .unwrap();
    }
    drop(view);
    update(&database, Some(effect.clone()), None);
    update(&database, Some(snapshot), None);
    assert!(required_page(
        &database.snapshot().unwrap(),
        &effect.payload,
        None,
        1,
        MAX_REFERENCE_BYTES
    )
    .unwrap()
    .references
    .is_empty());
}
#[test]
fn atomic_failure_cannot_publish_a_partial_reference_index_or_business_row() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let owner = reference(PayloadOwnerKind::State, 7);
    let view = database.snapshot().unwrap();
    let plan = PreparedPayloadReferences::prepare(&view, &[(None, Some(owner.clone()))]).unwrap();
    assert_eq!(plan.live_payload_bytes_delta(), 64);
    assert!(plan.encoded_metadata_bytes() > 64);
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch).unwrap();
    let business = RowKey {
        family: Family::State,
        key: b"same-envelope".to_vec(),
    };
    batch.expectations.push(ExpectedRow {
        key: business.clone(),
        value: None,
    });
    batch.mutations.push(RowMutation {
        key: business.clone(),
        value: Some(b"committed".to_vec()),
    });
    drop(view);
    assert!(matches!(
        database.apply_fenced(batch, || Err::<(), _>("original authority revoked")),
        Err(FencedStoreError::Fence(_))
    ));
    let view = database.snapshot().unwrap();
    assert!(view.get(&business).unwrap().is_none());
    assert!(view.get(&owner.owner_key().unwrap()).unwrap().is_none());
    assert!(view.get(&owner.object_key().unwrap()).unwrap().is_none());
}
#[test]
fn cross_tenant_identity_and_foreign_provider_epoch_never_share_an_owner_index() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let owner = reference(PayloadOwnerKind::Effect, 4);
    update(&database, None, Some(owner.clone()));
    let mut other = owner.clone();
    other.owner.tenant = "tenant-b".into();
    assert_eq!(other.validate(), Err(StoreError::Invalid));
    other.payload.tenant = "tenant-b".into();
    update(&database, None, Some(other.clone()));
    let view = database.snapshot().unwrap();
    assert_eq!(
        required_page(&view, &owner.payload, None, 2, 2 * MAX_REFERENCE_BYTES)
            .unwrap()
            .references,
        vec![owner.clone()]
    );
    assert_eq!(
        required_page(&view, &other.payload, None, 2, 2 * MAX_REFERENCE_BYTES)
            .unwrap()
            .references,
        vec![other]
    );
    let mut rotated = owner.payload;
    rotated.provider_epoch = 2;
    assert!(required_page(&view, &rotated, None, 1, MAX_REFERENCE_BYTES)
        .unwrap()
        .references
        .is_empty());
}
#[test]
fn corrupt_or_missing_primary_is_a_recovery_error_and_never_a_reclamation_grant() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let owner = reference(PayloadOwnerKind::Snapshot, 8);
    update(&database, None, Some(owner.clone()));
    database
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: owner.owner_key().unwrap(),
                value: None,
            }],
        })
        .unwrap();
    assert!(matches!(
        required_page(
            &database.snapshot().unwrap(),
            &owner.payload,
            None,
            1,
            MAX_REFERENCE_BYTES
        ),
        Err(StoreError::Corrupt)
    ));
    let exact = owner.encode().unwrap();
    for length in 0..exact.len() {
        assert!(PayloadReference::decode(&exact[..length]).is_err());
    }
    let mut unknown = exact.clone();
    unknown[4] = 2;
    assert_eq!(
        PayloadReference::decode(&unknown),
        Err(StoreError::UnsupportedFormat)
    );
    let mut trailing = exact;
    trailing.push(0);
    assert!(PayloadReference::decode(&trailing).is_err());
    let oversized = vec![0; MAX_REFERENCE_BYTES + 1];
    database
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: owner.owner_key().unwrap(),
                value: Some(oversized.clone()),
            }],
        })
        .unwrap();
    let view = database.snapshot().unwrap();
    assert_eq!(
        view.get_bounded(&owner.owner_key().unwrap(), MAX_REFERENCE_BYTES),
        Err(StoreError::Corrupt)
    );
    assert_eq!(
        view.get(&owner.owner_key().unwrap()).unwrap(),
        Some(oversized)
    );
    assert!(matches!(
        required_page(&view, &owner.payload, None, 1, MAX_REFERENCE_BYTES),
        Err(StoreError::Corrupt)
    ));
    drop(view);
    database
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key: owner.owner_key().unwrap(),
                value: Some(owner.encode().unwrap()),
            }],
        })
        .unwrap();
    let view = database.snapshot().unwrap();
    assert_eq!(
        required_page(&view, &owner.payload, None, 1, MAX_REFERENCE_BYTES)
            .unwrap()
            .references,
        vec![owner.clone()]
    );
    assert!(matches!(
        required_page(&view, &owner.payload, None, 1, 1),
        Err(StoreError::Capacity)
    ));
}
#[test]
fn original_generation_cas_and_bounded_pages_preserve_independent_ownership() {
    let root = tempfile::tempdir().unwrap();
    let database = store(root.path(), true);
    let first = reference(PayloadOwnerKind::State, 9);
    update(&database, None, Some(first.clone()));
    let view = database.snapshot().unwrap();
    let mut forged = first.clone();
    forged.owner.generation = 2;
    assert!(matches!(
        PreparedPayloadReferences::prepare(&view, &[(Some(first.clone()), Some(forged))]),
        Err(StoreError::Conflict)
    ));
    let duplicate = vec![(Some(first.clone()), None), (Some(first.clone()), None)];
    assert!(matches!(
        PreparedPayloadReferences::prepare(&view, &duplicate),
        Err(StoreError::Conflict)
    ));
    assert!(required_page(
        &view,
        &first.payload,
        None,
        MAX_REFERENCE_UPDATES + 1,
        MAX_REFERENCE_BYTES
    )
    .is_err());
    assert!(required_page(
        &view,
        &first.payload,
        None,
        1,
        MAX_REFERENCE_UPDATES * MAX_REFERENCE_BYTES + 1
    )
    .is_err());
    assert_eq!(
        required_page(&view, &first.payload, None, 1, MAX_REFERENCE_BYTES)
            .unwrap()
            .references,
        vec![first]
    );
}
