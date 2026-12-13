//! Real TLS peers and existing broker/Io/activation owners, not language proof.
use super::{config, fixture::Fixture};
use crate::StreamErrorCode;
use latent_capabilities::broker::network::{
    OutboundStreamInvoker, StreamConnectRequest, StreamInterest, StreamShutdown,
};
use latent_policy::capability::StreamTransport;
// Peer fixtures keep the ordinary upstream TLS type; only the provider is bounded.
use rustls_upstream as rustls;
use sha2::{Digest, Sha256};
use std::{
    sync::Arc,
    time::{Duration, Instant},
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};
use tokio_rustls::TlsAcceptor;

mod abort;

#[cfg(target_os = "linux")]
fn stack_sample(label: &str, tls12: bool, phase: &str) {
    use std::io::{BufRead, BufReader};
    if std::env::var_os("LSF_TEST_TLS_STACK_RESIDENCY").is_none() {
        return;
    }
    let marker = 0_u8;
    let address = std::ptr::from_ref(&marker).addr();
    let input = BufReader::new(std::fs::File::open("/proc/self/smaps").unwrap());
    let mut mapping = None;
    for line in input.lines().take(65_536) {
        let line = line.unwrap();
        let mut fields = line.split_ascii_whitespace();
        let key = fields.next().unwrap();
        if let Some((start, end)) = key.split_once('-') {
            let start = usize::from_str_radix(start, 16).unwrap();
            let end = usize::from_str_radix(end, 16).unwrap();
            assert!(mapping.is_none());
            if (start..end).contains(&address) {
                assert_eq!(fields.next(), Some("rw-p"));
                mapping = Some(end - start);
            }
        } else if let (Some(size), "Rss:") = (mapping, key) {
            let resident = fields.next().unwrap().parse::<usize>().unwrap() * 1024;
            assert_eq!(fields.next(), Some("kB"));
            assert!((1..=size).contains(&resident));
            println!("{label} tls12={tls12} phase={phase} mapping={size} rss={resident}");
            return;
        }
    }
    panic!("TLS worker stack mapping unavailable");
}

mod peer;
use peer::Peer;
pub(crate) async fn broker_peer() -> (
    crate::StreamProviderConfig,
    TcpListener,
    TlsAcceptor,
    tempfile::TempDir,
) {
    let peer = Peer::new().await;
    (peer.config(), peer.listener, peer.acceptor, peer.directory)
}

fn request(fixture: &Fixture) -> StreamConnectRequest {
    StreamConnectRequest {
        endpoint: fixture.provider.inner.config.destinations[0]
            .endpoint
            .clone(),
        timeout_millis: None,
    }
}

#[tokio::test]
async fn unqualified_tls_installation_fails_before_contact_and_leaves_no_owner() {
    let peer = Peer::new().await;
    let fixture = Fixture::new(config());
    let before = fixture.pools.snapshot().unwrap();
    let failure = crate::StreamProvider::install_for_qualification(
        fixture.pools.clone(),
        "tls-unqualified",
        1,
        0,
        peer.config(),
    )
    .err()
    .unwrap();
    assert_eq!(failure.code, StreamErrorCode::Unsupported);
    assert!(
        tokio::time::timeout(Duration::from_millis(20), peer.listener.accept())
            .await
            .is_err()
    );
    assert_eq!(
        fixture.io.snapshot(),
        latent_capabilities::broker::io::IoSnapshot::default()
    );
    assert_eq!(fixture.pools.snapshot().unwrap(), before);
    fixture.clean().await;
}

#[tokio::test]
async fn direct_host_tls_validates_peer_transfers_and_retires_original_charges() {
    let peer = Peer::new().await;
    let fixture = Fixture::for_tls_accounting(peer.config());
    let original = fixture.provider.reference();
    let (send_data, allow_data) = tokio::sync::oneshot::channel();
    let (send_close, allow_close) = tokio::sync::oneshot::channel();
    let server = tokio::spawn(async move {
        let (socket, _) = peer.listener.accept().await.unwrap();
        let mut tls = peer.acceptor.accept(socket).await.unwrap();
        let mut message = [0; 4];
        tls.read_exact(&mut message).await.unwrap();
        assert_eq!(&message, b"PING");
        allow_data.await.unwrap();
        tls.write_all(b"one").await.unwrap();
        tls.write_all(b"two").await.unwrap();
        allow_close.await.unwrap();
        tls.shutdown().await.unwrap();
        drop(peer.directory);
    });
    let (session, control) = fixture.session(5000);
    let control_session_bytes = control.native_session_bytes();
    let stream = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    assert!(control.budget.host_memory_bytes() >= 256 * 1024);
    assert_eq!(
        stream.write(b"PING".to_vec(), None).unwrap().await.unwrap(),
        4
    );
    assert_eq!(
        stream.shutdown(StreamShutdown::Send).err().unwrap().code,
        StreamErrorCode::Unsupported
    );
    assert_eq!(
        stream
            .ready(StreamInterest::Readable, Some(0))
            .unwrap()
            .await
            .unwrap_err()
            .code,
        StreamErrorCode::Timeout
    );
    assert!(
        stream
            .ready(StreamInterest::Writable, Some(0))
            .unwrap()
            .await
            .unwrap()
            .writable
    );
    // Let only the observation expire before its first poll. The peer
    // still owns the original session and has not sent any application data.
    let waiting = stream.ready(StreamInterest::Readable, Some(1)).unwrap();
    tokio::time::sleep(Duration::from_millis(5)).await;
    let elapsed = waiting.await.unwrap_err();
    assert_eq!(elapsed.code, StreamErrorCode::Timeout);
    assert!(elapsed.may_have_applied);
    assert_eq!(elapsed.accepted_prefix_bytes, 0);
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 0);
    send_data.send(()).unwrap();
    let mut bytes = Vec::new();
    while bytes.len() < 6 {
        let mut chunk = stream.read(2, None).unwrap().await.unwrap().unwrap();
        bytes.extend_from_slice(&chunk.copy_bytes().unwrap());
        if bytes.len() == 2 {
            // The third byte of the first TLS record is already decrypted.
            for interest in [StreamInterest::Readable, StreamInterest::Either] {
                assert!(
                    stream
                        .ready(interest, Some(0))
                        .unwrap()
                        .await
                        .unwrap()
                        .readable
                );
                assert_eq!(stream.inspect().delivered_read_bytes, 2);
            }
        }
    }
    assert_eq!(bytes, b"onetwo");
    assert_eq!(
        stream
            .ready(StreamInterest::Readable, Some(0))
            .unwrap()
            .await
            .unwrap_err()
            .code,
        StreamErrorCode::Timeout
    );
    send_close.send(()).unwrap();
    assert!(stream.read(2, None).unwrap().await.unwrap().is_none());
    assert!(
        stream
            .ready(StreamInterest::Readable, Some(0))
            .unwrap()
            .await
            .unwrap()
            .readable
    );
    assert_eq!(stream.inspect().accepted_write_bytes, 4);
    assert_eq!(
        fixture.provider.reference().configuration_digest(),
        original.configuration_digest()
    );
    stream.close().await.unwrap();
    tokio::time::timeout(Duration::from_secs(1), server)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(control.budget.host_memory_bytes(), control_session_bytes);
    drop(original);
    drop(session);
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[tokio::test]
async fn wrong_tls_hostname_fails_closed_without_cleartext_fallback() {
    let peer = Peer::new().await;
    let mut configuration = peer.config();
    configuration.destinations[0].endpoint.host = "wrong.stream.test".into();
    configuration.destinations[0]
        .tls
        .as_mut()
        .unwrap()
        .server_name = "wrong.stream.test".into();
    let fixture = Fixture::for_tls_accounting(configuration);
    let server = tokio::spawn(async move {
        let (socket, _) = peer.listener.accept().await.unwrap();
        assert!(peer.acceptor.accept(socket).await.is_err());
    });
    let (session, control) = fixture.session(5000);
    let control_session_bytes = control.native_session_bytes();
    let result = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await;
    assert_eq!(result.err().unwrap().code, StreamErrorCode::TlsFailed);
    tokio::time::timeout(Duration::from_secs(1), server)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(control.budget.host_memory_bytes(), control_session_bytes);
    assert_eq!(fixture.provider.usage().unwrap().connections, 0);
    drop(session);
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[tokio::test]
async fn protected_root_replacement_digest_and_link_denials_precede_contact() {
    use std::os::unix::{fs::symlink, fs::PermissionsExt};
    let peer = Peer::new().await;
    let mut configuration = peer.config();
    let tls = configuration.destinations[0].tls.as_mut().unwrap();
    tls.roots[0].sha256 = format!("sha256:{}", "0".repeat(64));
    assert_eq!(
        crate::tls::configure(tls).err().unwrap().code,
        StreamErrorCode::TlsFailed
    );
    tls.roots[0] = peer.root.clone();
    let alias = peer.directory.path().join("alias.der");
    symlink(&peer.root.file, &alias).unwrap();
    tls.roots[0].file = alias;
    assert_eq!(
        crate::tls::configure(tls).err().unwrap().code,
        StreamErrorCode::TlsFailed
    );
    tls.roots[0] = peer.root.clone();
    std::fs::set_permissions(&peer.root.file, std::fs::Permissions::from_mode(0o622)).unwrap();
    assert_eq!(
        crate::tls::configure(tls).err().unwrap().code,
        StreamErrorCode::TlsFailed
    );
    assert!(
        tokio::time::timeout(Duration::from_millis(20), peer.listener.accept())
            .await
            .is_err()
    );
}

#[tokio::test]
async fn stalled_tls_handshake_uses_original_deadline_and_physical_owner() {
    let peer = Peer::new().await;
    let fixture = Fixture::for_tls_accounting(peer.config());
    let server = tokio::spawn(async move {
        let (mut socket, _) = peer.listener.accept().await.unwrap();
        let mut bytes = Vec::new();
        socket.read_to_end(&mut bytes).await.unwrap();
        assert!(!bytes.is_empty()); // A single real ClientHello, no fallback.
    });
    let (session, control) = fixture.session(200);
    let control_session_bytes = control.native_session_bytes();
    let began = Instant::now();
    let result = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await;
    assert!(matches!(
        result.err().unwrap().code,
        StreamErrorCode::Timeout | StreamErrorCode::Cancelled
    ));
    assert!(began.elapsed() < Duration::from_secs(2));
    tokio::time::timeout(Duration::from_secs(1), server)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(control.budget.host_memory_bytes(), control_session_bytes);
    drop(session);
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[tokio::test]
async fn tls_rotation_preserves_pending_original_owner_until_peer_socket_retires() {
    use crate::StreamLifecycle;
    let peer = Peer::new().await;
    let mut configuration = peer.config();
    let next = Peer::new().await;
    let fixture = Fixture::for_tls_accounting(configuration.clone());
    let lifecycle =
        StreamLifecycle::from_installed_for_qualification("streams", fixture.provider.clone())
            .unwrap();
    let (entered, acknowledged) = tokio::sync::oneshot::channel();
    let server = tokio::spawn(async move {
        let (socket, _) = peer.listener.accept().await.unwrap();
        let mut tls = peer.acceptor.accept(socket).await.unwrap();
        entered.send(()).unwrap();
        let mut byte = [0];
        assert!(matches!(tls.read(&mut byte).await, Ok(0) | Err(_)));
    });
    let (session, control) = fixture.session(5000);
    let control_session_bytes = control.native_session_bytes();
    let stream = lifecycle
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    acknowledged.await.unwrap();
    let pending = stream.read(4096, None).unwrap();
    assert_eq!(lifecycle.status().unwrap().usage.pending_operations, 1);
    std::fs::copy(&next.root.file, &peer.root.file).unwrap();
    let stale = lifecycle.rotate_tls_for_accounting_reference(1, 2, configuration.clone());
    assert_eq!(stale.err().unwrap().code, StreamErrorCode::TlsFailed);
    assert_eq!(lifecycle.reference().unwrap().configuration_epoch(), 1);
    assert_eq!(lifecycle.status().unwrap().usage.pending_operations, 1);
    configuration.destinations[0].tls.as_mut().unwrap().roots[0].sha256 = next.root.sha256;
    let replacement = lifecycle
        .rotate_tls_for_accounting_reference(1, 2, configuration)
        .unwrap();
    assert_eq!(replacement.configuration_epoch(), 2);
    assert_eq!(fixture.pools.snapshot().unwrap().connections, 1);
    assert!(control.budget.host_memory_bytes() >= 256 * 1024);
    assert!(lifecycle.start(&session, request(&fixture)).is_err());
    assert_eq!(pending.await.err().unwrap().code, StreamErrorCode::Revoked);
    tokio::time::timeout(Duration::from_secs(1), server)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(lifecycle.status().unwrap().usage.connections, 0);
    assert!(control.budget.host_memory_bytes() > 0);
    drop(stream);
    assert_eq!(control.budget.host_memory_bytes(), control_session_bytes);
    drop(session);
    drop(replacement);
    drop(lifecycle);
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[tokio::test]
async fn rotated_host_tls_root_authenticates_the_new_peer_on_the_same_endpoint() {
    let peer = Peer::new().await;
    let next = Peer::new().await;
    let mut configuration = peer.config();
    let fixture = Fixture::for_tls_accounting(configuration.clone());
    let lifecycle = crate::StreamLifecycle::from_installed_for_qualification(
        "streams",
        fixture.provider.clone(),
    )
    .unwrap();
    std::fs::copy(&next.root.file, &peer.root.file).unwrap();
    configuration.destinations[0].tls.as_mut().unwrap().roots[0].sha256 = next.root.sha256;
    let reference = lifecycle
        .rotate_tls_for_accounting_reference(1, 2, configuration)
        .unwrap();
    let (session, control, activation_request) = fixture.replacement_session(&reference);
    let server = tokio::spawn(async move {
        let (new_socket, _) = peer.listener.accept().await.unwrap();
        let mut tls = next.acceptor.accept(new_socket).await.unwrap();
        let mut byte = [0];
        tls.read_exact(&mut byte).await.unwrap();
        assert_eq!(&byte, b"2");
        drop(tls);
        let (old_socket, _) = peer.listener.accept().await.unwrap();
        assert!(peer.acceptor.accept(old_socket).await.is_err());
    });
    let stream = lifecycle
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    assert_eq!(stream.write(b"2".to_vec(), None).unwrap().await.unwrap(), 1);
    stream.close().await.unwrap();
    let old = lifecycle.start(&session, request(&fixture)).unwrap().await;
    assert_eq!(old.err().unwrap().code, StreamErrorCode::TlsFailed);
    server.await.unwrap();
    drop((session, activation_request, reference, lifecycle));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[path = "maximum_tls.rs"]
mod maximum_tls;

struct MaximumPeer {
    port: u16,
    thread: std::thread::ThreadId,
    certificates: Vec<rustls::pki_types::CertificateDer<'static>>,
}

async fn maximum_peer(tls12: bool, ready: tokio::sync::oneshot::Sender<MaximumPeer>) {
    #[cfg(target_os = "linux")]
    stack_sample("TLS_PEER_STACK", tls12, "before");
    let maximum_tls::Identity {
        roots: certificates,
        chain,
        key,
    } = maximum_tls::generate();
    let version = if tls12 {
        &rustls::version::TLS12
    } else {
        &rustls::version::TLS13
    };
    // TLS1.3 per-entry encoded extension overhead is eight bytes, so 4088
    // OCSP payload bytes fill the unchanged 4096-byte entry-extension cap.
    let mut server = rustls::ServerConfig::builder_with_provider(Arc::new(
        rustls::crypto::ring::default_provider(),
    ))
    .with_protocol_versions(&[version])
    .unwrap()
    .with_no_client_auth()
    .with_single_cert_with_ocsp(chain, key, vec![0; 4088])
    .unwrap();
    server.send_tls13_tickets = 0;
    let acceptor = TlsAcceptor::from(Arc::new(server));
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();

    ready
        .send(MaximumPeer {
            port,
            thread: std::thread::current().id(),
            certificates,
        })
        .unwrap_or_else(|_| panic!("missing maximum TLS client"));
    let (socket, _) = listener.accept().await.unwrap();
    let mut tls = acceptor.accept(socket).await.unwrap();
    assert_eq!(
        tls.get_ref().1.protocol_version(),
        Some(if tls12 {
            rustls::ProtocolVersion::TLSv1_2
        } else {
            rustls::ProtocolVersion::TLSv1_3
        })
    );

    #[cfg(target_os = "linux")]
    stack_sample("TLS_PEER_STACK", tls12, "established");
    let mut message = [0; 4];
    tls.read_exact(&mut message).await.unwrap();
    assert_eq!(&message, b"PING");
    tls.write_all(b"PONG").await.unwrap();
    tls.shutdown().await.unwrap();

    drop(tls);
    drop(acceptor);
    drop(listener);
    #[cfg(target_os = "linux")]
    stack_sample("TLS_PEER_STACK", tls12, "retired");
}

fn maximum_roots(
    directory: &std::path::Path,
    certificates: &[rustls::pki_types::CertificateDer<'static>],
) -> Vec<crate::StreamTrustRoot> {
    use std::os::unix::fs::PermissionsExt;
    let mut roots = Vec::new();
    for (ordinal, cert) in certificates.iter().enumerate() {
        let file = directory.join(format!("root-{ordinal}.der"));
        std::fs::write(&file, cert).unwrap();
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o600)).unwrap();
        roots.push(crate::StreamTrustRoot {
            file,
            sha256: format!(
                "sha256:{:x}",
                latent_core::digest::HexDigest(Sha256::digest(cert))
            ),
        });
    }
    assert_eq!(roots.len(), 8);
    assert_eq!(
        roots
            .iter()
            .map(|root| std::fs::metadata(&root.file).unwrap().len())
            .sum::<u64>(),
        32768
    );
    roots
}

#[tokio::test]
async fn current_maximum_valid_chain_roots_and_stapled_extension_retire_actual_owners() {
    use std::os::unix::fs::PermissionsExt;
    for tls12 in [false, true] {
        #[cfg(target_os = "linux")]
        stack_sample("TLS_STACK", tls12, "before");
        let directory = tempfile::tempdir().unwrap();
        std::fs::set_permissions(directory.path(), std::fs::Permissions::from_mode(0o700)).unwrap();

        // Keep certificate generation and the upstream peer off the provider stack.
        let (ready, endpoint) = tokio::sync::oneshot::channel();
        let peer = tokio::task::spawn_blocking(move || {
            tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap()
                .block_on(async {
                    tokio::time::timeout(Duration::from_secs(10), maximum_peer(tls12, ready))
                        .await
                        .unwrap();
                });
        });
        let MaximumPeer {
            port,
            thread,
            certificates,
        } = endpoint.await.unwrap();
        assert_ne!(thread, std::thread::current().id());
        let roots = maximum_roots(directory.path(), &certificates);
        let mut configuration = config();
        configuration.destinations[0].endpoint.host = "stream.test".into();
        configuration.destinations[0].endpoint.port = port;
        configuration.destinations[0].endpoint.transport = StreamTransport::HostTls;
        configuration.destinations[0].tls = Some(crate::StreamTlsConfig {
            server_name: "stream.test".into(),
            roots,
        });
        let fixture = Fixture::for_tls_accounting(configuration);
        let (session, control) = fixture.session(5000);
        let control_session_bytes = control.native_session_bytes();
        let stream = fixture
            .provider
            .start(&session, request(&fixture))
            .unwrap()
            .await
            .unwrap();
        #[cfg(target_os = "linux")]
        stack_sample("TLS_STACK", tls12, "established");
        let socket_buffers = || {
            let mut active = (0..crate::connection_registry::CAPACITY)
                .filter_map(|index| fixture.provider.inner.connections.snapshot(index).unwrap());
            let buffers = active
                .next()
                .expect("one active TLS connection")
                .host_socket_buffer_sizes();
            assert!(active.next().is_none());
            buffers
        };
        let (send, receive) = socket_buffers();
        let allowance = u64::from(crate::connection::TCP_SOCKET_BUFFER_ALLOWANCE);
        assert!(send > 0 && receive > 0 && (send + receive) as u64 <= allowance);
        assert!(
            control.budget.host_memory_bytes() >= control_session_bytes + allowance + 256 * 1024
        );
        assert_eq!(
            stream.write(b"PING".to_vec(), None).unwrap().await.unwrap(),
            4
        );
        let mut body = Vec::new();
        while let Some(mut chunk) = stream.read(2, None).unwrap().await.unwrap() {
            body.extend_from_slice(&chunk.copy_bytes().unwrap());
        }
        assert_eq!(body, b"PONG");
        assert_eq!(socket_buffers(), (send, receive));
        println!(
            "TLS_SOCKET_BUFFERS tls12={tls12} send={send} receive={receive} allowance={allowance}"
        );
        stream.close().await.unwrap();
        tokio::time::timeout(Duration::from_secs(2), peer)
            .await
            .unwrap()
            .unwrap();
        assert_eq!(control.budget.host_memory_bytes(), control_session_bytes);
        drop(session);
        fixture.clean().await;
        drop(fixture);
        control.assert_native_settled();
        #[cfg(target_os = "linux")]
        stack_sample("TLS_STACK", tls12, "retired");
    }
}

#[tokio::test]
async fn retained_trust_configuration_refunds_only_after_the_last_physical_owner() {
    let peer = Peer::new().await;
    let fixture = Fixture::for_tls_accounting(peer.config());
    let pools = Arc::clone(&fixture.pools);
    let io = Arc::clone(&fixture.io);
    let retained = fixture.provider.inner.tls[0].as_ref().unwrap().clone();
    fixture.provider.retire();
    drop(fixture);
    assert_eq!(retained.strong_count(), 1);
    assert_eq!(Arc::strong_count(&retained.config), 1);
    assert!(
        tokio::time::timeout(Duration::from_millis(20), peer.listener.accept())
            .await
            .is_err()
    );
    let held = pools.snapshot().unwrap().metadata_bytes;
    assert!(held >= crate::tls::ROOT_ALLOWANCE);
    drop(retained);
    assert_eq!(
        pools.snapshot().unwrap().metadata_bytes,
        held - crate::tls::ROOT_ALLOWANCE
    );
    let final_state = pools
        .shutdown(Instant::now() + Duration::from_secs(2))
        .await
        .unwrap();
    assert!(final_state.is_clean());
    assert_eq!(
        io.snapshot(),
        latent_capabilities::broker::io::IoSnapshot::default()
    );
}
