//! Private test executable. No library or standalone node links this root.
#![cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
#![forbid(unsafe_code)]
extern crate self as latent_streams;

mod config;
mod connection;
mod connection_registry;
mod implementation;
mod kernel;
mod lifecycle;
mod maintenance;
mod provider;
mod strong_owner;
mod tls;
mod transport;

pub use implementation::*;
const SIGNED_TLS_FIXTURE: bool = true;

mod tests {
    pub(crate) mod fixture;
    pub(crate) fn config() -> crate::StreamProviderConfig {
        crate::outbound::configuration(25)
    }
}

#[path = "../../latent-wasmtime/tests/local_service/component.rs"]
mod component;
#[path = "../../latent-wasmtime/tests/local_service/fixture.rs"]
mod fixture;
#[path = "../../latent-wasmtime/tests/local_service/outbound.rs"]
mod outbound;
#[path = "../../latent-wasmtime/tests/guest_sdk/package.rs"]
mod package;
#[path = "../../latent-wasmtime/tests/local_service/packages.rs"]
mod packages;
#[path = "../../latent-signing/tests/build_provenance/support.rs"]
mod provenance;
#[path = "../../latent-wasmtime/tests/generic_backend/support.rs"]
mod support;
mod runtime {
    pub(super) use crate::{package, provenance};
}

#[path = "tests/tls/peer.rs"]
mod peer;

mod signed_host_tls {
    use crate::outbound::{
        self,
        cross_tenant::{configured_pair, request},
    };
    use latent_activation::ActivationOutcome;
    use latent_capabilities::broker::pools::ProviderPoolLimits;
    use latent_core::{ActivationId, CancelDisposition, PlatformErrorCode, TenantId};
    use rustls_upstream as rustls;
    use std::time::Duration;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    use super::peer::Peer;

    async fn cancellation_and_late_reply(node: &crate::fixture::Fixture, peer: &Peer) {
        let accept_ping = || async {
            let (socket, _) = peer.listener.accept().await.unwrap();
            let mut stream = peer.acceptor.accept(socket).await.unwrap();
            let mut input = [0; 4];
            stream.read_exact(&mut input).await.unwrap();
            assert_eq!(&input, b"PING");
            stream
        };
        let id = ActivationId("tls-cancel-read".into());
        let mut original = Box::pin(
            node.manager
                .start(request(node, "tenant-a", &id.0, 2))
                .unwrap(),
        );
        let mut old = tokio::select! {
            receipt = &mut original => panic!("early terminal result: {:?}", receipt.outcome),
            stream = accept_ping() => stream,
        };
        old.write_all(b"P").await.unwrap();
        old.flush().await.unwrap();
        let lifecycle = &node.streams.as_ref().unwrap().lifecycle;
        tokio::select! {
            receipt = &mut original => panic!("did not wait for the rest: {:?}", receipt.outcome),
            () = async {
                loop {
                    if let Ok(status) = lifecycle.status() {
                        let usage = status.usage;
                        if usage.delivered_read_bytes == 1 && usage.pending_operations == 1 {
                            assert_eq!(usage.connections, 1);
                            assert_eq!(usage.accepted_write_bytes, 4);
                            break;
                        }
                    }
                    tokio::task::yield_now().await;
                }
            } => {}
        }
        assert_eq!(node.backend.resource_snapshot().live_stores, 1);
        for (tenant, expected) in [
            ("tenant-b", CancelDisposition::NotFound),
            ("tenant-a", CancelDisposition::Accepted),
        ] {
            assert_eq!(
                node.manager
                    .cancel_for(&TenantId(tenant.into()), &id, "tls-read")
                    .unwrap(),
                expected
            );
        }
        let ActivationOutcome::Failed {
            error, consumption, ..
        } = original.await.outcome
        else {
            panic!("expected cancelled TLS read")
        };
        assert_eq!(error.code, PlatformErrorCode::Cancelled);
        assert_eq!(consumption.outbound_requests, 1);
        outbound::idle(node).await;
        assert_eq!(node.backend.resource_snapshot().live_stores, 0);

        let mut fresh = Box::pin(
            node.manager
                .start(request(node, "tenant-b", "tls-after-cancel", 2))
                .unwrap(),
        );
        let mut current = tokio::select! {
            receipt = &mut fresh => panic!("early fresh result: {:?}", receipt.outcome),
            stream = accept_ping() => stream,
        };
        assert_eq!(node.backend.resource_snapshot().live_stores, 1);
        // The peer can still try to send after the original Store is gone.
        // Either a local write or a transport error is possible. Only the
        // new peer's exact reply may satisfy the new Store.
        let _ = old.write_all(b"AST").await;
        let _ = old.flush().await;
        drop(old);
        current.write_all(b"PONG").await.unwrap();
        current.shutdown().await.unwrap();
        outbound::success(fresh.await);
        outbound::idle(node).await;
    }

    #[tokio::test]
    async fn signed_tls_handshake_trap_and_recovery() {
        for version in [&rustls::version::TLS13, &rustls::version::TLS12] {
            let peer = Peer::with_versions(&[version]).await;
            let root = tempfile::tempdir().unwrap();
            let other = Peer::with_versions(&[version]).await;
            let mut node = configured_pair(root.path(), peer.config()).await;
            for (tenant, id, mode, wrong_root) in [
                ("tenant-a", "signed-tls-open", 2, false),
                ("tenant-a", "signed-tls-trap", 1, false),
                ("tenant-b", "signed-tls-after-trap", 2, false),
                ("tenant-b", "signed-tls-bad-root", 2, true),
                ("tenant-a", "signed-tls-after-refusal", 2, false),
            ] {
                let call = node
                    .manager
                    .start(request(&node, tenant, id, mode))
                    .unwrap();
                let serve = async {
                    let (socket, _) = peer.listener.accept().await.unwrap();
                    if wrong_root {
                        // Keep the address and server name fixed. Only the issuer changes.
                        assert!(other.acceptor.accept(socket).await.is_err());
                        return;
                    }
                    let mut stream = peer.acceptor.accept(socket).await.unwrap();
                    assert_eq!(stream.get_ref().1.protocol_version(), Some(version.version));
                    let mut bytes = [0; 4];
                    if mode == 1 {
                        match stream.read(&mut bytes).await {
                            Ok(0) => {}
                            Err(err)
                                if matches!(
                                    err.kind(),
                                    std::io::ErrorKind::ConnectionReset
                                        | std::io::ErrorKind::UnexpectedEof
                                ) => {}
                            other => panic!("unexpected application bytes after trap: {other:?}"),
                        }
                    } else {
                        stream.read_exact(&mut bytes).await.unwrap();
                        assert_eq!(&bytes, b"PING");
                        stream.write_all(b"PONG").await.unwrap();
                        stream.shutdown().await.unwrap();
                    }
                };
                let verify = async {
                    let receipt = call.await;
                    if wrong_root {
                        let ActivationOutcome::Succeeded(success) = receipt.outcome else {
                            panic!("expected a typed connection failure")
                        };
                        // The component returns 1000 + the WIT error discriminant.
                        assert_eq!(
                            serde_json::from_slice::<Vec<u32>>(&success.output).unwrap(),
                            [1007]
                        );
                        assert_eq!(success.consumption.outbound_requests, 1);
                    } else if mode == 1 {
                        let ActivationOutcome::Failed { error, .. } = receipt.outcome else {
                            panic!("expected the signed terminal trap")
                        };
                        assert_eq!(error.code, latent_core::PlatformErrorCode::GuestTrap);
                    } else {
                        outbound::success(receipt);
                    }
                };
                tokio::time::timeout(Duration::from_secs(10), async {
                    tokio::join!(verify, serve)
                })
                .await
                .unwrap_or_else(|_| panic!("TLS exchange stalled at {id} {:?}", version.version));
                outbound::idle(&node).await;
                if wrong_root {
                    // This failed dial starts the shared provider's first backoff.
                    // Observe the entire interval before the next tenant's new call.
                    let delay = ProviderPoolLimits::default().initial_backoff;
                    assert!(
                        tokio::time::timeout(delay, peer.listener.accept())
                            .await
                            .is_err(),
                        "unexpected reconnect after trust refusal"
                    );
                }
            }
            assert_eq!(node.backend.resource_snapshot().stores_created, 5);
            tokio::time::timeout(
                Duration::from_secs(10),
                cancellation_and_late_reply(&node, &peer),
            )
            .await
            .expect("signed cancellation or tenant recovery stalled");
            assert_eq!(node.backend.resource_snapshot().stores_created, 7);
            node.streams.take().unwrap().shutdown().await;
        }
    }
}
