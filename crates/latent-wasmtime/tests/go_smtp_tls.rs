//! Standard SMTP upgrades its compiler-owned TCP Conn with guest crypto/tls.
//! This is not a host-TLS or final-kernel-retirement qualification.
#![cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[path = "local_service/component.rs"]
#[allow(dead_code)]
mod component;
#[path = "local_service/fixture.rs"]
#[allow(dead_code)]
mod fixture;
#[path = "guest_sdk/package.rs"]
mod package;
#[path = "local_service/packages.rs"]
#[allow(dead_code)]
mod packages;
#[path = "../../latent-signing/tests/build_provenance/support.rs"]
#[allow(dead_code)]
mod provenance;
#[path = "go_smtp_tls/setup.rs"]
mod setup;
#[path = "generic_backend/support.rs"]
#[allow(dead_code)]
mod support;

use fixture::Fixture;
use latent_activation::{ActivationOutcome, ActivationRequest};
use latent_artifacts::ArtifactRepository;
use latent_core::{ContractId, TenantId};
use latent_network::AddressPolicy;
use latent_policy::capability::{StreamEndpoint, StreamTransport};
use latent_streams::{StreamDestination, StreamLimits, StreamProviderConfig, StreamResolution};
use serde_json::json;
use std::{sync::Arc, time::Duration};
use tokio::{
    io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt, BufReader},
    net::TcpListener,
};
use tokio_rustls::TlsAcceptor;

const CONTRACT: &str = "examples:go-standard-network/api@1.0.0";
const PROFILE: &str = "go-component-activation-v5";
const V7_PROFILE: &str = "go-component-activation-v7";
const SOURCE: &[u8] = include_bytes!("../../../sdk/go-guest/runtime/smtp-tls-conformance/main.go");
const WORLD: &str = include_str!("../../../sdk/go-guest/runtime/smtp-tls-conformance/world.wit");
const PUBLISHED_SOURCE: &[u8] =
    include_bytes!("../../../sdk/go-guest/runtime/published-smtp-conformance/main.go");
const PUBLISHED_WORLD: &str =
    include_str!("../../../sdk/go-guest/runtime/published-smtp-conformance/world.wit");
const LOST_REPLY_SOURCE: &[u8] =
    include_bytes!("../../../sdk/go-guest/runtime/published-smtp-lost-reply/main.go");

fn identity() -> (TlsAcceptor, String) {
    let ca_key = rcgen::KeyPair::generate().unwrap();
    let mut ca_params = rcgen::CertificateParams::new(vec![]).unwrap();
    ca_params.is_ca = rcgen::IsCa::Ca(rcgen::BasicConstraints::Unconstrained);
    ca_params.key_usages = vec![rcgen::KeyUsagePurpose::KeyCertSign];
    let ca = ca_params.self_signed(&ca_key).unwrap();
    let issuer = rcgen::Issuer::new(ca_params, &ca_key);
    let key = rcgen::KeyPair::generate().unwrap();
    let mut params = rcgen::CertificateParams::new(vec!["mail.stream.test".into()]).unwrap();
    params.extended_key_usages = vec![rcgen::ExtendedKeyUsagePurpose::ServerAuth];
    let cert = params.signed_by(&key, &issuer).unwrap();
    let config =
        rustls::ServerConfig::builder_with_provider(Arc::new(latent_network::ring_tls_provider()))
            .with_safe_default_protocol_versions()
            .unwrap()
            .with_no_client_auth()
            .with_single_cert(
                vec![cert.der().clone()],
                rustls::pki_types::PrivateKeyDer::Pkcs8(key.serialize_der().into()),
            )
            .unwrap();
    let pem = format!(
        "-----BEGIN CERTIFICATE-----\n{}\n-----END CERTIFICATE-----\n",
        base64::Engine::encode(&base64::engine::general_purpose::STANDARD, ca.der())
    );
    (TlsAcceptor::from(Arc::new(config)), pem)
}

async fn command<S: AsyncRead + AsyncWrite + Unpin>(wire: &mut BufReader<S>, expected: &str) {
    // Only fixed fixture commands are accepted; no application payload is logged.
    let mut line = [0; 128];
    for index in 0..line.len() {
        wire.read_exact(&mut line[index..index + 1]).await.unwrap();
        if line[index] == b'\n' {
            assert_eq!(&line[..index + 1], expected.as_bytes());
            return;
        }
    }
    panic!("ordinary SMTP fixture command exceeded its fixed bound");
}

async fn finish<S: AsyncRead + AsyncWrite + Unpin>(wire: &mut BufReader<S>, deliver: bool) -> u32 {
    command(wire, "NOOP\r\n").await;
    wire.get_mut().write_all(b"250 OK\r\n").await.unwrap();
    if deliver {
        receive_message(wire).await;
        wire.get_mut()
            .write_all(b"250 message accepted\r\n")
            .await
            .unwrap();
    }
    command(wire, "QUIT\r\n").await;
    wire.get_mut().write_all(b"221 Bye\r\n").await.unwrap();
    wire.get_mut().shutdown().await.unwrap();
    u32::from(deliver)
}

async fn smtp_plain_greeting(listener: &TcpListener) -> BufReader<tokio::net::TcpStream> {
    let (socket, _) = listener.accept().await.unwrap();
    let mut wire = BufReader::new(socket);
    wire.get_mut()
        .write_all(b"220 mail.stream.test\r\n")
        .await
        .unwrap();
    command(&mut wire, "EHLO localhost\r\n").await;
    wire.get_mut()
        .write_all(b"250 mail.stream.test\r\n")
        .await
        .unwrap();
    wire
}

async fn receive_message<S: AsyncRead + AsyncWrite + Unpin>(wire: &mut BufReader<S>) {
    command(wire, "MAIL FROM:<sender@example.invalid>\r\n").await;
    wire.get_mut()
        .write_all(b"250 sender accepted\r\n")
        .await
        .unwrap();
    command(wire, "RCPT TO:<recipient@example.invalid>\r\n").await;
    wire.get_mut()
        .write_all(b"250 recipient accepted\r\n")
        .await
        .unwrap();
    command(wire, "DATA\r\n").await;
    wire.get_mut()
        .write_all(b"354 send controlled message\r\n")
        .await
        .unwrap();
    command(wire, "Subject: controlled fixture\r\n").await;
    command(wire, "\r\n").await;
    command(wire, "One controlled message.\r\n").await;
    command(wire, ".\r\n").await;
    assert!(wire.buffer().is_empty());
}

async fn exchange(listener: &TcpListener, acceptor: &TlsAcceptor, mode: u32) -> u32 {
    let (socket, _) = listener.accept().await.unwrap();
    let mut wire = BufReader::new(socket);
    wire.get_mut()
        .write_all(b"220 mail.stream.test\r\n")
        .await
        .unwrap();
    command(&mut wire, "EHLO localhost\r\n").await;
    wire.get_mut()
        .write_all(b"250-mail.stream.test\r\n250 STARTTLS\r\n")
        .await
        .unwrap();
    if mode == 0 {
        return finish(&mut wire, false).await;
    }
    command(&mut wire, "STARTTLS\r\n").await;
    wire.get_mut()
        .write_all(b"220 Begin TLS\r\n")
        .await
        .unwrap();
    assert!(wire.buffer().is_empty());
    let secure = acceptor.accept(wire.into_inner()).await;
    if mode == 2 || mode == 3 {
        assert!(
            secure.is_err(),
            "guest verification refusal must abort the TLS upgrade"
        );
        return 0;
    }
    let mut wire = BufReader::new(secure.unwrap());
    command(&mut wire, "EHLO localhost\r\n").await;
    wire.get_mut()
        .write_all(b"250 mail.stream.test\r\n")
        .await
        .unwrap();
    finish(&mut wire, mode == 6).await
}

#[tokio::test]
#[ignore = "requires the freshly compiled ordinary Go SMTP/TLS fixture"]
async fn signed_ordinary_go_smtp_starttls_preserves_trust_hostname_and_fresh_connection() {
    assert_eq!(std::env::var("LSF_GUEST_SDK_LANGUAGE").unwrap(), "go");
    let root = tempfile::tempdir().unwrap();
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (acceptor, root_pem) = identity();
    let mut fixture = setup::configured(root.path(), port).await;
    let peer = tokio::spawn(async move {
        for mode in 0..6 {
            tokio::time::timeout(
                Duration::from_secs(60),
                exchange(&listener, &acceptor, mode),
            )
            .await
            .unwrap();
        }
    });
    for (mode, label, expected) in [
        (0, "ordinary-smtp-plain", "ordinary-smtp-plain"),
        (1, "ordinary-starttls13", "ordinary-smtp-tls13"),
        (2, "hostname-refused", "ordinary-starttls-hostname-refused"),
        (3, "trust-refused", "ordinary-starttls-trust-refused"),
        (4, "ordinary-starttls12", "ordinary-smtp-tls12"),
        (5, "fresh-starttls13", "ordinary-smtp-tls13"),
    ] {
        let receipt = fixture
            .manager
            .start(setup::request(&fixture, label, mode, port, &root_pem))
            .unwrap()
            .await;
        setup::returned(receipt, expected, 1);
        setup::idle(&fixture, label).await;
        setup::observed(label, mode, expected, 1);
    }
    peer.await.unwrap();
    assert_eq!(fixture.backend.resource_snapshot().stores_created, 6);
    fixture.streams.take().unwrap().shutdown().await;
    println!(
        "GO_SMTP_COMPLETE {}",
        json!({"cases":6,"contacts":6,
        "cleanLogicalProviderStop":true,"normalProviderInstalled":false,
        "kernelRetirementQualified":false,"hostTlsQualified":false})
    );
}

#[tokio::test]
#[ignore = "requires the freshly captured published Go SMTP/TLS component"]
async fn signed_published_go_smtp_and_separate_worker_timer_preserve_original_owners() {
    assert_eq!(std::env::var("LSF_GUEST_SDK_LANGUAGE").unwrap(), "go");
    let root = tempfile::tempdir().unwrap();
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (acceptor, root_pem) = identity();
    let mut fixture = setup::configured_published(root.path(), port).await;
    let peer = tokio::spawn(async move {
        let mut acknowledged = 0;
        for mode in 0..7 {
            acknowledged += tokio::time::timeout(
                Duration::from_secs(60),
                exchange(&listener, &acceptor, mode),
            )
            .await
            .unwrap();
        }
        acknowledged
    });
    for (mode, label, expected) in [
        (0, "published-smtp-plain", "published-smtp-plain"),
        (1, "published-starttls13", "published-smtp-tls13"),
        (
            2,
            "published-hostname-refused",
            "published-starttls-hostname-refused",
        ),
        (
            3,
            "published-trust-refused",
            "published-starttls-trust-refused",
        ),
        (4, "published-starttls12", "published-smtp-tls12"),
        (5, "published-fresh-starttls13", "published-smtp-tls13"),
        (
            6,
            "published-starttls-delivery",
            "published-smtp-delivery-acknowledged",
        ),
    ] {
        let receipt = fixture
            .manager
            .start(setup::request(&fixture, label, mode, port, &root_pem))
            .unwrap()
            .await;
        setup::returned(receipt, expected, 1);
        setup::idle(&fixture, label).await;
        setup::observed(label, mode, expected, 1);
    }
    let acknowledged = peer.await.unwrap();
    assert_eq!(acknowledged, 1);
    assert_eq!(fixture.backend.resource_snapshot().stores_created, 7);
    fixture.streams.take().unwrap().shutdown().await;
    println!(
        "GO_SMTP_COMPLETE {}",
        json!({"cases":7,"contacts":7,"peerMutations":acknowledged,
        "cleanLogicalProviderStop":true,"normalProviderInstalled":false,
        "kernelRetirementQualified":false,"hostTlsQualified":false})
    );
}

#[tokio::test]
#[ignore = "requires the separately captured published Go SMTP lost-reply component"]
async fn signed_published_go_smtp_lost_reply_does_not_replay_and_fresh_succeeds() {
    assert_eq!(std::env::var("LSF_GUEST_SDK_LANGUAGE").unwrap(), "go");
    let root = tempfile::tempdir().unwrap();
    let listener = Arc::new(TcpListener::bind("127.0.0.1:0").await.unwrap());
    let port = listener.local_addr().unwrap().port();
    let mut fixture = setup::configured_lost_reply(root.path(), port).await;
    let mut contacts = 0u32;
    let mut mutations = 0u32;
    let mut replies = 0u32;
    // The peer consumes exactly the fixed message before counting a mutation.
    // The two mode-2 calls execute identical application code with different
    // budgets. Only the second has capacity for a separately charged connect.
    for (label, mode, budget, outcome, expected_contacts) in [
        (
            "published-lost-reply",
            0,
            8,
            "published-smtp-delivery-unknown",
            1,
        ),
        (
            "published-fresh-after-lost-reply",
            1,
            8,
            "published-smtp-fresh",
            1,
        ),
        (
            "published-explicit-retry-at-limit",
            2,
            1,
            "explicit-retry-after-unknown:published-smtp-dial-error",
            1,
        ),
        (
            "published-explicit-retry-acknowledged",
            2,
            2,
            "explicit-retry-after-unknown:published-smtp-delivery-acknowledged",
            2,
        ),
    ] {
        let (before_contacts, before_mutations, before_replies) = (contacts, mutations, replies);
        let peers = async {
            for attempt in 0..expected_contacts {
                let mut wire = smtp_plain_greeting(&listener).await;
                contacts += 1;
                if mode == 1 {
                    finish(&mut wire, false).await;
                } else {
                    receive_message(&mut wire).await;
                    mutations += 1;
                    if attempt > 0 {
                        wire.get_mut()
                            .write_all(b"250 message accepted\r\n")
                            .await
                            .unwrap();
                        replies += 1;
                    }
                    // Dropping the first socket after DATA deliberately loses
                    // its reply even though the peer already accepted it.
                }
            }
        };
        let mut request = setup::request(&fixture, label, mode, port, "");
        request.budget.outbound_requests = budget;
        let call = fixture.manager.start(request).unwrap();
        let (receipt, ()) =
            tokio::time::timeout(Duration::from_secs(60), async { tokio::join!(call, peers) })
                .await
                .expect("SMTP invocation and its expected peer attempts must complete");
        let charged = setup::returned(receipt, outcome, expected_contacts);
        setup::idle(&fixture, label).await;
        println!(
            "GO_SMTP_CASE {}",
            json!({"case":label,"mode":mode,"result":outcome,
            "contacts":contacts - before_contacts,"outboundRequestBudget":budget,
            "outboundRequestsCharged":charged,"peerMutations":mutations - before_mutations,
            "sentMutationReplies":replies - before_replies})
        );
        assert!(
            tokio::time::timeout(Duration::from_millis(250), listener.accept())
                .await
                .is_err(),
            "unexpected SMTP connection after {label}"
        );
    }

    let stores = fixture.backend.resource_snapshot().stores_created;
    assert_eq!(stores, 4);
    fixture::streams::replace_tenant_record(
        &fixture.policies,
        "tenant-a",
        latent_policy::capability::RecordKind::Policy,
        fixture::streams::POLICY,
        "revoke-before-explicit-smtp-retry",
        None,
    );
    let label = "published-explicit-retry-revoked";
    let request = setup::request(&fixture, label, 2, port, "");
    let budget = request.budget.outbound_requests;
    let (denied, charged) = match fixture.manager.start(request) {
        Ok(call) => {
            let receipt = tokio::time::timeout(Duration::from_secs(5), call)
                .await
                .unwrap();
            let ActivationOutcome::Failed {
                error, consumption, ..
            } = receipt.outcome
            else {
                panic!("revoked SMTP grant permitted the invocation");
            };
            (error, consumption.outbound_requests)
        }
        Err(error) => (error, 0),
    };
    assert_eq!(
        denied.code,
        latent_core::PlatformErrorCode::PermissionDenied
    );
    assert_eq!(fixture.backend.resource_snapshot().stores_created, stores);
    assert!(
        tokio::time::timeout(Duration::from_millis(250), listener.accept())
            .await
            .is_err()
    );
    setup::idle(&fixture, label).await;
    println!(
        "GO_SMTP_CASE {}",
        json!({"case":label,"mode":2,"result":"permission-denied-before-store",
        "contacts":0,"outboundRequestBudget":budget,"outboundRequestsCharged":charged,
        "peerMutations":0,"sentMutationReplies":0})
    );
    fixture.streams.take().unwrap().shutdown().await;
    println!(
        "GO_SMTP_COMPLETE {}",
        json!({"cases":5,"contacts":contacts,"peerMutations":mutations,"sentMutationReplies":replies,
        "signedGuestInvocations":stores,"postCompletionReplayWindowMillis":250,"cleanLogicalProviderStop":true,
        "normalProviderInstalled":false,"kernelRetirementQualified":false,"hostTlsQualified":false})
    );
}
