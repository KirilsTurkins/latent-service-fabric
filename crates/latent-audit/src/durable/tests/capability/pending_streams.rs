use super::*;
use latent_core::node_metadata::NodeMetadataOwner;

fn stream(operation: &str, id: &str) -> AuditOperationAttempt {
    let mut row = required();
    row.operation_id = id.into();
    let context = row.identities.capability.as_mut().unwrap();
    context.resource_class = AuditCapabilityResourceClass::Stream;
    context.capability = "latent:network/streams@0.1.0".into();
    context.operation = operation.into();
    context.provider_profile = "lsf-outbound-streams-v1".into();
    row
}

fn start(handle: &AuditHandle, row: &AuditOperationAttempt) -> AuditAttempt {
    let mut active = handle
        .reserve_control_critical(row)
        .unwrap()
        .begin()
        .blocking_wait()
        .unwrap();
    active.mutation_started().unwrap();
    active
}

#[test]
fn original_bank_retains_each_stream_attempt_and_refuses_exclusive_work_until_all_finish() {
    let directory = Directory::new();
    let path = directory.0.join("audit");
    let bank = NodeMetadataOwner::new(8 * 1024 * 1024).unwrap();
    let baseline = bank.occupied_bytes();
    let limits = AuditLimits {
        maximum_records: 64,
        ..Default::default()
    };
    let (handle, mut worker) =
        DirectoryPhase2AuditJournal::open_with_stream_observations(&path, limits, bank.clone())
            .unwrap();
    let first = stream("connect", "socket-a");
    let second = stream("connect", "socket-b");
    let readiness = stream("ready", "waiting-a");
    let mut clock = required();
    let context = clock.identities.capability.as_mut().unwrap();
    context.resource_class = AuditCapabilityResourceClass::Clock;
    context.capability = "latent:clock/monotonic@0.1.0".into();
    context.operation = "now-nanos".into();
    let connect = start(&handle, &first);
    let watch = start(&handle, &readiness);
    let other = start(&handle, &second);
    for incompatible in [required(), attempt()] {
        assert_eq!(
            handle
                .reserve_control_critical(&incompatible)
                .err()
                .unwrap()
                .message,
            "audit-critical-pending"
        );
    }
    let timer = start(&handle, &clock);
    assert_eq!(handle.snapshot().pending_attempts, 4);
    assert_eq!(
        handle
            .reserve_control_critical(&readiness)
            .err()
            .unwrap()
            .message,
        "audit-critical-pending"
    );
    let view = handle.pending_attempts().unwrap();
    assert_eq!(
        view.clone()
            .into_iter()
            .map(|p| p.sequence())
            .collect::<Vec<_>>(),
        vec![1, 2, 3, 4]
    );
    for (owner, row, expected) in [
        (other, &second, 5),
        (watch, &readiness, 6),
        (timer, &clock, 7),
        (connect, &first, 8),
    ] {
        let ack = owner
            .finish(terminal(row, AuditProviderOutcome::HostCompleted))
            .blocking_wait()
            .unwrap();
        assert_eq!(ack.sequence, expected);
    }
    assert_eq!(handle.snapshot().reserved_records, 0);
    handle.close();
    assert!(worker
        .join_until(Instant::now() + Duration::from_secs(5))
        .unwrap());
    drop(worker);
    drop(handle);
    assert!(bank.occupied_bytes() > baseline);
    drop(view);
    assert_eq!(bank.occupied_bytes(), baseline);

    // Reopen the mixed history with the ordinary single-attempt installation.
    let (handle, _worker) = open(&path, limits).unwrap();
    assert_eq!(handle.snapshot().retained_records, 8);
    let original = start(&handle, &first);
    assert_eq!(
        handle
            .reserve_control_critical(&readiness)
            .err()
            .unwrap()
            .message,
        "audit-critical-pending"
    );
    original
        .finish(terminal(&first, AuditProviderOutcome::HostCompleted))
        .blocking_wait()
        .unwrap();
}

#[test]
fn recovery_pairs_multiple_original_sequences_and_blocks_new_work_through_the_last_outcome() {
    let directory = Directory::new();
    let path = directory.0.join("audit");
    let limits = AuditLimits {
        maximum_records: 16,
        ..Default::default()
    };
    let connect = stream("connect", "socket-a");
    let readiness = stream("ready", "waiting-a");
    let mut store = store::Store::open(&path, limits).unwrap();
    for row in [&connect, &readiness] {
        store
            .append(
                row.scope.clone(),
                row.actor.clone(),
                AuditRecordData::Attempt(row.clone()),
            )
            .unwrap();
    }
    drop(store);
    let bank = NodeMetadataOwner::new(8 * 1024 * 1024).unwrap();
    let (handle, mut worker) =
        DirectoryPhase2AuditJournal::open_with_stream_observations(&path, limits, bank).unwrap();
    assert_eq!(handle.snapshot().reserved_records, 2);
    let rows = handle
        .pending_attempts()
        .unwrap()
        .into_iter()
        .collect::<Vec<_>>();
    assert_eq!(
        (rows[0].attempt(), rows[1].attempt()),
        (&connect, &readiness)
    );
    assert!(handle
        .reconcile(3, terminal(&readiness, AuditProviderOutcome::Unknown))
        .is_err());
    let first = handle
        .reconcile(2, terminal(&readiness, AuditProviderOutcome::Unknown))
        .unwrap()
        .blocking_wait()
        .unwrap();
    assert_eq!(first.sequence, 3);
    assert_eq!(
        handle
            .reserve_control_critical(&readiness)
            .err()
            .unwrap()
            .message,
        "audit-critical-pending"
    );
    handle
        .reconcile(1, terminal(&connect, AuditProviderOutcome::Unknown))
        .unwrap()
        .blocking_wait()
        .unwrap();
    assert_eq!(handle.snapshot().unknown_outcomes, 2);
    assert_eq!(handle.snapshot().reserved_bytes, 0);
    handle.close();
    assert!(worker
        .join_until(Instant::now() + Duration::from_secs(5))
        .unwrap());
    let store = store::Store::open(&path, limits).unwrap();
    assert_eq!(store.pending_count(), 0);
    assert_eq!(store.unknown, 2);
}
