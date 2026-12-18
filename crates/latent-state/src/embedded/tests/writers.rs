use super::*;
use std::sync::Barrier;

#[test]
fn bounded_concurrent_writers_serialize_conflicts_and_preserve_independent_rows() {
    let dir = tempfile::tempdir().unwrap();
    let store = Arc::new(
        EmbeddedStore::open_file(file(&dir.path().join("store.redb")), StoreLimits::default())
            .unwrap(),
    );
    let barrier = Arc::new(Barrier::new(3));
    let started = Instant::now();
    let threads = ["first", "second"].map(|value| {
        let store = Arc::clone(&store);
        let barrier = Arc::clone(&barrier);
        std::thread::spawn(move || {
            barrier.wait();
            let mut batch = bundle(value);
            batch.expectations.push(ExpectedRow {
                key: key(Family::State, "command-1"),
                value: None,
            });
            let outcome = store.apply(batch);
            store
                .apply(AtomicBatch {
                    expectations: vec![],
                    mutations: vec![RowMutation {
                        key: key(Family::State, value),
                        value: Some(value.as_bytes().to_vec()),
                    }],
                })
                .unwrap();
            outcome
        })
    });
    barrier.wait();
    let outcomes = threads.map(|thread| thread.join().unwrap());
    assert_eq!(outcomes.iter().filter(|v| v.is_ok()).count(), 1);
    assert_eq!(
        outcomes
            .iter()
            .filter(|v| **v == Err(StoreError::Conflict))
            .count(),
        1
    );
    let view = store.snapshot().unwrap();
    let winner = view.get(&key(Family::State, "command-1")).unwrap().unwrap();
    for family in [Family::Command, Family::Outbox] {
        assert_eq!(
            view.get(&key(family, "command-1")),
            Ok(Some(winner.clone()))
        );
    }
    for value in ["first", "second"] {
        assert_eq!(
            view.get(&key(Family::State, value)),
            Ok(Some(value.as_bytes().to_vec()))
        );
    }
    println!(
        "LSF_STORE_WRITERS {}",
        serde_json::json!({"workers":2,"winningCommits":1,"conflicts":1,"independentCommits":2,"elapsedMicros":started.elapsed().as_micros()})
    );
}

#[test]
fn committed_quota_follows_concurrent_writes_and_reopen() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("quota.redb");
    let limits = StoreLimits {
        maximum_logical_bytes: 4096,
        ..StoreLimits::default()
    };
    let store = Arc::new(EmbeddedStore::open_file(file(&path), limits).unwrap());
    let insert = |name| AtomicBatch {
        expectations: Vec::new(),
        mutations: vec![RowMutation {
            key: key(Family::State, name),
            value: Some(vec![5; 3000]),
        }],
    };
    assert_eq!(
        store.apply_fenced(insert("refused"), || Err("authority changed")),
        Err(FencedStoreError::Fence("authority changed"))
    );

    let barrier = Arc::new(Barrier::new(3));
    let names = ["first", "second"];
    let writers = names.map(|name| {
        let store = Arc::clone(&store);
        let barrier = Arc::clone(&barrier);
        std::thread::spawn(move || {
            barrier.wait();
            store.apply(insert(name))
        })
    });
    barrier.wait();
    let outcomes = writers.map(|writer| writer.join().unwrap());
    let winner = match outcomes {
        [Ok(()), Err(StoreError::Capacity)] => names[0],
        [Err(StoreError::Capacity), Ok(())] => names[1],
        other => panic!("unexpected concurrent quota outcomes: {other:?}"),
    };
    let mut replacement = insert("replacement");
    replacement.mutations.push(RowMutation {
        key: key(Family::State, winner),
        value: None,
    });
    store.apply(replacement).unwrap();
    drop(store);

    let reopened = EmbeddedStore::open_file(file(&path), limits).unwrap();
    assert_eq!(
        reopened.apply(insert("after-reopen")),
        Err(StoreError::Capacity)
    );
    let view = reopened.snapshot().unwrap();
    for absent in ["refused", "first", "second", "after-reopen"] {
        assert_eq!(view.get(&key(Family::State, absent)).unwrap(), None);
    }
    assert_eq!(
        view.get(&key(Family::State, "replacement")).unwrap(),
        Some(vec![5; 3000])
    );
}
