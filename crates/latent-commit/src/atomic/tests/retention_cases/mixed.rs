//! Same actual query, commit, maintenance and compaction owners as the
//! application. A controlled clock keeps eligibility independent of wall time.
use super::*;
use latent_effects::dispatch_store::{effect_payload_key, effect_row_key};
use latent_state::embedded::ReadView;
use serde_json::{json, Value as Json};
use std::sync::mpsc::sync_channel;
use std::time::{Duration, Instant};

const CAP: u64 = 16 * 1024 * 1024;
const KEYS: [&[u8]; 2] = [b"orders/value", b"orders/summary"];
const WAIT: Duration = Duration::from_secs(10);

fn timed<T>(run: impl FnOnce() -> T) -> (T, u64) {
    let start = Instant::now();
    let result = run();
    (result, start.elapsed().as_nanos().try_into().unwrap())
}

fn file(path: &std::path::Path, initial: bool) -> EmbeddedStore {
    let fd = OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(initial)
        .open(path)
        .unwrap();
    EmbeddedStore::open_bounded_file(fd, StoreLimits::default(), CAP)
        .unwrap()
        .0
}

fn session(view: &ReadView, mode: StateMode) -> StateSession {
    let scope = StateScope {
        tenant: TenantId("tenant".into()),
        namespace: StateNamespaceId("aggregate".into()),
        incarnation: 1,
        state_schema: schema(),
        entity: None,
        mode,
    };
    StateSession::open(view, scope, SessionLimits::default(), state_permission).unwrap()
}

fn commit(store: &EmbeddedStore, effects: &EffectAuthorityOwner, version: u64) -> CommandRecord {
    let mut request = input(if version == 1 { "initial" } else { "next" });
    let mut intents = Vec::new();
    if version == 1 {
        request.result_policy.result_millis = 100;
        request.inbox = Some(InboxIdentity {
            provider: "events".into(),
            binding: "inbox".into(),
            message: "first".into(),
            payload_digest: Identity::derive(b"input", &[b"first"]),
        });
        intents.push(intent());
    }
    let admitted = claim(store, request);
    let view = store.snapshot().unwrap();
    let mut writes = session(&view, StateMode::Command);
    for key in KEYS {
        writes
            .put(
                &view,
                key.to_vec(),
                value(&version.to_le_bytes()),
                state_permission,
            )
            .unwrap();
    }
    let state = writes.seal(&view, state_permission).unwrap();
    let envelope = CompleteEnvelope::success(
        &view,
        admitted,
        Some(state),
        intents,
        value(&[42; 512]),
        effects,
        time(101),
    )
    .unwrap();
    confirm(envelope, store, effects)
}

fn check(query: &mut StateSession, view: &ReadView, key: &[u8], version: u64) {
    let actual = query.get(view, key, state_permission).unwrap().unwrap();
    assert_eq!(actual.value, value(&version.to_le_bytes()));
}

fn current(store: &EmbeddedStore) {
    let before = store.logical_capacity().unwrap();
    let view = store.snapshot().unwrap();
    let mut query = session(&view, StateMode::Query);
    for key in KEYS {
        check(&mut query, &view, key, 2);
    }
    query.close().unwrap();
    drop(view);
    assert_eq!(store.logical_capacity().unwrap(), before);
}

fn overlap(
    store: &EmbeddedStore,
    owner: &ResultMaintenanceOwner,
    effects: &EffectAuthorityOwner,
) -> (u64, u64) {
    let (started, ready) = sync_channel(1);
    let (release, proceed) = sync_channel(1);
    std::thread::scope(|scope| {
        let task = scope.spawn(move || {
            let mut first = true;
            timed(|| {
                owner.step(store, observation(201, 96), |record| {
                    maintenance(record)?;
                    if record.is_some() && first {
                        first = false;
                        started.send(()).unwrap();
                        proceed.recv_timeout(WAIT).unwrap();
                    }
                    Ok(())
                })
            })
        });
        ready.recv_timeout(WAIT).unwrap();
        assert_eq!(store.live_views(), 2);
        assert_eq!(
            owner.step(store, observation(201, 96), maintenance),
            Err(AtomicError::InProgress)
        );
        let (second, write) = timed(|| commit(store, effects, 2));
        assert!(second.effect_ids().is_empty());
        release.send(()).unwrap();
        let (stale, elapsed) = task.join().unwrap();
        assert_eq!(stale, Err(AtomicError::Conflict));
        (write, elapsed)
    })
}

fn compact(store: &EmbeddedStore, owner: &ResultMaintenanceOwner, pinned: bool) -> Json {
    let namespace = NamespaceRecord::decode(
        &store
            .snapshot()
            .unwrap()
            .get(&namespace_key())
            .unwrap()
            .unwrap(),
    )
    .unwrap();
    let selected = MaintenanceCompactionScope {
        tenant: namespace.tenant,
        namespace: namespace.id,
        expected: namespace.version,
    };
    let result = owner.compact(
        store,
        &selected,
        compaction::limits(),
        observation(210, 105),
        |_| Ok(()),
    );
    if pinned {
        assert_eq!(result, Err(AtomicError::Limit));
        return Json::Null;
    }
    let report = result.unwrap();
    assert!(report.engine_completed && report.stop.is_none());
    json!({"read": report.read_bytes, "written": report.write_bytes, "scratchRequirement": report.scratch_requirement_bytes,
           "start": report.file_bytes_before, "peak": report.peak_file_bytes, "end": report.observed_file_bytes})
}

fn verify(view: &ReadView, original: &CommandRecord, linked: &[(RowKey, Vec<u8>)]) {
    assert_eq!(
        view.scan(Family::Command, b"command-v1\0", 3, 256 * 1024)
            .unwrap()
            .len(),
        2
    );
    for (key, bytes) in linked {
        assert_eq!(view.get(key).unwrap().as_ref(), Some(bytes));
    }
    let (protected, body) = inspect(view, original.key(), time(210), permission).unwrap();
    assert!(body.is_none());
    assert_eq!(protected.effect_ids(), original.effect_ids());
    assert_eq!(protected.fingerprint(), original.fingerprint());
    assert_eq!(protected.disposition_id(), original.disposition_id());
    validate_view(view, foreign_codec).unwrap();
}

fn retire(store: &EmbeddedStore, owner: &ResultMaintenanceOwner, record: &CommandRecord) -> u64 {
    // The failed stale step advanced no cursor. Walk at most the two live
    // command rows using fresh views and the original maintenance epoch.
    for i in 0..2 {
        let step = owner
            .step(store, observation(202 + i, 97 + i), maintenance)
            .unwrap();
        if step.retired == 1 {
            assert!(result_bytes(store, record).starts_with(b"LCE\0\x01"));
            return step.reclaimed_bytes;
        }
    }
    panic!("expired original body was not retired");
}

fn round() -> Json {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("store.redb");
    let store = file(&path, true);
    let effects = seed(&store);
    let original = commit(&store, &effects, 1);
    let owner = ResultMaintenanceOwner::default();
    owner
        .anchor(&store, None, observation(105, 0), maintenance)
        .unwrap();
    let key = result_row_key(original.id(), original.attempt());
    let id = original.effect_ids()[0].hex();
    let began = Instant::now();
    let ((view, mut query), start_ns) = timed(|| {
        let view = store.snapshot().unwrap();
        let mut query = session(&view, StateMode::Query);
        check(&mut query, &view, KEYS[0], 1);
        (view, query)
    });
    let linked = [
        effect_row_key(&id).unwrap(),
        effect_payload_key(&id).unwrap(),
        original
            .inbox
            .as_ref()
            .unwrap()
            .row_key(original.key())
            .unwrap(),
    ]
    .map(|k| {
        let bytes = view.get(&k).unwrap().unwrap();
        (k, bytes)
    });
    let body = view.get(&key).unwrap().unwrap();
    let (write_ns, stale_ns) = overlap(&store, &owner, &effects);
    assert_eq!(result_bytes(&store, &original), body);
    let before = store.logical_capacity().unwrap();
    let (reclaimed, gc_ns) = timed(|| retire(&store, &owner, &original));
    let after = store.logical_capacity().unwrap();
    let marker = result_bytes(&store, &original);
    assert_eq!(before.rows, after.rows);
    assert_eq!(
        body.len() - marker.len(),
        usize::try_from(reclaimed).unwrap()
    );
    assert!(reclaimed > 0);
    assert_eq!(view.get(&key).unwrap(), Some(body));
    let ((), fresh_ns) = timed(|| current(&store));
    assert_eq!(store.live_views(), 1);
    let (_, refusal_ns) = timed(|| compact(&store, &owner, true));
    check(&mut query, &view, KEYS[1], 1);
    let ((), close_ns) = timed(|| {
        query.close().unwrap();
        drop(query);
        drop(view);
    });
    let held_ns = began.elapsed().as_nanos();
    assert_eq!(store.live_views(), 0);
    let (compacted, compact_ns) = timed(|| compact(&store, &owner, false));
    verify(&store.snapshot().unwrap(), &original, &linked);
    drop(store);
    let (reopened, reopen_ns) = timed(|| file(&path, false));
    let ((), verify_ns) = timed(|| {
        current(&reopened);
        verify(&reopened.snapshot().unwrap(), &original, &linked);
        assert_eq!(result_bytes(&reopened, &original), marker);
    });
    assert_eq!(reopened.live_views(), 0);
    assert_eq!(reopened.logical_capacity().unwrap(), after);
    json!({
        "nanos": {"firstKey": start_ns,"commit":write_ns,"staleSweepWithBarrier":stale_ns,
            "heldQuery":held_ns,"release":close_ns,"freshQuery":fresh_ns,"retire":gc_ns,
            "pinnedRefusal":refusal_ns,"compact":compact_ns,"reopen":reopen_ns,"verify":verify_ns},
        "rows": after.rows,"bodyReclaimed":reclaimed,"marker":marker.len(),
        "chargeBefore":before.charged_bytes,"chargeAfter":after.charged_bytes,
        "valuesBefore":before.value_bytes,"valuesAfter":after.value_bytes,
        "linked":linked.each_ref().map(|(_,bytes)|bytes.len()),"compaction":compacted,
        "fileReopened":reopened.file_capacity().unwrap().observed_bytes
    })
}

fn percentiles(samples: &[Json]) -> Json {
    assert_eq!(samples.len(), 30);
    let mut result = json!({});
    for name in samples[0]["nanos"].as_object().unwrap().keys() {
        let mut values = samples
            .iter()
            .map(|s| s["nanos"][name].as_u64().unwrap())
            .collect::<Vec<_>>();
        values.sort_unstable();
        result[name] = json!({"p50": values[14], "p95": values[28], "p99": values[29]});
    }
    result
}

#[test]
fn pinned_query_overlaps_writer_and_result_retirement() {
    if std::env::var("LSF_MEASURE_MIXED_RETENTION").as_deref() != Ok("1") {
        round();
        return;
    }
    for _ in 0..5 {
        round();
    }
    let samples = (0..30).map(|_| round()).collect::<Vec<_>>();
    println!(
        "{}",
        json!({"schemaVersion":"latent.mixed-retention.v1","warmup":5,
        "fileLimit":CAP,"cache":StoreLimits::default().cache_bytes,
        "percentilesNs":percentiles(&samples),"samples":samples})
    );
}
