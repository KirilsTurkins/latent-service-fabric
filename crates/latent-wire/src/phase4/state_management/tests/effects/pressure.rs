//! Exercise the public management adapters with both the engine and the
//! ordinary IO and memory partitions full. There is one real writer.
use super::super::{dispatcher::control, recovery};
use super::{
    fixture::{admission, setup_fixture, FixtureEffect},
    *,
};
use latent_commit::atomic::{
    AdmissionDecision, AdmittedCommand, AtomicError, CommandTime, CompleteEnvelope,
    PreparedAdmission, PreparedDisposition,
};
use latent_effects::authority::EffectAuthorityOwner;
use latent_rpc::control::v1::dispatcher_service_server::DispatcherService;
use latent_state::{
    embedded::StoreLogicalCapacity,
    store_io::{StoreIoError, StoreIoKind},
};
use std::time::Instant;

const OPERATION: &str = "terminate-at-capacity";

async fn capacity(fixture: &Fixture) -> StoreLogicalCapacity {
    fixture
        .store
        .with_store(StoreIoKind::RecoveryRead, 4096, |engine| {
            engine.logical_capacity()
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap()
}

async fn prepare(
    pressure: StoreIoError,
    limit: Option<StoreLogicalCapacity>,
) -> (FixtureEffect, c::EffectManagementPlan, AdmittedCommand) {
    let owner = recovery::capacity_owner();
    let mut io = recovery::io_limits(pressure);
    // The dispatcher pins one ordinary accepted job for its entire life,
    // in addition to the three IO owners held by the pressure schedule.
    io.accepted_jobs += 1;
    let fixture = Fixture::configured(true, Some(io), owner.clone(), None, limit).await;
    let authority = EffectAuthorityOwner::new(16, 4, 100).unwrap();
    let mut effect = setup_fixture(fixture, authority, None, false, false).await;
    recovery::install(&mut effect.fixture, owner);
    let response = effect
        .fixture
        .backend
        .execute_state(operator("alice"), effect.request(OPERATION).into())
        .await
        .unwrap();
    let plan = planned(&response);
    assert_eq!(plan.dispatch_attempt, 0);
    drop(response);
    // Keep an unrelated caller's live claim and prepaid recovery budget in
    // the table. The operator cannot reclaim either to make space.
    let mut input = admission(&effect.fixture.backend.0.bindings[0]);
    input.key.client_key = "original-live-claim".into();
    let claim = effect
        .fixture
        .store
        .with_store(StoreIoKind::Write, 1024 * 1024, move |engine| {
            let now = CommandTime {
                unix_millis: 103,
                continuity_proven: true,
            };
            let AdmissionDecision::New(prepared) =
                PreparedAdmission::prepare(&engine.snapshot()?, input, now, |_, _| Ok(())).unwrap()
            else {
                panic!("distinct command expected")
            };
            Ok(prepared.publish(engine, || Ok(())).unwrap())
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap();
    (effect, plan, claim)
}

async fn finish_original(fixture: &Fixture, claim: AdmittedCommand) {
    fixture
        .store
        .with_store(StoreIoKind::Write, 1024 * 1024, move |engine| {
            let result = CompleteEnvelope::rejection(
                &engine.snapshot()?,
                claim,
                "rejected".into(),
                fixture::value(b"rejected original"),
                CommandTime {
                    unix_millis: 104,
                    continuity_proven: true,
                },
            )
            .unwrap();
            assert!(matches!(
                result.publish(engine, |effects| {
                    assert!(effects.is_empty());
                    Ok(())
                }),
                PreparedDisposition::Confirmed { .. }
            ));
            Ok(())
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap();
}

async fn ordinary_admission_is_full(fixture: &Fixture, original: StoreLogicalCapacity) {
    let mut input = admission(&fixture.backend.0.bindings[0]);
    input.key.client_key = "refused-at-capacity".into();
    fixture
        .store
        .with_store(StoreIoKind::Write, 1024 * 1024, move |engine| {
            let now = CommandTime {
                unix_millis: 103,
                continuity_proven: true,
            };
            let AdmissionDecision::New(prepared) =
                PreparedAdmission::prepare(&engine.snapshot()?, input, now, |_, _| Ok(())).unwrap()
            else {
                panic!("distinct command expected")
            };
            assert!(matches!(
                prepared.publish(engine, || panic!("limit must precede acceptance")),
                Err(AtomicError::Limit)
            ));
            assert_eq!(engine.logical_capacity()?, original);
            Ok(())
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap();
}

fn assert_audit_drained(fixture: &Fixture) {
    assert_eq!(
        fixture
            .audit
            .as_ref()
            .unwrap()
            .0
            .snapshot()
            .reserved_records,
        0
    );
}

async fn inspect(
    adapter: &crate::phase4::Phase4ServiceAdapter,
    effect: &FixtureEffect,
    full: StoreLogicalCapacity,
) -> u128 {
    let fixture = &effect.fixture;
    let native = &fixture.admission.native;
    let start = Instant::now();
    let status = adapter
        .inspect_dispatcher(operator("alice").request(c::InspectDispatcherRequest {
            profile: Some(contract::current_profile()),
            scope: c::DispatcherScope::Node as i32,
        }))
        .await
        .unwrap();
    let status_ns = start.elapsed().as_nanos();
    let dispatcher = status.get_ref().dispatcher.as_ref().unwrap();
    assert!(dispatcher.paused && dispatcher.live_workers > 0);
    assert_eq!(dispatcher.pending_effects, 1);
    assert_eq!(native.snapshot().unwrap().recovery.slots, 1);
    drop(status);
    let extra = effect.request("unfunded-effect-plan");
    let refused = adapter
        .plan_effect_mutation(operator("alice").request(extra))
        .await;
    assert_eq!(
        refused.err().unwrap().code(),
        tonic::Code::ResourceExhausted
    );
    assert_eq!(capacity(fixture).await, full);
    assert_audit_drained(fixture);
    status_ns
}

async fn pause(
    adapter: &crate::phase4::Phase4ServiceAdapter,
    effect: &FixtureEffect,
    full: StoreLogicalCapacity,
) -> (u128, StoreLogicalCapacity) {
    let fixture = &effect.fixture;
    let request = control(
        &effect.dispatcher,
        "pause-at-capacity",
        c::DispatcherAction::Pause,
    );
    let start = Instant::now();
    let response = adapter
        .control_dispatcher(operator("alice").request(request.clone()))
        .await
        .unwrap();
    let pause_ns = start.elapsed().as_nanos();
    assert!(response.get_ref().published && response.get_ref().paused);
    assert_eq!(
        response.get_ref().audit_ack.as_ref().unwrap().status,
        c::AuditAckStatus::Durable as i32
    );
    let pause_receipt = response.get_ref().receipt.clone().unwrap();
    drop(response);
    let lookup = c::GetDispatcherOperationRequest {
        original: Some(request),
    };
    let found = adapter
        .get_dispatcher_operation(operator("alice").request(lookup.clone()))
        .await
        .unwrap();
    assert_eq!(found.get_ref().receipt.as_ref(), Some(&pause_receipt));
    drop(found);
    assert_eq!(
        adapter
            .get_dispatcher_operation(operator("bob").request(lookup))
            .await
            .err()
            .unwrap()
            .code(),
        tonic::Code::NotFound
    );
    assert_audit_drained(fixture);
    let paused = capacity(fixture).await;
    assert_eq!(paused.rows, paused.row_limit);
    assert!(paused.charged_bytes > full.ordinary_byte_limit);
    let denied = control(
        &effect.dispatcher,
        "resume-without-margin",
        c::DispatcherAction::Resume,
    );
    assert_eq!(
        adapter
            .control_dispatcher(operator("alice").request(denied))
            .await
            .err()
            .unwrap()
            .code(),
        tonic::Code::ResourceExhausted
    );
    assert_audit_drained(fixture);
    assert_eq!(capacity(fixture).await, paused);
    assert!(effect.dispatcher.snapshot().unwrap().paused);
    (pause_ns, paused)
}

async fn terminate(
    adapter: &crate::phase4::Phase4ServiceAdapter,
    fixture: &Fixture,
    plan: c::EffectManagementPlan,
) -> (u128, u128) {
    let start = Instant::now();
    let response = adapter
        .mutate_state(operator("alice").request(mutation(fixture, plan.clone())))
        .await
        .unwrap();
    let terminate_ns = start.elapsed().as_nanos();
    assert_eq!(
        response.get_ref().audit_ack.as_ref().unwrap().status,
        c::AuditAckStatus::Durable as i32
    );
    assert!(!response.get_ref().replayed);
    let receipt = response.get_ref().receipt.clone().unwrap();
    let fact = receipt.effect.as_ref().unwrap();
    assert_eq!(
        fact.fact,
        c::EffectManagementFact::AdministratorTerminated as i32
    );
    assert_eq!(
        fact.after,
        latent_rpc::transaction::v1::EffectDisposition::AdministrativelyTerminated as i32
    );
    assert!(fact.provider_receipt.is_none());
    drop(response);
    let start = Instant::now();
    let response = adapter
        .get_state_operation_receipt(operator("alice").request(
            c::GetStateOperationReceiptRequest {
                namespace: Some(fixture.target()),
                operation_id: OPERATION.into(),
                original_effect_plan: Some(plan),
            },
        ))
        .await
        .unwrap();
    let receipt_ns = start.elapsed().as_nanos();
    assert_eq!(response.get_ref().receipt.as_ref(), Some(&receipt));
    drop(response);
    (terminate_ns, receipt_ns)
}

async fn recover(
    effect: &FixtureEffect,
    plan: c::EffectManagementPlan,
    pressure: StoreIoError,
    full: StoreLogicalCapacity,
) {
    let fixture = &effect.fixture;
    let native = &fixture.admission.native;
    let adapter = crate::phase4::Phase4ServiceAdapter::with_services(
        Arc::new(fixture.backend.clone()),
        crate::management::ManagementLimits::default(),
        crate::phase4::Phase4Services {
            principals: Arc::new(crate::invocation::LocalPrincipalPolicy),
            management: Arc::clone(&fixture.backend.0.services.authorization),
            clock: Arc::new(latent_core::SystemActivationClock),
        },
    )
    .unwrap();
    let status_ns = inspect(&adapter, effect, full).await;
    let (pause_ns, paused) = pause(&adapter, effect, full).await;
    let (terminate_ns, receipt_ns) = terminate(&adapter, fixture, plan).await;
    let after = capacity(fixture).await;
    assert!(after.charged_bytes < full.charged_bytes);
    let snapshot = fixture.store.snapshot().unwrap();
    assert_eq!(snapshot.active_reads, 2);
    assert_eq!(native.snapshot().unwrap().recovery.slots, 0);
    let physical = fixture.store.file_capacity().unwrap();
    println!(
        "{}",
        serde_json::json!({
            "pressure":format!("{pressure:?}"), "fullRows":full.rows, "fullBytes":full.charged_bytes,
            "pausedRows":paused.rows, "pausedBytes":paused.charged_bytes,
            "remainingBytes":after.charged_bytes, "fileBytes":physical.observed_bytes,
            "fileLimit":physical.limit_bytes,
            "statusNs":status_ns, "pauseNs":pause_ns, "terminateNs":terminate_ns, "receiptNs":receipt_ns,
        })
    );
}

#[tokio::test]
async fn authenticated_status_pause_and_original_disposition_at_full_engine_and_io_capacity() {
    // Calibrate using real admitted rows, with no synthetic filler. Open three
    // independent installations with these limits in their original profile.
    let (mut reference, _, original) = prepare(StoreIoError::QueueFull, None).await;
    let high_water = capacity(&reference.fixture).await;
    finish_original(&reference.fixture, original).await;
    reference.finish().await;
    for pressure in [
        StoreIoError::QueueFull,
        StoreIoError::AcceptedFull,
        StoreIoError::ByteBudget,
    ] {
        let (mut effect, plan, claim) = prepare(pressure, Some(high_water)).await;
        let full = capacity(&effect.fixture).await;
        assert_eq!(
            (full.rows, full.charged_bytes),
            (full.ordinary_row_limit, full.ordinary_byte_limit)
        );
        ordinary_admission_is_full(&effect.fixture, full).await;
        Box::pin(recovery::saturated(
            &effect.fixture,
            pressure,
            false,
            recover(&effect, plan, pressure, full),
        ))
        .await;
        finish_original(&effect.fixture, claim).await;
        effect.finish().await;
        assert!(effect
            .fixture
            .admission
            .native
            .snapshot()
            .unwrap()
            .physically_retired());
    }
}
