//! Separately scoped signed publications on one development stream lifecycle.
//! This is not an unchanged client or installed-provider qualification.
use super::{
    component, configuration, failure, idle, physical_closure, replace_tenant_record, success,
};
use crate::{
    fixture::{streams, Fixture},
    packages,
    runtime::{package, provenance},
};
use latent_activation::ActivationOutcome;
use latent_artifacts::{ArtifactRepository, LifecycleScope, PublicationRef};
use latent_core::{ActivationId, CancelDisposition, PlatformErrorCode, TenantId};
use latent_policy::capability::RecordKind;
use std::time::{Duration, Instant};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};

// Sign two independent publications and alternate tenants on the same cell.
// Failure may leave the original peer with bytes, but no later tenant may
// receive them or inherit the failed Store's budget, handles or session.
#[tokio::test]
async fn signed_resource_failures_and_root_expiry_allow_a_fresh_other_tenant() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let root = tempfile::tempdir().unwrap();
    let mut fixture =
        configured_two_tenants(root.path(), listener.local_addr().unwrap().port()).await;
    let before = fixture.backend.resource_snapshot().stores_created;
    // Scenario 8 is also a negative control. The first Store receives
    // LEFT and must trap, the next receives PONG and must return four.
    for (round, mode) in [1, 4, 5, 6, 7, 8, 2].into_iter().enumerate() {
        let run = async {
            let mut first = request(&fixture, "tenant-a", &format!("failed-a-{mode}"), mode);
            if mode == 2 {
                // Both the 2s idle cap and the peer watchdog exceed this root.
                // The peer never completes its partial reply.
                first.budget.wall_time_limit_millis = Some(1000);
            }
            let invocation = fixture.manager.start(first).unwrap();
            let peer = async {
                let (mut original, _) = listener.accept().await.unwrap();
                if matches!(mode, 1 | 4) {
                    physical_closure(&mut original).await;
                } else {
                    let mut ping = [0; 4];
                    original.read_exact(&mut ping).await.unwrap();
                    assert_eq!(&ping, b"PING");
                    if mode == 2 {
                        original.write_all(b"P").await.unwrap();
                        physical_closure(&mut original).await;
                    } else {
                        // Equal length, different contents from tenant B's reply.
                        original.write_all(b"LEFT").await.unwrap();
                        original.shutdown().await.unwrap();
                        physical_closure(&mut original).await;
                    }
                }
            };
            let (receipt, ()) = tokio::join!(invocation, peer);
            match receipt.outcome {
                ActivationOutcome::Succeeded(result) if mode == 4 => {
                    // Oversized guest input returns the typed invalid-input discriminant.
                    assert_eq!(
                        serde_json::from_slice::<Vec<u32>>(&result.output).unwrap(),
                        [0]
                    );
                    assert_eq!(result.consumption.outbound_requests, 1);
                }
                ActivationOutcome::Failed {
                    error, consumption, ..
                } if mode != 4 => {
                    let expected = if mode == 2 {
                        PlatformErrorCode::DeadlineExceeded
                    } else {
                        PlatformErrorCode::GuestTrap
                    };
                    assert_eq!(error.code, expected);
                    assert_eq!(consumption.outbound_requests, 1);
                }
                other => panic!("unexpected failure case {mode}: {other:?}"),
            }
            idle(&fixture).await;
            let fresh = request(&fixture, "tenant-b", &format!("fresh-b-{mode}"), 8);
            let (receipt, ()) = tokio::join!(
                fixture.manager.start(fresh).unwrap(),
                super::complete_peer(&listener)
            );
            success(receipt);
            idle(&fixture).await;
        };
        tokio::time::timeout(Duration::from_secs(10), run)
            .await
            .expect("both tenants and original peers must complete");
        let snapshot = fixture.backend.resource_snapshot();
        assert_eq!(snapshot.live_stores, 0);
        assert_eq!(snapshot.stores_created - before, (round as u64 + 1) * 2);
    }
    fixture.streams.take().unwrap().shutdown().await;
}

// A second cell lets the competing Store run while the first one waits on
// the peer. Neither the cell limit nor the admission queue should reject it.
#[tokio::test]
async fn signed_connection_limits_distinguish_tenant_and_provider_pressure() {
    for capacity in [1, 2] {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let root = tempfile::tempdir().unwrap();
        let mut config = configuration(listener.local_addr().unwrap().port());
        config.limits.maximum_connections = capacity;
        config.limits.maximum_connections_per_tenant = 1;
        let mut fixture = pair_with_cells(root.path(), config, 2).await;
        tokio::time::timeout(
            Duration::from_secs(12),
            connection_pressure(&fixture, &listener, capacity),
        )
        .await
        .expect("signed pressure and recovery must finish");
        fixture.streams.take().unwrap().shutdown().await;
    }
}

async fn waiting_peer(listener: &TcpListener) -> tokio::net::TcpStream {
    let (mut original, _) = listener.accept().await.unwrap();
    let mut input = [0; 4];
    original.read_exact(&mut input).await.unwrap();
    assert_eq!(&input, b"PING");
    original
}

#[tokio::test]
async fn signed_full_queue_refuses_before_dial_then_resumes_the_original_waiter() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let root = tempfile::tempdir().unwrap();
    let config = configuration(listener.local_addr().unwrap().port());
    let mut fixture = pair_with_cells(root.path(), config, 3).await;
    tokio::time::timeout(Duration::from_secs(12), queue_pressure(&fixture, &listener))
        .await
        .expect("queued signed requests must finish");
    fixture.streams.take().unwrap().shutdown().await;
}

async fn wait_for_queue(fixture: &Fixture, occupied: bool) {
    // The test watchdog bounds the wait. Only the original pool can
    // confirm admission and return of the queued request.
    let owners = fixture.streams.as_ref().unwrap();
    loop {
        if owners.pools.snapshot().is_ok_and(|usage| {
            usage.pending_requests == usize::from(occupied)
                && usage.running_requests == 1
                && usage.connections == 1
        }) {
            break;
        }
        tokio::task::yield_now().await;
    }
}

async fn cancel_waiter(fixture: &Fixture) {
    let id = ActivationId("cancel-before-dial".into());
    let mut waiting = Box::pin(
        fixture
            .manager
            .start(request(fixture, "tenant-b", &id.0, 8))
            .unwrap(),
    );
    tokio::select! {
        receipt = &mut waiting => panic!("waiter ended early: {:?}", receipt.outcome),
        () = wait_for_queue(fixture, true) => (),
    }
    for (tenant, expected) in [
        ("tenant-a", CancelDisposition::NotFound),
        ("tenant-b", CancelDisposition::Accepted),
    ] {
        assert_eq!(
            fixture
                .manager
                .cancel_for(&TenantId(tenant.into()), &id, "withdraw-queued")
                .unwrap(),
            expected
        );
    }
    assert_eq!(failure(waiting.await).code, PlatformErrorCode::Cancelled);
    wait_for_queue(fixture, false).await;
    assert_eq!(fixture.backend.resource_snapshot().live_stores, 1);
}

async fn queue_pressure(fixture: &Fixture, listener: &TcpListener) {
    let owners = fixture.streams.as_ref().unwrap();
    let id = ActivationId("running-before-queue".into());
    let mut held = Box::pin(
        fixture
            .manager
            .start(request(fixture, "tenant-a", &id.0, 2))
            .unwrap(),
    );
    let mut original = tokio::select! {
        receipt = &mut held => panic!("first call ended early: {:?}", receipt.outcome),
        peer = waiting_peer(listener) => peer,
    };
    tokio::select! {
        receipt = &mut held => panic!("original owner lost: {:?}", receipt.outcome),
        _ = listener.accept() => panic!("cancelled waiter contacted the peer"),
        () = cancel_waiter(fixture) => (),
    }
    let mut queued = Box::pin(
        fixture
            .manager
            .start(request(fixture, "tenant-b", "waiting", 8))
            .unwrap(),
    );
    let pressure = async {
        wait_for_queue(fixture, true).await;
        for round in 1..=3 {
            let denied = request(fixture, "tenant-a", &format!("full-queue-{round}"), 0);
            let receipt = fixture.manager.start(denied).unwrap().await;
            let ActivationOutcome::Succeeded(result) = receipt.outcome else {
                panic!("expected catchable queue exhaustion: {:?}", receipt.outcome);
            };
            assert_eq!(
                serde_json::from_slice::<Vec<u32>>(&result.output).unwrap(),
                [1005]
            );
            let usage = owners.pools.snapshot().unwrap();
            assert_eq!(
                (
                    usage.running_requests,
                    usage.pending_requests,
                    usage.connections
                ),
                (1, 1, 1)
            );
            let status = owners.lifecycle.status().unwrap();
            assert_eq!(status.connection_capacity_refusals, 0);
            assert_eq!(status.tenant_connection_refusals, 0);
        }
    };
    tokio::select! {
        receipt = &mut held => panic!("first call displaced: {:?}", receipt.outcome),
        receipt = &mut queued => panic!("waiter displaced: {:?}", receipt.outcome),
        _ = listener.accept() => panic!("dial while the running permit was held"),
        () = pressure => (),
    }
    assert_eq!(
        fixture
            .manager
            .cancel_for(&TenantId("tenant-a".into()), &id, "release-queue")
            .unwrap(),
        CancelDisposition::Accepted
    );
    let (cancelled, (), resumed, ()) = tokio::join!(
        held,
        physical_closure(&mut original),
        queued,
        super::complete_peer(listener)
    );
    assert_eq!(failure(cancelled).code, PlatformErrorCode::Cancelled);
    success(resumed);
    idle(fixture).await;
    assert_eq!(owners.pools.snapshot().unwrap().pending_requests, 0);
    assert_eq!(fixture.backend.resource_snapshot().stores_created, 6);
}

async fn connection_pressure(fixture: &Fixture, listener: &TcpListener, capacity: usize) {
    let lifecycle = &fixture.streams.as_ref().unwrap().lifecycle;
    let id = ActivationId("held-tenant-stream".into());
    let mut held = Box::pin(
        fixture
            .manager
            .start(request(fixture, "tenant-a", &id.0, 2))
            .unwrap(),
    );
    let mut original = tokio::select! {
        receipt = &mut held => panic!("held call finished early: {:?}", receipt.outcome),
        peer = waiting_peer(listener) => peer,
    };
    let contender = if capacity == 1 {
        "tenant-b"
    } else {
        "tenant-a"
    };
    for round in 1..=3 {
        let denied = request(fixture, contender, &format!("pressure-{round}"), 0);
        let receipt = tokio::select! {
            receipt = &mut held => panic!("replaced original owner: {:?}", receipt.outcome),
            _ = listener.accept() => panic!("over-limit dial reached the peer"),
            result = fixture.manager.start(denied).unwrap() => result,
        };
        let ActivationOutcome::Succeeded(result) = receipt.outcome else {
            panic!(
                "expected catchable connect exhaustion, got {:?}",
                receipt.outcome
            );
        };
        // Guest encodes connect errors as 1000 + the WIT discriminant.
        assert_eq!(
            serde_json::from_slice::<Vec<u32>>(&result.output).unwrap(),
            [1005]
        );
        let status = lifecycle.status().unwrap();
        assert_eq!(status.occupied_connection_slots, 1);
        assert_eq!(status.peak_occupied_connection_slots, 1);
        assert_eq!(
            status.connection_capacity_refusals,
            if capacity == 1 { round } else { 0 }
        );
        assert_eq!(
            status.tenant_connection_refusals,
            if capacity == 2 { round } else { 0 }
        );
    }
    if capacity == 2 {
        let other = request(fixture, "tenant-b", "independent-tenant", 8);
        let exchange = async {
            let (receipt, ()) = tokio::join!(
                fixture.manager.start(other).unwrap(),
                super::complete_peer(listener)
            );
            success(receipt);
        };
        tokio::select! {
            receipt = &mut held => panic!("lost held owner: {:?}", receipt.outcome),
            () = exchange => {}
        }
        assert_eq!(
            lifecycle.status().unwrap().peak_occupied_connection_slots,
            2
        );
    }
    assert_eq!(
        fixture
            .manager
            .cancel_for(&TenantId("tenant-a".into()), &id, "pressure-complete")
            .unwrap(),
        CancelDisposition::Accepted
    );
    assert_eq!(failure(held.await).code, PlatformErrorCode::Cancelled);
    physical_closure(&mut original).await;
    idle(fixture).await;
    let fresh = request(fixture, "tenant-b", "after-pressure", 8);
    let (receipt, ()) = tokio::join!(
        fixture.manager.start(fresh).unwrap(),
        super::complete_peer(listener)
    );
    success(receipt);
    idle(fixture).await;
    assert_eq!(
        fixture.backend.resource_snapshot().stores_created,
        if capacity == 2 { 6 } else { 5 }
    );
}

pub(super) async fn configured_two_tenants(root: &std::path::Path, port: u16) -> Fixture {
    configured_pair(root, configuration(port)).await
}

pub(crate) async fn configured_pair(
    root: &std::path::Path,
    config: latent_streams::StreamProviderConfig,
) -> Fixture {
    pair_with_cells(root, config, 1).await
}

async fn pair_with_cells(
    root: &std::path::Path,
    config: latent_streams::StreamProviderConfig,
    cells: u32,
) -> Fixture {
    let endpoint = &config.destinations[0].endpoint;
    let caller = packages::outbound_streams(component::bytes_with_transport(
        endpoint.port,
        crate::component::CALLER,
        None,
        endpoint.transport == latent_policy::capability::StreamTransport::HostTls,
    ));
    let callee = packages::callee(42);
    let signers = package::Signers::for_tenant(
        latent_signing::PROVENANCE_BUILD_TYPE,
        &TenantId("tenant-b".into()),
    );
    let mut uploads = Vec::new();
    for (tenant, bundle) in [
        ("tenant-b", &caller),
        ("tenant-b", &callee),
        ("tenant-a", &caller),
    ] {
        let mut observation = provenance::observation();
        observation.source.repository =
            "https://github.com/KirilsTurkins/latent-service-fabric".into();
        observation.component_digest = bundle.layout().component_release().unwrap().0;
        observation.component_size = bundle.blob("component.wasm").unwrap().len() as u64;
        let mut source = include_bytes!("../../outbound_streams/component.rs").to_vec();
        source.extend_from_slice(include_bytes!("../component.rs"));
        source.extend_from_slice(include_bytes!("../packages.rs"));
        source.extend_from_slice(include_bytes!("../fixture.rs"));
        source.extend_from_slice(include_bytes!("owners.rs"));
        source.extend_from_slice(include_bytes!("../outbound.rs"));
        source.extend_from_slice(include_bytes!("cross_tenant.rs"));
        source.extend_from_slice(include_bytes!("conformance.rs"));
        source.extend_from_slice(include_bytes!(
            "../../../../../wit/platform/network/package.wit"
        ));
        source.extend_from_slice(&serde_json::to_vec(&config).unwrap());
        observation.source.snapshot_digest =
            latent_artifacts::package::artifact_blob_digest(&source).into_string();
        let material = observation
            .materials
            .iter_mut()
            .find(|material| material.name == "source-snapshot")
            .unwrap();
        material
            .digest
            .clone_from(&observation.source.snapshot_digest);
        material.size = source.len() as u64;
        let tenant = TenantId(tenant.into());
        uploads.push((
            tenant.clone(),
            signers.upload_for_tenant(bundle, &observation, &tenant),
        ));
    }
    let catalog = package::catalog(root, signers.policy, Some(packages::budget().memory_bytes));
    for (tenant, upload) in uploads {
        catalog
            .admit_package(&tenant, upload, &mut |_| Ok(()))
            .await
            .unwrap();
    }
    let publication = |tenant: &str| {
        PublicationRef::package(
            LifecycleScope::Tenant(TenantId(tenant.into())),
            caller.layout().digest(),
        )
        .unwrap()
    };
    let first = publication("tenant-a");
    let second = publication("tenant-b");
    assert_ne!(first.id, second.id);
    for reference in [&first, &second] {
        let eligibility = catalog
            .execution_eligibility_selected(&packages::release(&caller), Some(&reference.id))
            .unwrap()
            .unwrap();
        assert_eq!(eligibility.publication(), &reference.id);
        catalog.fetch_publication(reference).unwrap();
    }
    Fixture::with_two_tenant_outbound_streams((catalog, caller, callee), config, cells).await
}

pub(crate) fn request(
    fixture: &Fixture,
    tenant: &str,
    id: &str,
    mode: u32,
) -> latent_activation::ActivationRequest {
    let mut request = fixture.request(id, mode);
    request.target.tenant = TenantId(tenant.into());
    request.principal.tenant = Some(TenantId(tenant.into()));
    request
}

fn policy_document(fixture: &Fixture, tenant: &str) -> Vec<u8> {
    fixture
        .policies
        .get(
            tenant,
            RecordKind::Policy,
            streams::POLICY,
            65536,
            Instant::now() + Duration::from_secs(2),
        )
        .unwrap()
        .value()
        .as_ref()
        .unwrap()
        .document
        .as_ref()
        .unwrap()
        .as_bytes()
        .to_vec()
}

#[tokio::test]
async fn signed_tenant_b_succeeds_after_tenant_a_cancel_and_policy_retirement() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let root = tempfile::tempdir().unwrap();
    let mut fixture =
        configured_two_tenants(root.path(), listener.local_addr().unwrap().port()).await;
    let a_policy = policy_document(&fixture, "tenant-a");
    let b_policy = policy_document(&fixture, "tenant-b");
    let a: serde_json::Value = serde_json::from_slice(&a_policy).unwrap();
    let b: serde_json::Value = serde_json::from_slice(&b_policy).unwrap();
    assert_eq!(a["tenant"], "tenant-a");
    assert_eq!(b["tenant"], "tenant-b");
    assert_ne!(a["rules"][0]["publications"], b["rules"][0]["publications"]);

    let before_stores = fixture.backend.resource_snapshot().stores_created;

    let (accepted, accepted_rx) = tokio::sync::oneshot::channel();
    let (retired, retired_rx) = tokio::sync::oneshot::channel();
    let peer = async {
        let (mut original, _) = listener.accept().await.unwrap();
        let mut first = [0; 4];
        original.read_exact(&mut first).await.unwrap();
        assert_eq!(&first, b"PING");
        original.write_all(b"P").await.unwrap();
        accepted.send(()).unwrap();
        physical_closure(&mut original).await;
        retired_rx.await.unwrap();
        let (mut fresh, _) = listener.accept().await.unwrap();
        let mut second = Vec::with_capacity(5);
        (&mut fresh).take(5).read_to_end(&mut second).await.unwrap();
        assert_eq!(second, b"PING");
        fresh.write_all(b"PONG").await.unwrap();
        fresh.shutdown().await.unwrap();
    };
    let calls = async {
        let id = ActivationId("tenant-a-cancelled-stream".into());
        let mut original = Box::pin(
            fixture
                .manager
                .start(request(&fixture, "tenant-a", &id.0, 2))
                .unwrap(),
        );
        tokio::select! {
            result = &mut original => panic!("tenant A did not wait: {:?}", result.outcome),
            result = accepted_rx => result.unwrap(),
        }
        assert_eq!(fixture.backend.resource_snapshot().live_stores, 1);
        assert_eq!(
            fixture
                .manager
                .cancel_for(&TenantId("tenant-b".into()), &id, "foreign-stream-cancel")
                .unwrap(),
            CancelDisposition::NotFound
        );
        assert_eq!(fixture.backend.resource_snapshot().live_stores, 1);
        assert_eq!(
            fixture
                .manager
                .cancel_for(&TenantId("tenant-a".into()), &id, "owned-stream-cancel")
                .unwrap(),
            CancelDisposition::Accepted
        );
        let receipt = original.await;
        let ActivationOutcome::Failed {
            error, consumption, ..
        } = receipt.outcome
        else {
            panic!("tenant A must retain a cancelled outcome");
        };
        assert_eq!(error.code, PlatformErrorCode::Cancelled);
        assert_eq!(consumption.outbound_requests, 1);
        idle(&fixture).await;
        // Tenant B must also succeed after tenant A's own policy is removed.
        replace_tenant_record(
            &fixture.policies,
            "tenant-a",
            RecordKind::Policy,
            streams::POLICY,
            "remove-a-after-cancel",
            None,
        );
        assert_eq!(policy_document(&fixture, "tenant-b"), b_policy);
        retired.send(()).unwrap();
        success(
            fixture
                .manager
                .start(request(&fixture, "tenant-b", "tenant-b-fresh-stream", 0))
                .unwrap()
                .await,
        );
        idle(&fixture).await;
    };
    tokio::time::timeout(Duration::from_secs(10), async {
        tokio::join!(calls, peer);
    })
    .await
    .expect("both tenant calls and their peers must complete");
    assert_eq!(
        fixture.backend.resource_snapshot().stores_created,
        before_stores + 2
    );
    fixture.streams.take().unwrap().shutdown().await;
}

#[tokio::test]
async fn signed_tenant_cannot_substitute_another_tenants_current_stream_grant() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let root = tempfile::tempdir().unwrap();
    let mut fixture =
        configured_two_tenants(root.path(), listener.local_addr().unwrap().port()).await;
    let a_policy = policy_document(&fixture, "tenant-a");
    let b_policy = policy_document(&fixture, "tenant-b");
    let a: serde_json::Value = serde_json::from_slice(&a_policy).unwrap();
    let b: serde_json::Value = serde_json::from_slice(&b_policy).unwrap();
    assert_ne!(a["rules"][0]["publications"], b["rules"][0]["publications"]);

    // Removing B's exact policy makes B's precompiled plan stale; A's current
    // policy and publication must not be substituted for it.
    replace_tenant_record(
        &fixture.policies,
        "tenant-b",
        RecordKind::Policy,
        streams::POLICY,
        "remove-b-stream-policy",
        None,
    );
    let denied =
        match fixture
            .manager
            .start(request(&fixture, "tenant-b", "missing-b-stream-policy", 0))
        {
            Ok(invocation) => failure(
                tokio::time::timeout(Duration::from_secs(5), invocation)
                    .await
                    .expect("denied tenant must not wait for a peer"),
            ),
            Err(error) => error,
        };
    assert_eq!(denied.code, PlatformErrorCode::PermissionDenied);
    assert!(
        tokio::time::timeout(Duration::from_millis(100), listener.accept())
            .await
            .is_err()
    );
    idle(&fixture).await;
    assert_eq!(policy_document(&fixture, "tenant-a"), a_policy);

    // A remains independently authorized against the same provider after B's
    // revocation, so the negative cannot pass because both tenants are broken.
    let peer = async {
        let (mut socket, _) = listener.accept().await.unwrap();
        let mut input = Vec::with_capacity(5);
        (&mut socket).take(5).read_to_end(&mut input).await.unwrap();
        assert_eq!(input, b"PING");
        socket.write_all(b"PONG").await.unwrap();
        socket.shutdown().await.unwrap();
    };
    let call = async {
        success(
            fixture
                .manager
                .start(request(
                    &fixture,
                    "tenant-a",
                    "tenant-a-after-b-revocation",
                    0,
                ))
                .unwrap()
                .await,
        );
        idle(&fixture).await;
    };
    tokio::time::timeout(Duration::from_secs(10), async {
        tokio::join!(call, peer);
    })
    .await
    .expect("authorized tenant and peer must complete");
    fixture.streams.take().unwrap().shutdown().await;
}
