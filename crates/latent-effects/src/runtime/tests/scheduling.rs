use super::*;

#[tokio::test]
async fn indexed_hot_tenant_backlog_does_not_starve_cold_tenant_or_allocate_backlog_workers() {
    let fixture = Fixture::new().await;
    for index in 1..=40 {
        fixture
            .seed(index, "hot-tenant", "old-publication", profile("test.v1"))
            .await;
    }
    let cold = fixture
        .seed(41, "cold-tenant", "new-publication", profile("test.v1"))
        .await;
    let (adapter, mut entered) = Adapter::new("test.v1", Some("hot-tenant"));
    let started = std::time::Instant::now();
    let mut dispatcher = fixture
        .start(config(), vec![adapter.clone()], None)
        .await
        .unwrap();
    let first = event(&mut entered).await;
    let second = event(&mut entered).await;
    let hot = if first.ticket.is_some() {
        first
    } else {
        second
    };
    wait_disposition(&fixture, &cold, Disposition::ProviderAcknowledged).await;
    let independent = started.elapsed();
    assert_eq!(adapter.sent.load(Ordering::SeqCst), 2);
    let snapshot = dispatcher.refresh_counts().await.unwrap();
    assert_eq!(snapshot.durable.pending, 39);
    assert_eq!(snapshot.durable.active, 1);
    assert_eq!(snapshot.durable.acknowledged, 1);
    assert_eq!(snapshot.accepted_effects, 1);
    assert_eq!(snapshot.live_tenants, 1);
    assert_eq!(snapshot.live_workers, 3);
    assert!(snapshot.retained_attempt_bytes < 2 * DispatcherConfig::ATTEMPT_BYTES);
    dispatcher.close();
    adapter.gates.release(hot.ticket.unwrap()).unwrap();
    assert!(
        dispatcher
            .shutdown(Instant::now() + WATCHDOG)
            .await
            .unwrap()
            .clean
    );
    assert_eq!(adapter.sent.load(Ordering::SeqCst), 2);
    assert_eq!(adapter.physical.load(Ordering::SeqCst), 0);
    fixture.finish().await;
    println!(
        "{}",
        serde_json::json!({
            "schemaVersion": "latent.dispatch-tenant-progress.v1",
            "fromStartupToIndependentAckMicros": independent.as_micros(),
            "heldTenant": {"active": snapshot.durable.active, "pending": snapshot.durable.pending},
            "acknowledged": snapshot.durable.acknowledged,
            "workers": snapshot.live_workers, "retainedAttemptBytes": snapshot.retained_attempt_bytes,
            "liveTenants": snapshot.live_tenants, "claims": snapshot.claims,
            "accepted": snapshot.accepted_effects, "retired": true,
        })
    );
}

#[tokio::test]
async fn exact_retained_profile_inventory_blocks_missing_decoder_without_redirecting() {
    let fixture = Fixture::new().await;
    let old = fixture
        .seed(1, "tenant-a", "old-publication", profile("old.v1"))
        .await;
    let new = fixture
        .seed(2, "tenant-a", "new-publication", profile("new.v1"))
        .await;
    let (new_adapter, mut entered) = Adapter::new("new.v1", None);
    let mut dispatcher = fixture
        .start(config(), vec![new_adapter.clone()], None)
        .await
        .unwrap();
    event(&mut entered).await;
    wait_disposition(&fixture, &old, Disposition::PolicyBlocked).await;
    wait_disposition(&fixture, &new, Disposition::ProviderAcknowledged).await;
    let first = dispatcher
        .required_profile_page(None, 1, 4096)
        .await
        .unwrap();
    assert_eq!(first.rows.len(), 1);
    assert_eq!(first.rows[0].profile, profile("old.v1"));
    assert_eq!(first.rows[0].command, old.link().command);
    assert_eq!(first.rows[0].namespace_incarnation, 7);
    assert!(first.rows[0].unresolved);
    let second = dispatcher
        .required_profile_page(first.resume, 1, 4096)
        .await
        .unwrap();
    assert_eq!(second.rows[0].profile, profile("new.v1"));
    assert_eq!(new_adapter.sent.load(Ordering::SeqCst), 1);
    assert!(
        dispatcher
            .shutdown(Instant::now() + WATCHDOG)
            .await
            .unwrap()
            .clean
    );
    fixture.finish().await;
}

#[tokio::test]
async fn compatible_retained_decoders_dispatch_old_and_new_publications_without_reinterpreting_payloads(
) {
    let fixture = Fixture::new().await;
    let old = fixture
        .seed(1, "tenant-a", "old-publication", profile("old.v1"))
        .await;
    let new = fixture
        .seed(2, "tenant-a", "new-publication", profile("new.v1"))
        .await;
    let (old_adapter, mut old_entered) = Adapter::new("old.v1", None);
    let (new_adapter, mut new_entered) = Adapter::new("new.v1", None);
    let mut dispatcher = fixture
        .start(
            config(),
            vec![old_adapter.clone(), new_adapter.clone()],
            None,
        )
        .await
        .unwrap();
    assert_eq!(event(&mut old_entered).await.effect, old.link().effect);
    assert_eq!(event(&mut new_entered).await.effect, new.link().effect);
    wait_disposition(&fixture, &old, Disposition::ProviderAcknowledged).await;
    wait_disposition(&fixture, &new, Disposition::ProviderAcknowledged).await;
    let retained = fixture.record(&old).await.authority().unwrap();
    assert_eq!(retained.scope().publication, "old-publication");
    assert_eq!(retained.link().command, "command-1");
    assert_eq!(retained.link().commit, "commit-1");
    assert_eq!(retained.payload_digest(), old.payload_digest());
    assert!(
        dispatcher
            .shutdown(Instant::now() + WATCHDOG)
            .await
            .unwrap()
            .clean
    );
    fixture.finish().await;
}

#[tokio::test]
async fn pause_and_current_revocation_prevent_claim_without_refunding_unrelated_live_work() {
    let fixture = Fixture::new().await;
    let authority = fixture
        .seed(1, "tenant-a", "publication", profile("test.v1"))
        .await;
    let (adapter, _entered) = Adapter::new("test.v1", None);
    let mut dispatcher = fixture
        .start(
            DispatcherConfig {
                start_paused: true,
                ..config()
            },
            vec![adapter.clone()],
            None,
        )
        .await
        .unwrap();
    assert_eq!(
        fixture.record(&authority).await.disposition(),
        Disposition::Pending
    );
    let paused = dispatcher.snapshot().unwrap();
    assert_eq!(paused.claims, 0);
    assert_eq!(paused.retained_attempt_bytes, 0);
    assert!(paused.live_workers > 0);
    let mut revoked = rule("tenant-a", "publication", profile("test.v1"));
    revoked.policy_revision = 2;
    revoked.enabled = false;
    fixture.authority.publish(revoked).unwrap();
    dispatcher.resume().unwrap();
    wait_disposition(&fixture, &authority, Disposition::PolicyBlocked).await;
    assert_eq!(adapter.sent.load(Ordering::SeqCst), 0);
    assert_eq!(dispatcher.snapshot().unwrap().physical_owners, 0);
    assert_eq!(dispatcher.snapshot().unwrap().claims, 0);
    dispatcher.pause();
    fixture.clock.continuous.store(false, Ordering::SeqCst);
    assert_eq!(
        dispatcher.resume(),
        Err(DispatcherError::Authority(
            AuthorityError::ClockDiscontinuity
        ))
    );
    assert!(dispatcher.snapshot().unwrap().paused);
    fixture.clock.continuous.store(true, Ordering::SeqCst);
    assert!(
        dispatcher
            .shutdown(Instant::now() + WATCHDOG)
            .await
            .unwrap()
            .clean
    );
    fixture.finish().await;
}

#[tokio::test]
async fn publication_inventory_continues_only_from_an_authorized_original_effect() {
    use latent_state::embedded::StoreError;

    let fixture = Fixture::new().await;
    for index in 1..=40 {
        let (tenant, publication) = match index % 4 {
            1 => ("tenant-a", "other-publication"),
            3 => ("tenant-b", "retiring-publication"),
            _ => ("tenant-a", "retiring-publication"),
        };
        fixture
            .seed(index, tenant, publication, profile("test.v1"))
            .await;
    }
    fixture
        .store
        .with_store(StoreIoKind::RecoveryRead, 1024 * 1024, move |store| {
            let view = store.snapshot()?;
            let page = |after: Option<&str>| {
                DispatchCatalog::publication_effect_page(
                    &view,
                    "tenant-a",
                    "orders",
                    7,
                    "retiring-publication",
                    after,
                    &mut || Ok(()),
                )
            };
            let first = page(None)?;
            assert_eq!(first.effects.len(), 16);
            for (index, effect) in (2..=32).step_by(2).zip(&first.effects) {
                assert_eq!(effect.effect_id, format!("{index:064x}"));
                assert_eq!(effect.disposition, Disposition::Pending);
                assert_eq!(effect.command_id, format!("command-{index}"));
            }
            assert_eq!(
                first.after_effect.as_deref(),
                Some(first.effects[15].effect_id.as_str())
            );
            let second = page(first.after_effect.as_deref())?;
            assert_eq!(second.effects.len(), 4);
            assert_eq!(second.effects[0].effect_id, format!("{:064x}", 34));
            assert!(second.after_effect.is_none());
            assert!(matches!(
                page(Some(&format!("{:064x}", 3))),
                Err(StoreError::Conflict)
            ));
            assert!(matches!(
                page(Some(&format!("{:064x}", 1))),
                Err(StoreError::Conflict)
            ));
            Ok(())
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap();
    fixture.finish().await;
}

#[tokio::test]
async fn periodic_counts_refresh_after_publication_and_do_not_affect_explicit_reads() {
    let fixture = Fixture::new().await;
    let mut observation = store::periodic_counts(&fixture.store, None).await.unwrap();
    // Mark this sample to distinguish reuse from a second traversal.
    observation.counts.blocked = 7;
    let reused = store::periodic_counts(&fixture.store, Some(observation))
        .await
        .unwrap();
    assert_eq!(reused.counts.blocked, 7);
    assert_eq!(store::counts(&fixture.store).await.unwrap().blocked, 0);
    fixture
        .seed(1, "tenant-a", "publication", profile("test.v1"))
        .await;
    let updated = store::periodic_counts(&fixture.store, Some(reused))
        .await
        .unwrap();
    assert_eq!(updated.counts.pending, 1);
    assert_eq!(updated.counts, store::counts(&fixture.store).await.unwrap());
    fixture.finish().await;
}

#[tokio::test]
async fn backlogged_receipts_progress_without_an_external_refresh_per_send() {
    #[cfg(feature = "measurement-stages")]
    let trace =
        std::env::var_os("LSF_EFFECT_TIMINGS").as_deref() == Some(std::ffi::OsStr::new("1"));
    #[cfg(feature = "measurement-stages")]
    if trace {
        assert!(latent_core::measurement::begin(1, 8192));
    }
    let fixture = Fixture::new().await;
    let (adapter, mut entered) = Adapter::new("test.v1", None);
    const ROWS: u64 = 32;
    let mut ids = std::collections::BTreeSet::new();
    for index in 1..=ROWS {
        let tenant = if index % 2 == 0 {
            "tenant-a"
        } else {
            "tenant-b"
        };
        let seeded = fixture
            .seed(index, tenant, "publication", profile("test.v1"))
            .await;
        assert!(ids.insert(seeded.link().effect.clone()));
    }
    // A fixed age exercises the wall-clock delta independently of elapsed
    // worker timings. Hold it constant throughout this controlled drain.
    fixture.clock.millis.store(125, Ordering::SeqCst);
    let before = store::periodic_counts(&fixture.store, None).await.unwrap();
    assert_eq!(before.counts.pending, ROWS);
    let started = Instant::now();
    let mut owner = fixture
        .start(DispatcherConfig::default(), vec![adapter.clone()], None)
        .await
        .unwrap();
    let mut arrivals = Vec::new();
    for _ in 0..ROWS {
        let next = event(&mut entered).await;
        arrivals.push(started.elapsed().as_micros());
        assert!(ids.remove(&next.effect));
    }
    assert!(ids.is_empty());
    with_watchdog(WATCHDOG, async {
        while owner.snapshot().unwrap().accepted_effects != 0 {
            tokio::task::yield_now().await;
        }
    })
    .await;
    let drain = started.elapsed();
    let final_counts = owner.refresh_counts().await.unwrap();
    assert_eq!(final_counts.durable.pending, 0);
    assert_eq!(final_counts.durable.active, 0);
    assert_eq!(final_counts.durable.acknowledged, ROWS);
    assert_eq!(final_counts.claims, ROWS);
    assert_eq!(final_counts.retained_attempt_bytes, 0);
    assert_eq!(adapter.sent.load(Ordering::SeqCst), ROWS as usize);
    assert_eq!(adapter.physical.load(Ordering::SeqCst), 0);
    assert!(
        owner
            .shutdown(Instant::now() + WATCHDOG)
            .await
            .unwrap()
            .clean
    );
    let mut current = store::periodic_counts(&fixture.store, Some(before))
        .await
        .unwrap();
    assert_eq!(current.counts, final_counts.durable);
    if std::env::var_os("LSF_EFFECT_TIMINGS").is_some() {
        let start = Instant::now();
        for _ in 0..32 {
            assert_eq!(store::counts(&fixture.store).await.unwrap(), current.counts);
        }
        let fresh = start.elapsed();
        let start = Instant::now();
        for _ in 0..32 {
            current = store::periodic_counts(&fixture.store, Some(current))
                .await
                .unwrap();
            assert_eq!(current.counts, final_counts.durable);
        }
        println!(
            "32 observations fresh={fresh:?} unchanged={:?}",
            start.elapsed()
        );
    }
    fixture.finish().await;
    println!(
        "{}",
        serde_json::json!({"acknowledged":ROWS,"first_us":arrivals[0],
        "last_us":arrivals.last(),"drain_us":drain.as_micros()})
    );
    #[cfg(feature = "measurement-stages")]
    if trace {
        effect_timings(ROWS);
    }
}

#[cfg(feature = "measurement-stages")]
fn effect_timings(rows: u64) {
    use std::collections::{BTreeMap, BTreeSet};

    let mut buffer = Vec::new();
    latent_core::measurement::write(&mut buffer).unwrap();
    let raw = String::from_utf8(buffer).unwrap();
    let mut lines = raw.lines();
    let header = lines.next().unwrap();
    println!("{header}");
    let mut phases: BTreeMap<&str, Vec<u64>> = BTreeMap::new();
    let mut owners = BTreeSet::new();
    for line in lines {
        let fields: Vec<_> = line.split('\t').collect();
        if fields[3].starts_with("Effect") {
            owners.insert(fields[0]);
            phases
                .entry(fields[3])
                .or_default()
                .push(fields[5].parse().unwrap());
        }
    }
    // A nonblocking observer may drop records. Keep the loss count visible
    // and never fill in a time for an attempt that did not emit one.
    if header == "lsf.stages.v1\t1\t0\t0\t0" {
        assert_eq!(owners.len() as u64, rows);
        assert!(phases["EffectDueLag"].iter().all(|&lag| lag == 25_000_000));
        for stage in [
            "EffectDispatch",
            "EffectDueLag",
            "EffectClaim",
            "EffectAdmit",
            "EffectDelivery",
            "EffectReceipt",
            "EffectPersist",
        ] {
            assert_eq!(phases[stage].len() as u64, rows);
        }
    }
    for (stage, mut values) in phases {
        values.sort_unstable();
        let count = values.len();
        let percentile = |p: usize| values[(count * p).div_ceil(100) - 1];
        println!(
            "{stage} count={count} p50_ns={} p95_ns={} p99_ns={}",
            percentile(50),
            percentile(95),
            percentile(99)
        );
    }
}
