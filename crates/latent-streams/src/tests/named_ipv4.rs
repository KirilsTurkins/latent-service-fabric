use super::{config, fixture::Fixture};
use crate::{StreamErrorCode, StreamLifecycle, StreamResolution};
use latent_capabilities::broker::network::OutboundStreamInvoker;
use latent_policy::capability::{MutationRequest, RecordKind};
use std::{
    net::Ipv4Addr,
    time::{Duration, Instant},
};
use tokio::net::{TcpListener, UdpSocket};

async fn dns_answer(server: &UdpSocket, allowed: bool) {
    for qtype in [1u16, 28] {
        let mut packet = [0; 512];
        let (size, peer) = server.recv_from(&mut packet).await.unwrap();
        assert_eq!(&packet[size - 4..size - 2], &qtype.to_be_bytes());
        let mut reply = packet[..size].to_vec();
        reply[2..4].copy_from_slice(&0x8180u16.to_be_bytes());
        if qtype == 1 {
            let answers: &[[u8; 4]] = if allowed {
                &[[127, 0, 0, 1]]
            } else {
                &[[127, 0, 0, 1], [127, 0, 0, 2]]
            };
            reply[6..8].copy_from_slice(&(answers.len() as u16).to_be_bytes());
            for address in answers {
                reply.extend_from_slice(&[0xc0, 0x0c, 0, 1, 0, 1, 0, 0, 0, 1, 0, 4]);
                reply.extend_from_slice(address);
            }
        }
        server.send_to(&reply, peer).await.unwrap();
        if !allowed {
            break;
        }
    }
}

#[tokio::test]
async fn resolved_ip_connects_without_another_resolver_call_and_expires_at_dns_ttl() {
    let dns = UdpSocket::bind("127.0.0.1:0").await.unwrap();
    let tcp = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let mut cfg = config();
    cfg.named_ipv4 = true;
    let endpoint = &mut cfg.destinations[0];
    endpoint.endpoint.host = "named.test".into();
    endpoint.endpoint.port = tcp.local_addr().unwrap().port();
    endpoint.resolution = StreamResolution::Dns {
        server: dns.local_addr().unwrap(),
        maximum_ttl_seconds: 1,
    };
    let endpoint = endpoint.endpoint.clone();
    let fixture = Fixture::new(cfg);
    let (session, control) = fixture.session(5000);
    let baseline = control.budget.host_memory_bytes();
    let lookup = fixture.provider.resolve_ipv4(&session, &endpoint).unwrap();
    let (resolved, ()) = tokio::join!(lookup, dns_answer(&dns, true));
    let record = resolved.unwrap();
    assert_eq!(record.address(), Ipv4Addr::LOCALHOST);
    assert_eq!(fixture.pools.snapshot().unwrap().connections, 0);
    assert_eq!(fixture.pools.snapshot().unwrap().running_requests, 0);
    assert_eq!(
        fixture.provider.inner.resolvers[0]
            .as_ref()
            .unwrap()
            .usage()
            .active,
        0
    );
    assert_eq!(
        control.budget.snapshot_at(Instant::now()).outbound_requests,
        1
    );
    assert!(control.budget.host_memory_bytes() > baseline);
    fixture.provider.inner.resolvers[0]
        .as_ref()
        .unwrap()
        .close()
        .unwrap();
    let (other, _) = fixture.session(5000);
    assert_eq!(
        record
            .connect(&other, record.address(), endpoint.port)
            .err()
            .unwrap()
            .code,
        StreamErrorCode::Revoked
    );
    assert_eq!(
        record
            .connect(&session, Ipv4Addr::new(127, 0, 0, 2), endpoint.port)
            .err()
            .unwrap()
            .code,
        StreamErrorCode::Denied
    );
    let stream = record
        .connect(&session, record.address(), endpoint.port)
        .unwrap()
        .await
        .unwrap();
    let (peer, _) = tcp.accept().await.unwrap();
    drop(peer);
    stream.close().await.unwrap();
    assert_eq!(
        control.budget.snapshot_at(Instant::now()).outbound_requests,
        2
    );
    tokio::time::sleep_until(record.valid_until().into()).await;
    assert_eq!(
        record
            .connect(&session, record.address(), endpoint.port)
            .err()
            .unwrap()
            .code,
        StreamErrorCode::Timeout
    );
    drop(record);
    assert_eq!(control.budget.host_memory_bytes(), baseline);
    drop(other);
    drop(session);
    fixture.clean().await;
}

#[tokio::test]
async fn pending_named_lookup_holds_opening_and_resolver_until_cancellation() {
    let dns = UdpSocket::bind("127.0.0.1:0").await.unwrap();
    let mut cfg = config();
    cfg.named_ipv4 = true;
    cfg.limits.maximum_connections = 1;
    cfg.limits.maximum_connections_per_tenant = 1;
    cfg.limits.maximum_connections_per_activation = 1;
    let dest = &mut cfg.destinations[0];
    dest.endpoint.host = "pending.test".into();
    dest.resolution = StreamResolution::Dns {
        server: dns.local_addr().unwrap(),
        maximum_ttl_seconds: 1,
    };
    let endpoint = dest.endpoint.clone();
    let fixture = Fixture::new(cfg);
    let lifecycle =
        StreamLifecycle::from_installed_for_qualification("streams", fixture.provider.clone())
            .unwrap();
    let (session, control) = fixture.session(5000);
    let baseline = control.budget.host_memory_bytes();
    let mut lookup = fixture.provider.resolve_ipv4(&session, &endpoint).unwrap();
    assert_eq!(lifecycle.status().unwrap().occupied_connection_slots, 1);
    let mut packet = [0; 512];
    tokio::select! {
        result = dns.recv_from(&mut packet) => assert!(result.unwrap().0 > 12),
        _ = &mut lookup => panic!("lookup finished without a reply"),
    }
    let status = lifecycle.status().unwrap();
    assert_eq!(status.usage.owners, 1);
    assert_eq!(status.available_connection_slots, 0);
    assert_eq!(
        fixture.provider.inner.resolvers[0]
            .as_ref()
            .unwrap()
            .usage()
            .active,
        1
    );
    assert!(control.budget.host_memory_bytes() > baseline);
    let denied = fixture.provider.resolve_ipv4(&session, &endpoint);
    assert_eq!(denied.err().unwrap().code, StreamErrorCode::Exhausted);
    assert_eq!(
        control.budget.snapshot_at(Instant::now()).outbound_requests,
        1
    );
    lifecycle.retire();
    assert_eq!(lifecycle.status().unwrap().occupied_connection_slots, 1);
    drop(lookup);
    assert_eq!(
        fixture.provider.inner.resolvers[0]
            .as_ref()
            .unwrap()
            .usage()
            .active,
        0
    );
    assert_eq!(fixture.pools.snapshot().unwrap().connections, 0);
    assert_eq!(lifecycle.status().unwrap().occupied_connection_slots, 0);
    assert_eq!(control.budget.host_memory_bytes(), baseline);
    drop(lifecycle);
    drop(session);
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[tokio::test]
async fn a_denied_dns_answer_refuses_the_whole_set_before_any_tcp_contact() {
    let dns = UdpSocket::bind("127.0.0.1:0").await.unwrap();
    let tcp = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let mut cfg = config();
    cfg.named_ipv4 = true;
    let dest = &mut cfg.destinations[0];
    dest.endpoint.host = "mixed.test".into();
    dest.endpoint.port = tcp.local_addr().unwrap().port();
    dest.resolution = StreamResolution::Dns {
        server: dns.local_addr().unwrap(),
        maximum_ttl_seconds: 1,
    };
    let endpoint = dest.endpoint.clone();
    let fixture = Fixture::new(cfg);
    let (session, control) = fixture.session(2000);
    let lookup = fixture.provider.resolve_ipv4(&session, &endpoint).unwrap();
    let (result, ()) = tokio::join!(lookup, dns_answer(&dns, false));
    assert_eq!(result.err().unwrap().code, StreamErrorCode::Denied);
    assert_eq!(fixture.pools.snapshot().unwrap().connections, 0);
    assert_eq!(
        control.budget.snapshot_at(Instant::now()).outbound_requests,
        1
    );
    assert!(
        tokio::time::timeout(Duration::from_millis(20), tcp.accept())
            .await
            .is_err()
    );
    drop(session);
    fixture.clean().await;
}

#[tokio::test]
async fn retained_addresses_are_fenced_by_revocation_rotation_and_drain() {
    enum Fence {
        Revoke,
        Rotate,
        Drain,
    }
    for fence in [Fence::Revoke, Fence::Rotate, Fence::Drain] {
        let tcp = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let mut cfg = config();
        cfg.named_ipv4 = true;
        cfg.destinations[0].endpoint.host = "origin.test".into();
        cfg.destinations[0].endpoint.port = tcp.local_addr().unwrap().port();
        let endpoint = cfg.destinations[0].endpoint.clone();
        let fixture = Fixture::new(cfg.clone());
        let (session, control) = fixture.session(5000);
        let record = fixture
            .provider
            .resolve_ipv4(&session, &endpoint)
            .unwrap()
            .await
            .unwrap();
        if matches!(fence, Fence::Rotate | Fence::Drain) {
            let lifecycle = StreamLifecycle::from_installed_for_qualification(
                "streams",
                fixture.provider.clone(),
            )
            .unwrap();
            if matches!(fence, Fence::Drain) {
                let status = lifecycle
                    .drain(Instant::now() + Duration::from_secs(2))
                    .await
                    .unwrap();
                assert_eq!(status.usage.owners, 0);
            } else {
                lifecycle.rotate(1, 2, cfg).unwrap();
            }
        } else {
            fixture
                .policies
                .mutate(
                    MutationRequest {
                        tenant: "a",
                        actor: "operator",
                        id: "p",
                        kind: RecordKind::Policy,
                        operation_id: "revoke-named-address",
                        expected_revision: 2,
                        document: None,
                    },
                    Instant::now() + Duration::from_secs(1),
                    |_| Ok(()),
                )
                .unwrap();
        }
        let failure = record
            .begin_connect(&session, record.address(), endpoint.port)
            .err()
            .unwrap();
        assert!(matches!(
            failure.code,
            StreamErrorCode::Denied | StreamErrorCode::Revoked
        ));
        assert_eq!(
            control.budget.snapshot_at(Instant::now()).outbound_requests,
            1
        );
        assert!(
            tokio::time::timeout(Duration::from_millis(20), tcp.accept())
                .await
                .is_err()
        );
        drop(record);
        drop(session);
        fixture.clean().await;
    }
}
