//! Production dispatcher and protected state, with a delayed real broker acknowledgement.
use super::{proxy, support::*};
use latent_effects::{authority::DurableEffectAuthority, dispatch::Disposition};
use std::collections::BTreeSet;
use std::{sync::atomic::Ordering, time::Instant};

async fn held_sample(fixture: &Fixture, size: u64) -> serde_json::Value {
    let dispatch = fixture
        .owner
        .as_ref()
        .unwrap()
        .refresh_counts()
        .await
        .unwrap();
    let transport = fixture.publisher.snapshot();
    let pool = fixture.pools.snapshot().unwrap();
    assert_eq!(dispatch.durable.active, 1);
    assert_eq!(dispatch.durable.payload_bytes, size * 7);
    assert_eq!(dispatch.durable.pending, size - 1);
    assert_eq!(dispatch.durable.acknowledged, 0);
    assert_eq!(dispatch.accepted_effects, 1);
    assert_eq!(dispatch.live_tenants, 1);
    assert_eq!(dispatch.physical_owners, 1);
    assert_eq!(dispatch.quarantined_physical_owners, 0);
    assert_eq!(dispatch.command_owners, 0);
    assert!(!dispatch.quarantined && dispatch.failure.is_none());
    assert_eq!(transport.active_publishes, 1);
    assert_eq!(pool.running_requests, 1);
    assert_eq!(pool.pending_requests, 0);
    assert_eq!(pool.active_connections, 1);
    assert_eq!(pool.failed_cleanup, 0);
    serde_json::json!({
        "commands": size, "pending": dispatch.durable.pending,
        "active": dispatch.durable.active, "payloadBytes": dispatch.durable.payload_bytes,
        "liveWorkers": dispatch.live_workers, "retainedAttemptBytes": dispatch.retained_attempt_bytes,
        "physicalOwners": dispatch.physical_owners, "activePublishes": transport.active_publishes,
        "connections": pool.connections, "runningRequests": pool.running_requests,
        "metadataBytes": pool.metadata_bytes, "claims": dispatch.claims,
    })
}

async fn drained(
    fixture: &Fixture,
    allow_retry: bool,
) -> latent_effects::runtime::DispatcherSnapshot {
    let owner = fixture.owner.as_ref().unwrap();
    tokio::time::timeout(WATCHDOG, async {
        loop {
            let state = owner.refresh_counts().await.unwrap();
            let pending_retry = if allow_retry {
                state.durable.retry_scheduled
            } else {
                0
            };
            if state.durable.acknowledged + pending_retry == 32
                && state.accepted_effects == 0
                && state.physical_owners == 0
            {
                break state;
            }
            tokio::time::sleep(std::time::Duration::from_millis(5)).await;
        }
    })
    .await
    .expect("backlog did not retire")
}

async fn hold_backlog(
    fixture: &Fixture,
    proxy: &proxy::Proxy,
) -> (Vec<DurableEffectAuthority>, Vec<serde_json::Value>, Instant) {
    let owner = fixture.owner.as_ref().unwrap();
    let first = fixture.commit("backlog-1").await;
    owner.resume().unwrap();
    tokio::time::timeout(WATCHDOG, proxy.seen.notified())
        .await
        .unwrap();
    let held = Instant::now();
    let mut effects = vec![first];
    let mut samples = vec![held_sample(fixture, 1).await];
    for size in [8, 32] {
        while effects.len() < size {
            let key = format!("backlog-{}", effects.len() + 1);
            effects.push(fixture.commit(&key).await);
        }
        let sample = held_sample(fixture, u64::try_from(size).unwrap()).await;
        for metric in [
            "liveWorkers",
            "retainedAttemptBytes",
            "connections",
            "runningRequests",
            "claims",
            "metadataBytes",
        ] {
            assert_eq!(
                sample[metric], samples[0][metric],
                "{metric} grew with backlog"
            );
        }
        samples.push(sample);
    }
    assert_eq!(control("info")["state"]["messages"], 1);
    (effects, samples, held)
}

async fn retry_plan(
    fixture: &Fixture,
    effects: &[DurableEffectAuthority],
    interrupted: u64,
) -> (u64, BTreeSet<String>) {
    let mut due = 0;
    let mut retrying = BTreeSet::new();
    for effect in effects {
        let record = fixture.record(effect).await;
        assert_eq!(record.attempts(), 1);
        if record.disposition() == Disposition::RetryScheduled {
            assert_eq!(record.latest().unwrap().disposition, Disposition::Uncertain);
            due = due.max(record.retry_at_millis());
            assert!(retrying.insert(effect.link().effect.clone()));
        } else {
            assert_eq!(record.disposition(), Disposition::ProviderAcknowledged);
        }
    }
    assert_eq!(u64::try_from(retrying.len()).unwrap(), interrupted);
    assert!(due > fixture.clock.0.load(Ordering::Acquire));
    (due, retrying)
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "requires tools/run_nats_deferred_tests.py owned pinned real JetStream"]
async fn real_deferred_held_ack_bounds_backlog_then_drains_each_committed_intent() {
    let qualification: latent_nats::deferred::JetStreamQualification =
        serde_json::from_value(control("reset")).unwrap();
    let stream = format!("DURABLE@{}:", qualification.stream_created);
    let proxy = proxy::Proxy::new(config()).await;
    proxy.mode.store(proxy::HOLD_ACK, Ordering::Release);
    let fixture = Fixture::new(proxy.config.clone(), qualification).await;
    let (effects, samples, held) = hold_backlog(&fixture, &proxy).await;
    let hold_time = held.elapsed();
    let draining = Instant::now();
    proxy.mode.store(proxy::HEALTHY, Ordering::Release);
    proxy.release.notify_one();
    tokio::time::timeout(WATCHDOG, proxy.forwarded.notified())
        .await
        .unwrap();
    // Each proxy connection has a fixed 128-frame ceiling. Its closure can
    // interrupt a send. Keep the fixture clock fixed until all original
    // attempts have settled; only a durable retry record can advance it.
    let first_pass = drained(&fixture, true).await;
    let first_pass_time = draining.elapsed();
    let interrupted = first_pass.durable.retry_scheduled;
    let cuts = proxy.frame_limit_closes.load(Ordering::Acquire);
    assert!(cuts > 0 && interrupted > 0);
    assert_eq!(interrupted, u64::try_from(cuts).unwrap());
    assert_eq!(
        interrupted,
        fixture.publisher.snapshot().uncertain_publishes
    );
    let (due, retrying) = retry_plan(&fixture, &effects, interrupted).await;
    let before_retry = control("info")["state"]["messages"].as_u64().unwrap();
    assert!((first_pass.durable.acknowledged..=32).contains(&before_retry));
    let recovery = Instant::now();
    fixture.clock.0.store(due, Ordering::Release);
    let report = drained(&fixture, false).await;
    let retry_time = recovery.elapsed();
    let drain_time = draining.elapsed();
    assert_eq!(report.durable.pending, 0);
    assert_eq!(report.durable.active, 0);
    assert_eq!(report.durable.uncertain, 0);
    assert_eq!(report.durable.retry_scheduled, 0);
    assert_eq!(report.quarantined_physical_owners, 0);
    assert_eq!(report.live_tenants, 0);
    let transport = fixture.publisher.snapshot();
    assert_eq!(transport.active_publishes, 0);
    assert_eq!(transport.uncertain_publishes, interrupted);
    assert_eq!(transport.acknowledged_publishes, 32);
    assert_eq!(fixture.pools.snapshot().unwrap().running_requests, 0);
    let mut sequences = BTreeSet::new();
    let mut duplicate_acks = 0u64;
    for effect in &effects {
        let record = fixture.record(effect).await;
        assert_eq!(record.disposition(), Disposition::ProviderAcknowledged);
        let retried = retrying.contains(&effect.link().effect);
        assert_eq!(record.attempts(), if retried { 2 } else { 1 });
        let receipt = record
            .latest()
            .unwrap()
            .provider_receipt
            .as_deref()
            .unwrap();
        let (position, duplicate) = receipt
            .strip_prefix(&stream)
            .unwrap()
            .split_once(":duplicate=")
            .unwrap();
        assert!(sequences.insert(position.parse::<u64>().unwrap()));
        match duplicate {
            "1" if retried => duplicate_acks += 1,
            "0" => (),
            _ => panic!("unexpected duplicate acknowledgement"),
        }
    }
    assert_eq!(sequences, (1..=32).collect());
    assert_eq!(
        before_retry,
        first_pass.durable.acknowledged + duplicate_acks
    );
    assert_eq!(control("info")["state"]["messages"], 32);
    fixture.finish().await;
    proxy.close().await;
    println!(
        "{}",
        serde_json::json!({
            "schemaVersion": "latent.jetstream-backlog.v1",
            "samples": samples, "heldMicros": hold_time.as_micros(), "drainMicros": drain_time.as_micros(),
            "originalAttemptsMicros": first_pass_time.as_micros(), "retryMicros": retry_time.as_micros(),
            "messagesBeforeRetry": before_retry, "connectionsCut": cuts, "duplicateAcks": duplicate_acks,
            "acknowledged": report.durable.acknowledged, "uncertain": transport.uncertain_publishes,
            "connectionAttempts": transport.connection_attempts, "connectionReuses": transport.connection_reuses,
            "remainingOwners": report.physical_owners, "retired": true,
        })
    );
}
