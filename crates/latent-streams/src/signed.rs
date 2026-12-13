//! Private test executable. No library or standalone node links this root.
#![cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
#![forbid(unsafe_code)]
extern crate self as latent_streams;

include!("implementation.rs");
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

mod signed_host_tls {
    use crate::{StreamTlsConfig, StreamTrustRoot, outbound, tests::config};
    use latent_activation::ActivationOutcome;
    use latent_policy::capability::StreamTransport;
    use rustls_upstream as rustls;
    use sha2::{Digest, Sha256};
    use std::{sync::Arc, time::Duration};
    use tokio::{
        io::{AsyncReadExt, AsyncWriteExt},
        net::TcpListener,
    };
    use tokio_rustls::TlsAcceptor;

    include!("tests/tls/peer.rs");

    #[tokio::test]
    async fn signed_tls_handshake_trap_and_recovery() {
        for version in [&rustls::version::TLS13, &rustls::version::TLS12] {
            let peer = Peer::with_versions(&[version]).await;
            let root = tempfile::tempdir().unwrap();
            let port = peer.listener.local_addr().unwrap().port();
            let mut node =
                outbound::configured_with_configuration(root.path(), port, peer.config()).await;
            for (id, mode) in [
                ("signed-tls-open", 2),
                ("signed-tls-trap", 1),
                ("signed-tls-fresh", 2),
            ] {
                let call = node.manager.start(node.request(id, mode)).unwrap();
                let serve = async {
                    let (socket, _) = peer.listener.accept().await.unwrap();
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
                let (receipt, ()) = tokio::time::timeout(Duration::from_secs(10), async {
                    tokio::join!(call, serve)
                })
                .await
                .expect("component and TLS peer must complete");
                if mode == 1 {
                    let ActivationOutcome::Failed { error, .. } = receipt.outcome else {
                        panic!("expected the signed terminal trap")
                    };
                    assert_eq!(error.code, latent_core::PlatformErrorCode::GuestTrap);
                } else {
                    outbound::success(receipt);
                }
                outbound::idle(&node).await;
            }
            assert_eq!(node.backend.resource_snapshot().stores_created, 3);
            node.streams.take().unwrap().shutdown().await;
        }
    }
}
