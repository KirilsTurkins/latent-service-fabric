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

    // Prove the same listener can resume a standard client before checking
    // the provider. Keep all resumable state confined to the control client.
    async fn resumable_peer(version: &'static rustls::SupportedProtocolVersion) -> Peer {
        use rustls::pki_types::{CertificateDer, ServerName};
        use rustls::HandshakeKind::{Full, Resumed};
        use std::sync::Arc;
        let peer = Peer::with_tickets(&[version], 2).await;
        let mut roots = rustls::RootCertStore::empty();
        roots
            .add(CertificateDer::from(
                std::fs::read(&peer.root.file).unwrap(),
            ))
            .unwrap();
        let mut config = rustls::ClientConfig::builder_with_provider(Arc::new(
            rustls::crypto::ring::default_provider(),
        ))
        .with_protocol_versions(&[version])
        .unwrap()
        .with_root_certificates(roots)
        .with_no_client_auth();
        config.resumption = rustls::client::Resumption::in_memory_sessions(1);
        let connector = tokio_rustls::TlsConnector::from(Arc::new(config));
        for expected in [Full, Resumed] {
            let client = async {
                let socket = tokio::net::TcpStream::connect(peer.listener.local_addr().unwrap())
                    .await
                    .unwrap();
                let name = ServerName::try_from("stream.test").unwrap();
                let mut stream = connector.connect(name, socket).await.unwrap();
                // Reading application data also consumes preceding TLS 1.3 tickets.
                assert_eq!(stream.read_u8().await.unwrap(), 42);
                assert_eq!(stream.get_ref().1.handshake_kind(), Some(expected));
                stream.write_u8(43).await.unwrap();
                stream.flush().await.unwrap();
            };
            let server = async {
                let (socket, _) = peer.listener.accept().await.unwrap();
                let mut stream = peer.acceptor.accept(socket).await.unwrap();
                assert_eq!(stream.get_ref().1.handshake_kind(), Some(expected));
                stream.write_u8(42).await.unwrap();
                stream.flush().await.unwrap();
                assert_eq!(stream.read_u8().await.unwrap(), 43);
            };
            tokio::time::timeout(Duration::from_secs(5), async {
                tokio::join!(client, server)
            })
            .await
            .expect("TLS resumption control stalled");
        }
        peer
    }

    fn assert_fresh(server: &rustls::ServerConnection) {
        assert!(
            matches!(
                server.handshake_kind(),
                Some(
                    rustls::HandshakeKind::Full | rustls::HandshakeKind::FullWithHelloRetryRequest
                )
            ),
            "a signed activation must perform its own handshake"
        );
    }

    async fn cancel_opening(peer: &Peer, node: &crate::fixture::Fixture) {
        let lifecycle = &node.streams.as_ref().unwrap().lifecycle;
        let id = ActivationId("cancel-opening".into());
        let mut call = Box::pin(
            node.manager
                .start(request(node, "tenant-a", &id.0, 2))
                .unwrap(),
        );
        // Parse the actual ClientHello but don't send the server flight yet.
        // No connection handle has been returned to the calling guest.
        let hello = tokio::select! {
            receipt = &mut call => panic!("early terminal result: {:?}", receipt.outcome),
            hello = async {
                let (socket, _) = peer.listener.accept().await.unwrap();
                tokio_rustls::LazyConfigAcceptor::new(rustls::server::Acceptor::default(), socket)
                    .await.unwrap()
            } => hello,
        };
        assert_eq!(hello.client_hello().server_name(), Some("stream.test"));
        let held = lifecycle.status().unwrap();
        assert_eq!(held.occupied_connection_slots, 1);
        assert_eq!(held.available_connection_slots, 0);
        assert_eq!(held.usage.opening_owners, 1);
        assert_eq!(held.usage.owners, 1);
        assert_eq!(held.usage.connections, 0);
        assert_eq!(held.usage.accepted_write_bytes, 0);
        assert_eq!(held.usage.delivered_read_bytes, 0);
        assert_eq!(node.backend.resource_snapshot().live_stores, 1);
        for (tenant, expected) in [
            ("tenant-b", CancelDisposition::NotFound),
            ("tenant-a", CancelDisposition::Accepted),
        ] {
            assert_eq!(
                node.manager
                    .cancel_for(&TenantId(tenant.into()), &id, "handshake")
                    .unwrap(),
                expected
            );
        }
        let ActivationOutcome::Failed { error, .. } = call.await.outcome else {
            panic!("cancelled handshake succeeded")
        };
        assert_eq!(error.code, PlatformErrorCode::Cancelled);
        outbound::idle(node).await;
        let released = lifecycle.status().unwrap();
        assert_eq!(released.usage.opening_owners, 0);
        assert_eq!(released.available_connection_slots, 1);
        assert_eq!(released.occupied_connection_slots, 0);
        assert!(tokio::time::timeout(
            ProviderPoolLimits::default().initial_backoff,
            peer.listener.accept()
        )
        .await
        .is_err());

        let fresh = node
            .manager
            .start(request(node, "tenant-b", "after-opening", 2))
            .unwrap();
        let recover = async {
            let (socket, _) = peer.listener.accept().await.unwrap();
            let mut stream = peer.acceptor.accept(socket).await.unwrap();
            assert_fresh(stream.get_ref().1);
            let mut input = [0; 4];
            stream.read_exact(&mut input).await.unwrap();
            assert_eq!(&input, b"PING");
            // Resume the stale server flight only while the new Store is live.
            assert!(hello
                .into_stream(peer.acceptor.config().clone())
                .await
                .is_err());
            assert_eq!(node.backend.resource_snapshot().live_stores, 1);
            stream.write_all(b"PONG").await.unwrap();
            stream.shutdown().await.unwrap();
        };
        let (receipt, ()) = tokio::join!(fresh, recover);
        outbound::success(receipt);
        outbound::idle(node).await;
        assert_eq!(node.backend.resource_snapshot().stores_created, 2);
    }

    #[tokio::test]
    async fn signed_tls_cancel_before_handle_releases_only_the_original_opening() {
        for version in [&rustls::version::TLS13, &rustls::version::TLS12] {
            let peer = resumable_peer(version).await;
            let root = tempfile::tempdir().unwrap();
            let mut config = peer.config();
            config.limits.maximum_connections = 1;
            config.limits.maximum_connections_per_tenant = 1;
            config.limits.maximum_connections_per_activation = 1;
            let mut node = configured_pair(root.path(), config).await;
            tokio::time::timeout(Duration::from_secs(10), cancel_opening(&peer, &node))
                .await
                .expect("cancelled opening or fresh connection stalled");
            node.streams.take().unwrap().shutdown().await;
        }
    }

    async fn interrupted_read(
        node: &crate::fixture::Fixture,
        peer: &Peer,
        replacement: Option<&Peer>,
    ) {
        let accept_ping = || async {
            let (socket, _) = peer.listener.accept().await.unwrap();
            let mut stream = peer.acceptor.accept(socket).await.unwrap();
            assert_fresh(stream.get_ref().1);
            let mut input = [0; 4];
            stream.read_exact(&mut input).await.unwrap();
            assert_eq!(&input, b"PING");
            stream
        };
        let id = ActivationId(if replacement.is_some() {
            "tls-rotate-read".into()
        } else {
            "tls-cancel-read".into()
        });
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
        if let Some(next) = replacement {
            rotate_trust(node, peer, next);
            let ActivationOutcome::Failed {
                error, consumption, ..
            } = original.await.outcome
            else {
                panic!("revoked pending TLS read succeeded")
            };
            // Mode 2 traps on a failed operation after connecting.
            assert_eq!(error.code, PlatformErrorCode::GuestTrap);
            assert_eq!(consumption.outbound_requests, 1);
            let mut byte = [0];
            match old.read(&mut byte).await {
                Ok(0) => {}
                Err(error)
                    if matches!(
                        error.kind(),
                        std::io::ErrorKind::ConnectionReset | std::io::ErrorKind::UnexpectedEof
                    ) => {}
                other => panic!("rotated stream did not close: {other:?}"),
            }
            outbound::idle(node).await;
            return;
        }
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

    fn rotate_trust(node: &crate::fixture::Fixture, peer: &Peer, next: &Peer) {
        let owners = node.streams.as_ref().unwrap();
        let lifecycle = &owners.lifecycle;
        let before = lifecycle.reference().unwrap();
        let mut config = peer.config();
        std::fs::copy(&next.root.file, &peer.root.file).unwrap();
        let stale = lifecycle.rotate_tls_for_accounting_reference(1, 2, config.clone());
        assert_eq!(stale.err().unwrap().code, crate::StreamErrorCode::TlsFailed);
        assert_eq!(lifecycle.reference().unwrap().configuration_epoch(), 1);
        assert_eq!(lifecycle.status().unwrap().usage.pending_operations, 1);
        config.destinations[0].tls.as_mut().unwrap().roots[0].sha256 = next.root.sha256.clone();
        let after = lifecycle
            .rotate_tls_for_accounting_reference(1, 2, config)
            .unwrap();
        assert_eq!(after.configuration_epoch(), 2);
        assert_ne!(before.configuration_digest(), after.configuration_digest());
        assert_eq!(owners.pools.snapshot().unwrap().connections, 1);
    }

    async fn adopt_trust(
        node: &crate::fixture::Fixture,
        peer: &Peer,
        trusted: &Peer,
        refused: &Peer,
        epoch: u64,
    ) {
        let owners = node.streams.as_ref().unwrap();
        let stores = node.backend.resource_snapshot().stores_created;
        let stale = node
            .manager
            .start(request(node, "tenant-b", &format!("stale-tls-{epoch}"), 2))
            .unwrap()
            .await;
        let ActivationOutcome::Failed { error, .. } = stale.outcome else {
            panic!("stale binding admitted after TLS rotation")
        };
        assert_eq!(error.code, PlatformErrorCode::PermissionDenied);
        assert_eq!(node.backend.resource_snapshot().stores_created, stores);
        outbound::idle(node).await;
        owners.adopt_rotation(node).await;
        // One public name and listener throughout. Reject the old certificate even
        // when the original root file is back on disk before a new installation.
        let call = node
            .manager
            .start(request(node, "tenant-a", &format!("old-root-{epoch}"), 2))
            .unwrap();
        let reject = async {
            let (socket, _) = peer.listener.accept().await.unwrap();
            assert!(refused.acceptor.accept(socket).await.is_err());
        };
        let (receipt, ()) = tokio::join!(call, reject);
        let ActivationOutcome::Succeeded(success) = receipt.outcome else {
            panic!("expected typed trust refusal in epoch {epoch}")
        };
        assert_eq!(
            serde_json::from_slice::<Vec<u32>>(&success.output).unwrap(),
            [1007]
        );
        assert_eq!(success.consumption.outbound_requests, 1);
        outbound::idle(node).await;
        assert!(tokio::time::timeout(
            ProviderPoolLimits::default().initial_backoff,
            peer.listener.accept()
        )
        .await
        .is_err());
        for (tenant, id) in [("tenant-b", "foreign"), ("tenant-a", "primary")] {
            let call = node
                .manager
                .start(request(node, tenant, &format!("{id}-tls-{epoch}"), 2))
                .unwrap();
            let serve = async {
                let (socket, _) = peer.listener.accept().await.unwrap();
                let mut stream = trusted.acceptor.accept(socket).await.unwrap();
                assert_fresh(stream.get_ref().1);
                let mut request = [0; 4];
                stream.read_exact(&mut request).await.unwrap();
                assert_eq!(&request, b"PING");
                stream.write_all(b"PONG").await.unwrap();
                stream.shutdown().await.unwrap();
            };
            let (receipt, ()) = tokio::join!(call, serve);
            outbound::success(receipt);
            outbound::idle(node).await;
        }
        assert_eq!(
            owners.lifecycle.status().unwrap().configuration_epoch,
            epoch
        );
        assert_eq!(node.backend.resource_snapshot().stores_created, stores + 3);
    }

    async fn recover_trust(node: &crate::fixture::Fixture, peer: &Peer, next: &Peer) {
        let original = std::fs::read(&peer.root.file).unwrap();
        interrupted_read(node, peer, Some(next)).await;
        let lifecycle = &node.streams.as_ref().unwrap().lifecycle;
        std::fs::write(&peer.root.file, original).unwrap();
        // Reinstalling the former content must still compare the active epoch.
        for (expected, proposed) in [(1, 3), (2, 1), (2, 2)] {
            let result =
                lifecycle.rotate_tls_for_accounting_reference(expected, proposed, peer.config());
            assert_eq!(result.err().unwrap().code, crate::StreamErrorCode::Revoked);
            assert_eq!(lifecycle.status().unwrap().configuration_epoch, 2);
        }
        adopt_trust(node, peer, next, peer, 2).await;
        let restored = lifecycle
            .rotate_tls_for_accounting_reference(2, 3, peer.config())
            .unwrap();
        assert_eq!(restored.configuration_epoch(), 3);
        adopt_trust(node, peer, peer, next, 3).await;
    }

    #[tokio::test]
    async fn signed_tls_handshake_trap_and_recovery() {
        for version in [&rustls::version::TLS13, &rustls::version::TLS12] {
            let peer = resumable_peer(version).await;
            let root = tempfile::tempdir().unwrap();
            let other = resumable_peer(version).await;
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
                    assert_fresh(stream.get_ref().1);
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
                interrupted_read(&node, &peer, None),
            )
            .await
            .expect("signed cancellation or tenant recovery stalled");
            assert_eq!(node.backend.resource_snapshot().stores_created, 7);
            tokio::time::timeout(Duration::from_secs(10), recover_trust(&node, &peer, &other))
                .await
                .expect("signed live trust rotation stalled");
            assert_eq!(node.backend.resource_snapshot().stores_created, 14);
            node.streams.take().unwrap().shutdown().await;
        }
    }
}
