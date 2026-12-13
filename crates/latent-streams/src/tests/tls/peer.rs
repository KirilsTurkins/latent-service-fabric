use crate::{tests::config, StreamTlsConfig, StreamTrustRoot};
use latent_policy::capability::StreamTransport;
use rustls_upstream as rustls;
use sha2::{Digest, Sha256};
use std::sync::Arc;
use tokio::net::TcpListener;
use tokio_rustls::TlsAcceptor;

pub(super) struct Peer {
    pub(super) listener: TcpListener,
    pub(super) acceptor: TlsAcceptor,
    pub(super) directory: tempfile::TempDir,
    pub(super) root: StreamTrustRoot,
}
impl Peer {
    pub(super) async fn new() -> Self {
        Self::with_versions(&[&rustls::version::TLS13, &rustls::version::TLS12]).await
    }
    pub(super) async fn with_versions(
        versions: &[&'static rustls::SupportedProtocolVersion],
    ) -> Self {
        Self::with_tickets(versions, 0).await
    }

    pub(super) async fn with_tickets(
        versions: &[&'static rustls::SupportedProtocolVersion],
        tickets: usize,
    ) -> Self {
        use std::os::unix::fs::PermissionsExt;
        let certified = rcgen::generate_simple_self_signed(vec!["stream.test".into()]).unwrap();
        let key = rustls::pki_types::PrivateKeyDer::Pkcs8(
            rustls::pki_types::PrivatePkcs8KeyDer::from(certified.signing_key.serialize_der()),
        );
        let mut server = rustls::ServerConfig::builder_with_provider(Arc::new(
            rustls::crypto::ring::default_provider(),
        ))
        .with_protocol_versions(versions)
        .unwrap()
        .with_no_client_auth()
        .with_single_cert(vec![certified.cert.der().clone()], key)
        .unwrap();
        server.send_tls13_tickets = tickets;
        let directory = tempfile::tempdir().unwrap();
        std::fs::set_permissions(directory.path(), std::fs::Permissions::from_mode(0o700)).unwrap();
        let path = directory.path().join("root.der");
        std::fs::write(&path, certified.cert.der()).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600)).unwrap();
        let root = StreamTrustRoot {
            file: path,
            sha256: format!(
                "sha256:{:x}",
                latent_core::digest::HexDigest(Sha256::digest(certified.cert.der()))
            ),
        };
        Self {
            listener: TcpListener::bind("127.0.0.1:0").await.unwrap(),
            acceptor: TlsAcceptor::from(Arc::new(server)),
            directory,
            root,
        }
    }
    pub(super) fn config(&self) -> crate::StreamProviderConfig {
        let mut value = config();
        let destination = &mut value.destinations[0];
        destination.endpoint.host = "stream.test".into();
        destination.endpoint.port = self.listener.local_addr().unwrap().port();
        destination.endpoint.transport = StreamTransport::HostTls;
        destination.tls = Some(StreamTlsConfig {
            server_name: "stream.test".into(),
            roots: vec![self.root.clone()],
        });
        value
    }
}
