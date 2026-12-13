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
    use rustls_upstream as rustls;
    use std::time::Duration;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    use super::peer::Peer;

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
            node.streams.take().unwrap().shutdown().await;
        }
    }
}
