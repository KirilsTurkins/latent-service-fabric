use super::*;
use crate::broker::diagnostics::{BindingState, TenantUsage};
use latent_core::TenantId;

#[test]
fn scoped_runtime_samples_sum_live_owners_but_keep_the_largest_single_root_peak() {
    use latent_core::activation_runtime::{ActivationRuntime, OwnerKind, RuntimeLimits};
    use latent_core::{
        ActivationBudget, BudgetProfile, ClockSample, DelegationLimits, EffectiveActivationBudget,
    };

    struct Active;
    impl latent_core::BudgetCancellationProbe for Active {
        fn is_cancelled(&self) -> bool {
            false
        }
        fn cancelled(&self) -> latent_core::BoxFuture<'_, ()> {
            Box::pin(std::future::pending())
        }
        fn mark_terminal(&self) {}
    }

    let f = Fixture::new(CapabilityBrokerLimits {
        maximum_sessions: 3,
        maximum_sessions_per_tenant: Some(2),
        ..Default::default()
    });
    let open = |id| {
        let (mut request, mut control) = f.request(id);
        let limits = &request.budget;
        let grant = EffectiveActivationBudget::admit_profile_at(
            BudgetProfile::Phase3,
            limits,
            limits,
            limits,
            None,
            ClockSample::system_now(),
        )
        .unwrap();
        let budget = ActivationBudget::with_profile(grant, BudgetProfile::Phase3).unwrap();
        budget
            .enable_descendants(DelegationLimits::default(), std::sync::Arc::new(Active))
            .unwrap();
        control.budget = budget.clone();
        request.activation.deadline_unix_millis = budget.deadline().unix_millis();
        let session = f.session(&request, &control);
        let runtime = ActivationRuntime::new(
            budget,
            RuntimeLimits {
                tasks: 2,
                executors: 0,
                queued_work: 0,
                waits: 0,
                timers: 0,
                results: 0,
                native_owners: 0,
            },
        )
        .unwrap();
        (session, runtime)
    };
    let first = open("runtime-first");
    let second = open("runtime-second");
    let sample = |tenant: &str| {
        f.broker
            .inspect_tenant_usage(&TenantId(tenant.into()))
            .unwrap()
    };
    let a = first.1.register(OwnerKind::Task, None).unwrap();
    let b = second.1.register(OwnerKind::Task, None).unwrap();
    let c = second.1.register(OwnerKind::Task, None).unwrap();
    assert!(first
        .1
        .preflight_registration(OwnerKind::Timer, None)
        .is_err());
    for _ in 0..2 {
        assert!(second.1.register(OwnerKind::Task, None).is_err());
    }
    let held = sample("a");
    assert_eq!(held.runtime_refused_roots, [1, 0, 0, 0, 1, 0, 0]);
    assert_eq!(sample("b").runtime_refused_roots, [0; 7]);
    assert_eq!(held.runtime_roots, 2);
    assert_eq!(held.runtime_reservations[0], 3);
    assert_eq!(held.runtime_limit_sums, [4, 0, 0, 0, 0, 0, 0]);
    assert_eq!(held.runtime_full_roots, [1, 2, 2, 2, 2, 2, 2]);
    assert_eq!(sample("b").runtime_full_roots, [0; 7]);
    assert_eq!(held.runtime_max_root_peaks[0], 2);
    assert_eq!(sample("b").runtime_roots, 0);
    assert_eq!(sample("b").runtime_max_root_peaks, [0; 7]);
    let before = held.session_memory.unwrap();
    let mut allocation = first.0.core.budget.reserve_host_memory(64).unwrap();
    allocation.confirm_bytes(24);
    let charged = sample("a").session_memory.unwrap();
    assert_eq!(
        charged.native_reserved_bytes,
        before.native_reserved_bytes + 64
    );
    assert_eq!(
        charged.native_confirmed_bytes,
        before.native_confirmed_bytes + 24
    );
    assert_eq!(sample("b").session_memory.unwrap(), Default::default());
    drop(allocation);
    assert_eq!(sample("a").session_memory.unwrap(), before);
    second.1.begin_drain();
    assert_eq!(sample("a").runtime_lifecycle, [1, 0, 0, 0, 0]);
    assert!(second.1.retire().is_err());
    assert!(second.1.retire().is_err());
    assert_eq!(sample("a").runtime_lifecycle, [1, 0, 0, 1, 0]);
    assert_eq!(sample("b").runtime_lifecycle, [0; 5]);
    a.settle();
    b.settle();
    c.settle();
    second.1.retire().unwrap();
    let lifecycle = || {
        f.broker
            .inspect_node_usage()
            .unwrap()
            .closed_runtime_lifecycle
            .unwrap()
    };
    assert_eq!(sample("a").runtime_reservations, [0; 7]);
    assert_eq!(sample("a").runtime_full_roots[0], 0);
    assert_eq!(sample("a").runtime_max_root_peaks[0], 2);
    let closed = || {
        f.broker
            .inspect_node_usage()
            .unwrap()
            .closed_runtime_refusals
            .unwrap()
    };
    assert_eq!(closed(), [0; 7]);
    let peaks = || {
        f.broker
            .inspect_node_usage()
            .unwrap()
            .closed_runtime_peak_sums
            .unwrap()
    };
    assert_eq!(peaks(), [0; 7]);
    let held = second.0.core.clone();
    drop(second);
    assert_eq!(sample("a").runtime_lifecycle, [1, 0, 0, 1, 1]);
    assert_eq!(lifecycle(), [0; 5]);
    assert_eq!(closed(), [0; 7]);
    assert_eq!(peaks(), [0; 7]);
    drop(held);
    assert_eq!(lifecycle(), [1, 0, 0, 1, 1]);
    assert_eq!(sample("a").runtime_lifecycle, [0; 5]);
    assert_eq!(peaks(), [2, 0, 0, 0, 0, 0, 0]);
    assert_eq!(closed(), [1, 0, 0, 0, 0, 0, 0]);
    assert_eq!(sample("a").runtime_refused_roots, [0, 0, 0, 0, 1, 0, 0]);
    assert_eq!(sample("a").runtime_max_root_peaks[0], 1);
    // The backend can keep the ledger beyond the final session reference.
    first.1.begin_drain();
    drop(first.0);
    assert_eq!(lifecycle(), [2, 0, 0, 1, 1]);
    first.1.cancel();
    first.1.retire().unwrap();
    first.1.retire().unwrap();
    assert_eq!(lifecycle(), [2, 1, 0, 1, 2]);
    assert_eq!(sample("a").runtime_lifecycle, [0; 5]);
    assert_eq!(peaks(), [3, 0, 0, 0, 0, 0, 0]);
    assert_eq!(closed(), [1, 0, 0, 0, 1, 0, 0]);
    assert_eq!(sample("a").runtime_refused_roots, [0; 7]);
    assert_eq!(sample("a").runtime_roots, 0);
}

#[test]
fn explanations_use_current_compiled_policy_and_cannot_admit_a_call() {
    let f = Fixture::new(CapabilityBrokerLimits::default());
    let (request, control) = f.request("inspection");
    let session = f.session(&request, &control);
    let mut principal = session.core.principal.clone();
    let allowed = f
        .plan
        .explain_grant(&principal, CAP, "read", resource())
        .unwrap();
    assert!(allowed.allowed);
    assert_eq!(allowed.ceiling.unwrap().operations, 4);
    assert_eq!(f.broker.snapshot().calls, 0);
    assert_eq!(
        f.plan.inspect_bindings(&TenantId("a".into())).unwrap()[0].state,
        BindingState::Current
    );
    principal.tenant = Some(TenantId("b".into()));
    assert!(f
        .plan
        .explain_grant(&principal, CAP, "read", resource())
        .is_err());
    assert!(f.plan.inspect_bindings(&TenantId("b".into())).is_err());
    f.revoke_policy();
    let denied = f
        .plan
        .explain_grant(&session.core.principal, CAP, "read", resource())
        .unwrap();
    assert!(!denied.allowed);
    assert_eq!(denied.reason, "policy-changed-or-revoked");
    assert!(allowed.allowed); // Old public DTO is still descriptive, never consulted.
    assert!(session.bind(CAP, "read", resource()).is_err());
    f.provider.retire();
    assert_eq!(
        f.plan.inspect_bindings(&TenantId("a".into())).unwrap()[0].state,
        BindingState::ProviderUnavailable
    );
}

#[test]
fn bounded_binding_projection_reserves_no_call_and_rejects_before_copying() {
    let fixture = Fixture::new(CapabilityBrokerLimits::default());
    let tenant = TenantId("a".into());
    let before = fixture.broker.snapshot();
    let bindings = fixture
        .plan
        .inspect_bindings_bounded(&tenant, 32, 32, 65536)
        .unwrap();
    assert_eq!(bindings.len(), 1);
    assert_eq!(bindings[0].state, BindingState::Current);
    assert!(fixture
        .plan
        .inspect_bindings_bounded(&TenantId("other".into()), 32, 32, 65536)
        .is_err());
    assert!(fixture
        .plan
        .inspect_bindings_bounded(&tenant, 0, 32, 65536)
        .is_err());
    assert!(fixture
        .plan
        .inspect_bindings_bounded(&tenant, 32, 32, 1)
        .is_err());
    assert_eq!(fixture.broker.snapshot().calls, before.calls);
    assert_eq!(fixture.broker.snapshot().sessions, before.sessions);
}

#[test]
fn registry_contention_yields_only_for_an_already_quiescent_store() {
    use latent_executor::ExecutionCleanup;

    let f = Fixture::new(CapabilityBrokerLimits::default());
    let (request, control) = f.request("retire-contention");
    let session = f.session(&request, &control);
    let observer = session.observer();
    let original = Err(denied());
    let retire = || observer.after_store_dropped_async(original.clone(), &control);
    let registry = f.broker.inner.sessions.lock().unwrap();
    assert!(matches!(
        ready(retire()).cleanup,
        ExecutionCleanup::Quarantine { .. }
    ));
    drop(session);
    let mut bounded = std::pin::pin!(retire());
    for _ in 0..8 {
        pending(bounded.as_mut());
    }
    let expired = ready(bounded.as_mut());
    assert!(matches!(
        expired.cleanup,
        ExecutionCleanup::Quarantine { .. }
    ));
    assert_eq!(expired.outcome, original);
    let mut transient = std::pin::pin!(retire());
    pending(transient.as_mut());
    drop(registry);
    let report = ready(transient.as_mut());
    assert_eq!(report.cleanup, ExecutionCleanup::Reusable);
    assert_eq!(report.outcome, original);
}

#[test]
fn cancelled_store_does_not_wait_on_a_contended_registry() {
    let f = Fixture::new(CapabilityBrokerLimits::default());
    let (request, control) = f.request("retire-cancel");
    let session = f.session(&request, &control);
    let observer = session.observer();
    drop(session);
    let _registry = f.broker.inner.sessions.lock().unwrap();
    let mut retirement =
        std::pin::pin!(observer.after_store_dropped_async(Err(denied()), &control));
    pending(retirement.as_mut());
    control.probe.0.store(true, Ordering::Release);
    assert!(matches!(
        ready(retirement.as_mut()).cleanup,
        latent_executor::ExecutionCleanup::Quarantine { .. }
    ));
}

#[test]
fn session_limit_holds_retired_output_until_drop_and_keeps_a_peer_slot() {
    let f = Fixture::new(CapabilityBrokerLimits {
        maximum_sessions: 2,
        maximum_sessions_per_tenant: Some(1),
        ..Default::default()
    });
    let tenant = TenantId("a".into());
    let peer = TenantId("b".into());
    let (request, control) = f.request("retained-first");
    let (second, other) = f.request("retained-second");
    let open = || {
        f.broker
            .open_session(f.plan.clone(), &second, &other, &f.publication)
    };
    let check = |refusals| {
        assert_eq!(f.broker.available_session_slots(&tenant).unwrap(), 0);
        assert_eq!(f.broker.available_session_slots(&peer).unwrap(), 1);
        assert_eq!(
            f.broker.inspect_node_usage().unwrap().session_capacity,
            Some((2, 1))
        );
        let current = f.broker.inspect_tenant_usage(&tenant).unwrap();
        assert_eq!(current.session_limit, Some(1));
        assert_eq!(current.outstanding_ledgers, Some(1));
        let foreign = f.broker.inspect_tenant_usage(&peer).unwrap();
        assert_eq!(foreign.outstanding_ledgers, Some(0));
        assert_eq!(current.occupied_session_slots, 1);
        assert_eq!(
            f.broker
                .inspect_tenant_usage(&peer)
                .unwrap()
                .occupied_session_slots,
            0
        );
        let before = f.broker.snapshot();
        assert_eq!(
            open().err().unwrap().code,
            PlatformErrorCode::ResourceExhausted
        );
        assert_eq!(f.broker.snapshot().sessions, before.sessions);
        assert_eq!(
            f.broker
                .inspect_node_usage()
                .unwrap()
                .tenant_session_refusals,
            Some(refusals)
        );
    };
    let session = f.session(&request, &control);
    check(1);
    let observer = session.observer();
    let handle = session.bind(CAP, "read", resource()).unwrap();
    let work = session
        .dispatch(handle, "read", resource(), b"input", output(), |call| call)
        .unwrap();
    let result = work.complete(b"retained").unwrap();
    drop(session);
    assert!(!observer.is_quiescent());
    check(2);
    drop(result);
    assert!(observer.is_quiescent());
    // A free session slot does not imply the original budget is gone.
    let remaining = f.broker.inspect_tenant_usage(&tenant).unwrap();
    assert_eq!(remaining.outstanding_ledgers, Some(1));
    assert_eq!(
        f.broker
            .inspect_tenant_usage(&tenant)
            .unwrap()
            .occupied_session_slots,
        0
    );
    assert_eq!(f.broker.available_session_slots(&tenant).unwrap(), 1);
    assert_eq!(
        f.broker.inspect_node_usage().unwrap().session_capacity,
        Some((2, 2))
    );
    drop(open().unwrap());
    f.broker.retire();
    assert_eq!(f.broker.available_session_slots(&peer).unwrap(), 0);
    assert_eq!(
        f.broker.inspect_node_usage().unwrap().session_capacity,
        Some((2, 0))
    );
}

#[test]
fn tenant_limits_cannot_expand_node_capacity() {
    for limit in [0, 3] {
        assert!(CapabilityBrokerLimits {
            maximum_sessions: 2,
            maximum_sessions_per_tenant: Some(limit),
            ..Default::default()
        }
        .validate()
        .is_err());
    }
}

#[test]
fn scoped_usage_tracks_cancelled_calls_and_retained_output_until_actual_drop() {
    let f = Fixture::new(CapabilityBrokerLimits::default());
    let tenant = TenantId("a".into());
    let (request, control) = f.request("retained-output");
    let session = f.session(&request, &control);
    let observer = session.observer();
    let handle = session.bind(CAP, "read", resource()).unwrap();
    let call = session
        .dispatch(handle, "read", resource(), b"input", output(), |call| call)
        .unwrap();
    let usage = f.broker.inspect_tenant_usage(&tenant).unwrap();
    assert_eq!((usage.calls, usage.reserved_buffer_bytes), (1, 37));
    let result = call.complete(b"response").unwrap();
    drop(session);
    let usage = f.broker.inspect_tenant_usage(&tenant).unwrap();
    assert_eq!(
        (
            usage.calls,
            usage.results,
            usage.reserved_buffer_bytes,
            usage.retired_sessions_with_resources
        ),
        (0, 1, 32, 1)
    );
    assert_eq!(observer.reserved_buffer_bytes(), 32);
    assert_eq!(
        f.broker
            .inspect_tenant_usage(&TenantId("b".into()))
            .unwrap(),
        TenantUsage::default()
    );
    drop(result);
    assert!(observer.is_quiescent());
    assert_eq!(
        f.broker.inspect_tenant_usage(&tenant).unwrap(),
        TenantUsage::default()
    );
    let (request, control) = f.request("cancelled-owner");
    let session = f.session(&request, &control);
    let handle = session.bind(CAP, "read", resource()).unwrap();
    let call = session
        .dispatch(handle, "read", resource(), b"input", output(), |call| call)
        .unwrap();
    control.probe.0.store(true, Ordering::Release);
    drop(session);
    let usage = f.broker.inspect_tenant_usage(&tenant).unwrap();
    assert_eq!(
        (
            usage.calls,
            usage.reserved_buffer_bytes,
            usage.retired_sessions_with_resources
        ),
        (1, 37, 1)
    );
    drop(call);
    assert_eq!(
        f.broker.inspect_tenant_usage(&tenant).unwrap(),
        TenantUsage::default()
    );
    let global = f.broker.inspect_node_usage().unwrap();
    assert!(global.pools.is_none() && global.io.is_none());
}
