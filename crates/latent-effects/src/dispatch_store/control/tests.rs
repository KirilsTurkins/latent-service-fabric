//! The original control CAS with installed global capacity, no operator grant.
use super::*;
use crate::dispatch_store::DispatchCatalog;
use latent_core::TenantId;
use latent_state::{
    embedded::StoreLimits,
    tenant::{
        self, TenantCensus, TenantCensusContribution, TenantQuota, TenantUsage,
        INSTALLED_GLOBAL_ALLOWANCE,
    },
};
use std::{
    fs::OpenOptions,
    path::Path,
    time::{Duration, Instant},
};

fn open(path: &Path) -> EmbeddedStore {
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(path)
        .unwrap();
    EmbeddedStore::open_file(file, StoreLimits::default()).unwrap()
}
fn quota() -> TenantQuota {
    TenantQuota {
        tenant: TenantId("tenant".into()),
        limits: TenantUsage {
            metadata_rows: 4,
            metadata_bytes: 16 * 1024,
            ..TenantUsage::default()
        },
    }
}
fn install(store: &EmbeddedStore) {
    let view = store.snapshot().unwrap();
    let install = tenant::prepare_install(&view, &[quota()]).unwrap();
    drop(view);
    install.publish(store, || Ok::<_, ()>(())).unwrap();
}
fn seed_owner(store: &EmbeddedStore) {
    DispatchCatalog::begin_exclusive_epoch(
        store,
        EffectTime {
            unix_millis: 100,
            continuity_proven: true,
        },
        None,
    )
    .unwrap();
}
fn request(operation: &str, revision: u64) -> DispatcherControlRequest {
    DispatcherControlRequest::new(
        "operator-tenant".into(),
        "operator".into(),
        operation.into(),
        DispatcherControlGeneration::new(1, revision).unwrap(),
        DispatcherControlAction::Pause,
    )
    .unwrap()
}
fn plan(store: &EmbeddedStore, request: &DispatcherControlRequest) -> PlannedControl {
    ControlCatalog::plan(
        store,
        request,
        false,
        EffectTime {
            unix_millis: 100,
            continuity_proven: true,
        },
    )
    .unwrap()
}
fn apply(store: &EmbeddedStore, batch: tenant::PreparedGlobalControl) -> Result<(), StoreError> {
    match batch.apply_fenced(store, || Ok::<_, std::convert::Infallible>(())) {
        Ok(()) => Ok(()),
        Err(latent_state::embedded::FencedStoreError::Store(error)) => Err(error),
        Err(latent_state::embedded::FencedStoreError::Fence(never)) => match never {},
    }
}
fn publish(store: &EmbeddedStore, request: &DispatcherControlRequest) -> DispatcherControlReceipt {
    let PlannedControl::Write { batch, receipt } = plan(store, request) else {
        panic!("expected fresh original control")
    };
    apply(store, batch).unwrap();
    receipt
}
fn census(store: &EmbeddedStore) -> latent_state::tenant::TenantCensusReport {
    let view = store.snapshot().unwrap();
    let mut census = TenantCensus::capture(
        &view,
        &[quota()],
        INSTALLED_GLOBAL_ALLOWANCE,
        Instant::now() + Duration::from_secs(20),
    )
    .unwrap();
    let page = view
        .scan_after(Family::Maintenance, b"", None, 128, 256 * 1024)
        .unwrap();
    assert!(page.resume.is_none());
    for (key, bytes) in page.rows {
        let contribution = match tenant::census_contribution(&view, &key, &bytes) {
            Err(StoreError::UnsupportedFormat) => {
                DispatchCatalog::tenant_census_contribution(&view, &key, &bytes)
            }
            other => other,
        }
        .unwrap();
        census.observe(&key, &bytes, contribution).unwrap();
    }
    census.finish().unwrap()
}

#[test]
fn installed_global_control_limit_keeps_recovery_slots_replays_read_only_and_reopens() {
    let dir = tempfile::tempdir().unwrap();
    let store = open(&dir.path().join("global.redb"));
    install(&store);
    seed_owner(&store);
    let original = tenant::inspect(&store.snapshot().unwrap(), &quota().tenant)
        .unwrap()
        .unwrap();
    let first = request("control-0", 1);
    let original_receipt = publish(&store, &first);
    // Six closed singleton slots include the original StoreIdentity, alongside
    // the installation/recovery/retention/dispatcher owners. They stay reserved
    // even when this small fixture has only three physically occupied slots.
    for i in 1..57 {
        publish(&store, &request(&format!("control-{i}"), i + 1));
    }
    let resume = DispatcherControlRequest::new(
        "operator-tenant".into(),
        "operator".into(),
        "resume-without-pause-slot".into(),
        DispatcherControlGeneration::new(1, 58).unwrap(),
        DispatcherControlAction::Resume,
    )
    .unwrap();
    let before = store.logical_capacity().unwrap();
    assert!(matches!(
        ControlCatalog::plan(
            &store,
            &resume,
            false,
            EffectTime {
                unix_millis: 100,
                continuity_proven: true
            }
        ),
        Err(DispatcherControlError::Store(StoreError::Capacity))
    ));
    assert_eq!(store.logical_capacity().unwrap(), before);
    publish(&store, &request("control-57", 58));
    assert!(matches!(
        ControlCatalog::plan(
            &store,
            &request("overflow", 59),
            false,
            EffectTime {
                unix_millis: 100,
                continuity_proven: true
            }
        ),
        Err(DispatcherControlError::Store(StoreError::Capacity))
    ));
    let report = census(&store);
    // Three reserved singleton slots are not occupied yet; all 58 receipts and
    // three actual singleton controls fit the same fixed allowance.
    assert_eq!(report.global_rows, 61);
    assert!(report.global_bytes <= INSTALLED_GLOBAL_ALLOWANCE.bytes);
    assert_eq!(
        tenant::inspect(&store.snapshot().unwrap(), &quota().tenant).unwrap(),
        Some(original.clone())
    );
    assert!(
        matches!(plan(&store, &first), PlannedControl::Replay(receipt) if receipt == original_receipt)
    );
    assert_eq!(census(&store), report);
    let full = store.logical_capacity().unwrap();
    assert_eq!(full.ordinary_row_limit + 2, full.row_limit);
    drop(store);
    let store = open(&dir.path().join("global.redb"));
    ControlCatalog::validate_view(&store.snapshot().unwrap()).unwrap();
    assert_eq!(store.logical_capacity().unwrap(), full);
    assert_eq!(
        ControlCatalog::lookup(&store.snapshot().unwrap(), &first).unwrap(),
        Some(original_receipt)
    );
    assert_eq!(census(&store), report);
    assert_eq!(
        tenant::inspect(&store.snapshot().unwrap(), &quota().tenant).unwrap(),
        Some(original)
    );
}

#[test]
fn control_original_cas_refuses_concurrent_write_and_legacy_plan_after_installation() {
    let dir = tempfile::tempdir().unwrap();
    let store = open(&dir.path().join("stale.redb"));
    seed_owner(&store);
    let PlannedControl::Write { batch: legacy, .. } = plan(&store, &request("legacy", 1)) else {
        panic!()
    };
    install(&store);
    assert_eq!(apply(&store, legacy), Err(StoreError::Conflict));
    let second = request("stale-second", 1);
    let PlannedControl::Write { batch: stale, .. } = plan(&store, &second) else {
        panic!()
    };
    publish(&store, &request("first", 1));
    assert_eq!(apply(&store, stale), Err(StoreError::Conflict));
    assert_eq!(
        ControlCatalog::lookup(&store.snapshot().unwrap(), &second).unwrap(),
        None
    );
    let report = census(&store);
    assert_eq!(report.global_rows, 4);
}

#[test]
fn installed_control_capacity_scan_requires_actual_closed_receipt_codec_and_key() {
    let dir = tempfile::tempdir().unwrap();
    let store = open(&dir.path().join("closed.redb"));
    install(&store);
    seed_owner(&store);
    let first = request("first", 1);
    publish(&store, &first);
    let view = store.snapshot().unwrap();
    let key = receipt_key(&first);
    let mut bytes = view.get(&key).unwrap().unwrap();
    assert!(matches!(
        DispatchCatalog::tenant_census_contribution(&view, &key, &bytes).unwrap(),
        TenantCensusContribution::Global
    ));
    bytes[FORMAT.len()] = b'!';
    drop(view);
    store
        .apply(AtomicBatch {
            expectations: vec![],
            mutations: vec![RowMutation {
                key,
                value: Some(bytes),
            }],
        })
        .unwrap();
    assert!(matches!(
        ControlCatalog::plan(
            &store,
            &request("next", 2),
            false,
            EffectTime {
                unix_millis: 100,
                continuity_proven: true
            }
        ),
        Err(DispatcherControlError::Store(StoreError::Corrupt))
    ));
    assert_eq!(
        ControlCatalog::lookup(&store.snapshot().unwrap(), &request("next", 2)).unwrap(),
        None
    );
}

#[test]
fn an_original_global_plan_cannot_spend_another_stores_margin() {
    let dir = tempfile::tempdir().unwrap();
    let first = open(&dir.path().join("first.redb"));
    let other = open(&dir.path().join("other.redb"));
    seed_owner(&first);
    seed_owner(&other);
    let initial = other.logical_capacity().unwrap();
    assert_eq!(initial, first.logical_capacity().unwrap());
    let pause = request("first-pause", 1);
    let PlannedControl::Write { batch, .. } = plan(&first, &pause) else {
        panic!()
    };
    assert_eq!(apply(&other, batch), Err(StoreError::Conflict));
    assert_eq!(other.logical_capacity().unwrap(), initial);
    assert_eq!(
        ControlCatalog::lookup(&other.snapshot().unwrap(), &pause).unwrap(),
        None
    );
}

#[test]
fn migration_requires_the_latest_original_pause_even_after_reopening() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("paused.redb");
    let store = open(&path);
    seed_owner(&store);
    let status = |store: &EmbeddedStore, digest: [u8; 32]| {
        ControlCatalog::require_current_pause(&store.snapshot().unwrap(), &digest)
    };
    assert_eq!(status(&store, [1; 32]), Err(StoreError::Unavailable));
    let first = publish(&store, &request("first", 1)).digest().unwrap();
    drop(store);
    let store = open(&path);
    status(&store, first).unwrap();
    assert_eq!(status(&store, [2; 32]), Err(StoreError::Conflict));
    let second = publish(&store, &request("second", 2));
    assert_eq!(status(&store, first), Err(StoreError::Conflict));
    status(&store, second.digest().unwrap()).unwrap();
    let resume = DispatcherControlRequest::new(
        "operator-tenant".into(),
        "operator".into(),
        "resume".into(),
        second.generation(),
        DispatcherControlAction::Resume,
    )
    .unwrap();
    let active = publish(&store, &resume);
    assert_eq!(
        status(&store, second.digest().unwrap()),
        Err(StoreError::Conflict)
    );
    assert_eq!(
        status(&store, active.digest().unwrap()),
        Err(StoreError::Conflict)
    );
}

#[test]
fn unfunded_resume_cannot_use_pause_room_after_reopen_or_lose_the_prior_receipt() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("reserved.redb");
    let limited = || {
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(&path)
            .unwrap();
        EmbeddedStore::open_file(
            file,
            StoreLimits {
                maximum_rows: 4,
                ..StoreLimits::default()
            },
        )
        .unwrap()
    };
    let store = limited();
    seed_owner(&store);
    let key = RowKey {
        family: Family::State,
        key: b"ordinary".to_vec(),
    };
    let change = |value| AtomicBatch {
        expectations: vec![],
        mutations: vec![RowMutation {
            key: key.clone(),
            value,
        }],
    };
    store.apply(change(Some(vec![2]))).unwrap();
    let full = store.logical_capacity().unwrap();
    assert_eq!(full.ordinary_row_limit, full.rows);
    let pause = request("pressure", 1);
    let receipt = publish(&store, &pause);
    let paused = store.logical_capacity().unwrap();
    assert_eq!(paused.rows, paused.row_limit);
    drop(store);
    let store = limited();
    assert_eq!(store.logical_capacity().unwrap(), paused);
    let resume = DispatcherControlRequest::new(
        "operator-tenant".into(),
        "operator".into(),
        "no-margin".into(),
        receipt.generation(),
        DispatcherControlAction::Resume,
    )
    .unwrap();
    let PlannedControl::Write { batch, .. } = plan(&store, &resume) else {
        panic!()
    };
    assert!(matches!(
        batch.apply_fenced::<()>(&store, || panic!("capacity must precede acceptance")),
        Err(latent_state::embedded::FencedStoreError::Store(
            StoreError::Capacity
        ))
    ));
    assert_eq!(store.logical_capacity().unwrap(), paused);
    assert_eq!(
        ControlCatalog::lookup(&store.snapshot().unwrap(), &pause).unwrap(),
        Some(receipt)
    );
    assert_eq!(
        ControlCatalog::lookup(&store.snapshot().unwrap(), &resume).unwrap(),
        None
    );
    store.apply(change(None)).unwrap();
    assert_eq!(store.logical_capacity().unwrap().rows, paused.rows - 1);
}
