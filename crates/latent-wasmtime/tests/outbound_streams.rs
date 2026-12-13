//! Executed canonical resource guests and real TCP peers. These tests qualify
//! the shared transport ABI; they do not claim a standard-language library port.
#![cfg(target_os = "linux")]
#[path = "outbound_streams/companion.rs"]
mod companion;
#[path = "outbound_streams/component.rs"]
mod component;
#[path = "outbound_streams/fixture.rs"]
mod fixture;
#[path = "outbound_streams/packages.rs"]
mod packages;
#[path = "../../latent-signing/tests/build_provenance/support.rs"]
#[allow(dead_code)]
mod provenance;
#[path = "guest_sdk/package.rs"]
mod signing;
#[path = "generic_backend/support.rs"]
#[allow(dead_code)]
mod support;
use fixture::*;
use latent_capabilities::broker::io::IoSnapshot;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};

async fn closure(socket: &mut tokio::net::TcpStream) {
    let mut byte = [0];
    match tokio::time::timeout(Duration::from_secs(2), socket.read(&mut byte))
        .await
        .expect("physical socket must close")
    {
        Ok(0) => {}
        Err(error) if error.kind() == std::io::ErrorKind::ConnectionReset => {}
        other => panic!("expected actual TCP retirement, got {other:?}"),
    }
}
async fn clean(fixture: Fixture, control: &Control) {
    fixture.idle();
    assert_eq!(fixture.io.snapshot(), IoSnapshot::default());
    // The returned report follows actual Store destruction and automatic
    // retirement of the original registry's paid weak headers.
    assert_eq!(control.budget.host_memory_bytes(), 0);
    assert_eq!(control.budget.outstanding_reservations(), 0);
    let snapshot = fixture
        .pools
        .shutdown(Instant::now() + Duration::from_secs(2))
        .await
        .unwrap();
    assert!(snapshot.is_clean(), "{snapshot:?}");
    drop(fixture);
    assert_eq!(control.budget.host_memory_bytes(), 0);
    assert_eq!(control.budget.outstanding_reservations(), 0);
}

#[tokio::test]
async fn canonical_guest_reads_partial_chunks_eof_and_reuses_no_authenticated_socket() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let peer = tokio::spawn(async move {
        for _ in 0..3 {
            let (mut socket, _) = listener.accept().await.unwrap();
            let mut input = Vec::new();
            socket.read_to_end(&mut input).await.unwrap();
            assert_eq!(input, b"PING");
            socket.write_all(b"PONG").await.unwrap();
            socket.shutdown().await.unwrap();
        }
    });
    let fixture = Fixture::new(port).await;
    let mut previous: Option<latent_core::ActivationBudget> = None;
    for _ in 0..3 {
        let (request, control) = fixture.request("same-cell-stream", 0);
        let report = fixture.backend.invoke_contained(request, &control).await;
        let GuestOutcome::Returned {
            output,
            consumption,
            ..
        } = report.outcome.unwrap()
        else {
            panic!("real stream guest must return")
        };
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&output).unwrap(),
            serde_json::json!([4])
        );
        if let Some(previous) = &previous {
            // The previous invocation was already retired before this fresh one.
            assert_eq!(previous.host_memory_bytes(), 0);
            assert_eq!(previous.outstanding_reservations(), 0);
        }
        let final_budget = control
            .budget
            .finalize_at(Some(&consumption), Instant::now());
        assert!(final_budget.violation().is_none(), "{final_budget:?}");
        assert_eq!(final_budget.consumption().outbound_requests, 1);
        assert_eq!(report.cleanup, ExecutionCleanup::Reusable);
        fixture.idle();
        assert_eq!(fixture.io.snapshot(), IoSnapshot::default());
        let output_bytes = output.capacity() as u64 + 256;
        // Only the actual returned payload remains owned after Store/registry
        // retirement; its original reservation persists until payload drop.
        assert_eq!(control.budget.host_memory_bytes(), output_bytes);
        assert_eq!(control.budget.outstanding_reservations(), 1);
        drop(output);
        assert_eq!(control.budget.host_memory_bytes(), 0);
        assert_eq!(control.budget.outstanding_reservations(), 0);
        previous = Some(control.budget.clone());
        assert_eq!(fixture.pools.snapshot().unwrap().connections, 0);
    }
    peer.await.unwrap();
    assert!(fixture
        .pools
        .shutdown(Instant::now() + Duration::from_secs(2))
        .await
        .unwrap()
        .is_clean());
    drop(fixture);
    let last = previous.unwrap();
    assert_eq!(last.host_memory_bytes(), 0);
    assert_eq!(last.outstanding_reservations(), 0);
}

#[tokio::test]
async fn traps_wrong_kind_stale_resources_and_oversized_write_retire_actual_owners() {
    for scenario in [1, 4, 5, 6, 7] {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let peer = tokio::spawn(async move {
            let (mut socket, _) = listener.accept().await.unwrap();
            if scenario == 1 || scenario == 4 {
                closure(&mut socket).await;
            } else {
                let mut input = Vec::new();
                socket.read_to_end(&mut input).await.unwrap();
                assert_eq!(input, b"PING");
                socket.write_all(b"PONG").await.unwrap();
                socket.shutdown().await.unwrap();
            }
        });
        let fixture = Fixture::new(port).await;
        let (request, control) = fixture.request("resource-errors", scenario);
        let report = fixture.backend.invoke_contained(request, &control).await;
        if scenario == 4 {
            let GuestOutcome::Returned { output, .. } = report.outcome.unwrap() else {
                panic!("oversized byte list must return invalid-input")
            };
            assert_eq!(
                serde_json::from_slice::<serde_json::Value>(&output).unwrap(),
                serde_json::json!([0])
            );
        } else {
            assert!(
                matches!(report.outcome, Ok(GuestOutcome::Trapped { .. })),
                "{report:?}"
            );
        }
        assert_eq!(report.cleanup, ExecutionCleanup::Reusable);
        peer.await.unwrap();
        clean(fixture, &control).await;
    }
}

#[tokio::test]
async fn cancelling_a_suspended_canonical_read_closes_socket_before_reuse() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (sent, received) = tokio::sync::oneshot::channel();
    let peer = tokio::spawn(async move {
        let (mut socket, _) = listener.accept().await.unwrap();
        let mut input = [0; 4];
        socket.read_exact(&mut input).await.unwrap();
        assert_eq!(&input, b"PING");
        socket.write_all(b"P").await.unwrap();
        sent.send(()).unwrap();
        closure(&mut socket).await;
    });
    let fixture = Fixture::new(port).await;
    let (request, control) = fixture.request("cancel-read", 2);
    let mut invocation = Box::pin(fixture.backend.invoke_contained(request, &control));
    tokio::select! { _ = &mut invocation => panic!("read must wait for further peer bytes"), _ = received => {} }
    control.probe.0.store(true, Ordering::Release);
    let report = tokio::time::timeout(Duration::from_secs(2), &mut invocation)
        .await
        .unwrap();
    assert!(!matches!(report.outcome, Ok(GuestOutcome::Returned { .. })));
    assert_eq!(report.cleanup, ExecutionCleanup::Reusable);
    peer.await.unwrap();
    drop(invocation);
    clean(fixture, &control).await;
}

#[tokio::test]
async fn dormant_stream_deployments_create_no_activation_or_socket_owners() {
    let fixture = Fixture::new(12345).await;
    fixture.dormant_deployments().await;
    assert!(fixture
        .pools
        .shutdown(Instant::now() + Duration::from_secs(2))
        .await
        .unwrap()
        .is_clean());
}

#[tokio::test]
async fn revoking_a_policy_during_canonical_read_closes_the_real_socket() {
    use latent_policy::capability::{MutationRequest, RecordKind};
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (sent, received) = tokio::sync::oneshot::channel();
    let peer = tokio::spawn(async move {
        let (mut socket, _) = listener.accept().await.unwrap();
        let mut input = [0; 4];
        socket.read_exact(&mut input).await.unwrap();
        assert_eq!(&input, b"PING");
        socket.write_all(b"P").await.unwrap();
        sent.send(()).unwrap();
        closure(&mut socket).await;
    });
    let fixture = Fixture::new(port).await;
    let (request, control) = fixture.request("revoked-read", 2);
    let mut invocation = Box::pin(fixture.backend.invoke_contained(request, &control));
    tokio::select! { _ = &mut invocation => panic!("read must wait"), _ = received => {} }
    fixture
        .policies
        .mutate(
            MutationRequest {
                tenant: "tests",
                actor: "operator",
                id: "p",
                kind: RecordKind::Policy,
                operation_id: "stream-read-revoke",
                expected_revision: 2,
                document: None,
            },
            Instant::now() + Duration::from_secs(1),
            |_| Ok(()),
        )
        .unwrap();
    let report = tokio::time::timeout(Duration::from_secs(2), &mut invocation)
        .await
        .unwrap();
    assert!(!matches!(report.outcome, Ok(GuestOutcome::Returned { .. })));
    assert_eq!(report.cleanup, ExecutionCleanup::Reusable);
    peer.await.unwrap();
    drop(invocation);
    clean(fixture, &control).await;
}

#[test]
fn stream_package_preserves_exact_owned_resources_and_async_signatures() {
    let package = packages::capsule(12345);
    latent_packaging::compile_host_binding(
        &package,
        component::CAP,
        latent_packaging::PackageComparisonLimits::default(),
    )
    .unwrap();
    let artifact = packages::artifact(&package);
    assert!(artifact.contracts[0].interfaces[0].functions[0].asynchronous);
    assert_eq!(artifact.manifest.imports[0].contract.0, component::CAP);
}

#[tokio::test]
async fn non_utf8_canonical_stream_encoding_is_rejected_before_any_store() {
    let fixture = Fixture::new(12345).await;
    let before = fixture.pools.snapshot().unwrap();
    for encoding in [
        wasm_encoder::CanonicalOption::UTF16,
        wasm_encoder::CanonicalOption::CompactUTF16,
    ] {
        let error = fixture
            .encoding_failure(component::bytes_with_encoding(
                12345,
                component::CONTRACT,
                Some(encoding),
            ))
            .await;
        assert_eq!(
            error.code,
            latent_core::PlatformErrorCode::IncompatibleContract
        );
        assert_eq!(
            error.message,
            "outbound streams require UTF-8 linear canonical memory"
        );
        assert_eq!(fixture.backend.resource_snapshot().stores_created, 0);
        assert_eq!(fixture.io.snapshot(), IoSnapshot::default());
        assert_eq!(fixture.pools.snapshot().unwrap(), before);
    }
    fixture.idle();
    assert!(fixture
        .pools
        .shutdown(Instant::now() + Duration::from_secs(2))
        .await
        .unwrap()
        .is_clean());
}

#[tokio::test]
async fn signed_nonblocking_companion_uses_one_original_connection_and_retires_every_owner() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let package = packages::probe(companion::bytes(port), companion::WORLD, true);
    let grants: Vec<_> = package.surface().unwrap().capability_imports().collect();
    assert_eq!(grants, [component::CAP]);
    let directory = tempfile::tempdir().unwrap();
    let publication = companion::publish(directory.path(), &package).await;
    let fixture = Fixture::configured(port, Some(publication), true).await;
    let peer = tokio::spawn(async move {
        let (mut original, _) = listener.accept().await.unwrap();
        let mut ping = [0; 4];
        original.read_exact(&mut ping).await.unwrap();
        assert_eq!(&ping, b"PING");
        original.write_all(b"PONG").await.unwrap();
        closure(&mut original).await;
        let (mut cancelled, _) = listener.accept().await.unwrap();
        closure(&mut cancelled).await;
        assert!(
            tokio::time::timeout(Duration::from_millis(100), listener.accept())
                .await
                .is_err()
        );
    });
    for (mode, expected, outbound) in [(0, 4, 1), (1, 1, 1), (2, 2, 0)] {
        let (request, control) = fixture.request("mixed-version-original-stream", mode);
        let report = fixture.backend.invoke_contained(request, &control).await;
        let GuestOutcome::Returned {
            output,
            consumption,
            ..
        } = report.outcome.unwrap()
        else {
            panic!("companion mode {mode} trapped");
        };
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&output).unwrap(),
            serde_json::json!([expected]),
            "mode {mode}"
        );
        let final_budget = control
            .budget
            .finalize_at(Some(&consumption), Instant::now());
        assert!(final_budget.violation().is_none(), "{final_budget:?}");
        assert_eq!(final_budget.consumption().outbound_requests, outbound);
        assert_eq!(report.cleanup, ExecutionCleanup::Reusable);
        drop(output);
        fixture.idle();
        assert_eq!(control.budget.outstanding_reservations(), 0);
        assert_eq!(control.budget.host_memory_bytes(), 0);
        assert_eq!(fixture.io.snapshot(), IoSnapshot::default());
        assert_eq!(fixture.pools.snapshot().unwrap().connections, 0);
        println!(
            "NONBLOCKING_STREAM_CASE {}",
            serde_json::json!({
                "scenario": mode, "value": expected, "outboundRequests": final_budget.consumption().outbound_requests,
                "hostMemoryBytesAfterCleanup": control.budget.host_memory_bytes(), "liveConnections": fixture.pools.snapshot().unwrap().connections,
            })
        );
    }
    tokio::time::timeout(Duration::from_secs(3), peer)
        .await
        .unwrap()
        .unwrap();
}
