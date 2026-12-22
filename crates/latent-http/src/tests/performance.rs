//! Fixed local peer with a real provider call, retirement and deterministic response bytes.
use super::*;
use latent_core::measurement::Sample;
use std::time::Instant;
use tokio::io::{AsyncRead, AsyncWrite};

async fn serve(
    mut stream: impl AsyncRead + AsyncWrite + Unpin,
    wire: &[u8],
    turns: usize,
    delay: Duration,
) -> u128 {
    let mut service = 0;
    for _ in 0..turns {
        let mut bytes = [0; 1024];
        let mut used = 0;
        while !bytes[..used].ends_with(b"\r\n\r\n") {
            let read = stream.read(&mut bytes[used..]).await.unwrap();
            assert!(read > 0);
            used += read;
        }
        assert!(bytes[..used].starts_with(b"GET /allowed HTTP/1.1\r\n"));
        let start = Instant::now();
        if !delay.is_zero() {
            tokio::time::sleep(delay).await;
        }
        stream.write_all(wire).await.unwrap();
        stream.flush().await.unwrap();
        service += start.elapsed().as_nanos();
    }
    service
}

async fn exercise(
    batch: usize,
    tls: bool,
    fresh: bool,
    length: usize,
    count: usize,
    delay: Duration,
) -> usize {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (root, acceptor) = super::tls::certificate();
    let mut cfg = config(port);
    if tls {
        cfg.destinations[0].origin.scheme = "https".into();
        cfg.extra_roots.push(root);
    }
    let scheme = cfg.destinations[0].origin.scheme.clone();
    let payload: Vec<u8> = (0..length)
        .map(|i| u8::try_from(i % 251).unwrap())
        .collect();
    let connection = if fresh { "close" } else { "keep-alive" };
    let mut wire =
        format!("HTTP/1.1 200 OK\r\nContent-Length: {length}\r\nConnection: {connection}\r\n\r\n")
            .into_bytes();
    wire.extend_from_slice(&payload);
    let accepts = if fresh { count } else { 1 };
    let peer = tokio::spawn(async move {
        let mut work = 0;
        for _ in 0..accepts {
            let (stream, _) = listener.accept().await.unwrap();
            stream.set_nodelay(true).unwrap();
            let turns = count / accepts;
            work += if tls {
                serve(acceptor.accept(stream).await.unwrap(), &wire, turns, delay).await
            } else {
                serve(stream, &wire, turns, delay).await
            };
        }
        work
    });
    let f = Fixture::new(cfg);
    let mut samples = Vec::with_capacity(count);
    let mut retained = 0;
    let total = Instant::now();
    for index in 0..count {
        let (session, _) = f.session(5000);
        let sample = Sample::for_activation(&format!("w{batch:06}-measured-{index}"));
        let observer = session.observer();
        let mut input = request(port, HttpMethod::Get);
        input.url = format!("{scheme}://localhost:{port}/allowed");
        let start = Instant::now();
        let completion = sample
            .instrument(async { f.provider.start(&session, input).unwrap().await.unwrap() })
            .await;
        let output = completion.response.as_ref().unwrap();
        assert_eq!(output.status(), 200);
        assert_eq!(output.body(), payload);
        samples.push(start.elapsed().as_nanos());
        retained = retained.max(f.io.snapshot().result_bytes);
        drop(completion);
        drop(session);
        assert!(observer.is_quiescent());
    }
    let total_ns = total.elapsed().as_nanos();
    let service = peer.await.unwrap();
    f.clean().await;
    let first = samples[0];
    samples.sort_unstable();
    println!("outbound batch={batch} total_ns={total_ns} scheme={scheme} accepts={accepts} useful={count} payload={length} retained={retained} first_ns={first} median_ns={} p99_ns={} peer_total_ns={service}",samples[count/2],samples[(count*99/100).min(count-1)]);
    retained
}

#[tokio::test]
async fn tiny_known_identity_body_retains_its_bytes_and_bounded_headers() {
    let retained = exercise(1, false, false, 3, 3, Duration::ZERO).await;
    assert!((3..128).contains(&retained));
}

#[tokio::test]
#[ignore = "local timing control, run release builds on a quiet host"]
async fn outbound_fixed_peer() {
    #[cfg(feature = "measurement-stages")]
    assert!(latent_core::measurement::begin(1, 32768));
    let mut batch = 1;
    for tls in [false, true] {
        for fresh in [true, false] {
            for length in [32, 32768] {
                exercise(batch, tls, fresh, length, 96, Duration::ZERO).await;
                batch += 1;
            }
        }
        exercise(batch, tls, false, 1024, 24, Duration::from_millis(5)).await;
        batch += 1;
    }
    audited_peer().await;
    #[cfg(feature = "measurement-stages")]
    stages();
}

/// Two independent caller identities, a DNS answer which expires immediately,
/// a live cached answer, one reused TLS socket and a required audit journal.
/// Run with a separate activation id for each request so the diagnostic
/// stream cannot join two sessions under the same id.
async fn audited_peer() {
    let dns = tokio::net::UdpSocket::bind("127.0.0.1:0").await.unwrap();
    let resolver_address = dns.local_addr().unwrap();
    let resolver = tokio::spawn(async move {
        let mut packet = [0; 512];
        for ttl in [0, 0, 30, 30] {
            let (len, peer) = dns.recv_from(&mut packet).await.unwrap();
            let reply = super::dns::answer(&packet[..len], "127.0.0.1", ttl);
            dns.send_to(&reply, peer).await.unwrap();
        }
    });
    let requests = 8;
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (root, acceptor) = super::tls::certificate();
    let mut cfg = config(port);
    cfg.destinations[0].origin.scheme = "https".into();
    cfg.destinations[0].resolution = HttpResolution::Dns {
        server: resolver_address,
        maximum_ttl_seconds: 60,
    };
    cfg.extra_roots.push(root);
    let peer = tokio::spawn(async move {
        let (socket, _) = listener.accept().await.unwrap();
        socket.set_nodelay(true).unwrap();
        let tls = acceptor.accept(socket).await.unwrap();
        serve(
            tls,
            b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nok",
            requests,
            Duration::ZERO,
        )
        .await
    });
    let journal = super::audit::Journal::new(32);
    let f = Fixture::paired(cfg, journal.handle.clone());
    let mut waits = Vec::new();
    let started = Instant::now();
    for index in 0..requests {
        let id = format!("w000011-measured-{index}");
        let (mut caller, control) = f.request(&id, 5000);
        if index % 2 == 1 {
            caller.activation.principal.subject = "bob".into();
        }
        let session = f
            .broker
            .open_session(f.plan.clone(), &caller, &control, &f.publication)
            .unwrap();
        let observer = session.observer();
        let mut input = request(port, HttpMethod::Get);
        input.url = format!("https://localhost:{port}/allowed");
        let before = Instant::now();
        let completion = Sample::for_activation(&id)
            .instrument(async { f.provider.start(&session, input).unwrap().await.unwrap() })
            .await;
        assert_eq!(completion.response.as_ref().unwrap().body(), b"ok");
        waits.push(before.elapsed().as_nanos());
        drop(completion);
        drop(session);
        assert!(observer.is_quiescent());
    }
    let elapsed = started.elapsed().as_nanos();
    let peer_ns = peer.await.unwrap();
    resolver.await.unwrap();
    journal.drained().await;
    verify_audit(&journal, requests).await;
    f.clean().await;
    println!("outbound-audited callers=2 useful={requests} peer_total_ns={peer_ns} total_ns={elapsed} first_ns={} expired_ns={} cached_ns={:?}",waits[0],waits[1], &waits[2..]);
}

async fn verify_audit(journal: &super::audit::Journal, requests: usize) {
    use latent_audit::{AuditProviderOutcome, AuditRecordData};
    let mut cursor = None;
    let (mut previous, mut total, mut terminal) = (0, 0, 0);
    loop {
        let page = journal.page("a", cursor).await;
        assert!(!page.records().is_empty());
        for record in page.records() {
            assert!(record.sequence > previous);
            previous = record.sequence;
            total += 1;
            assert!(total <= requests * 2);
            if let AuditRecordData::Outcome { conclusion, .. } = &record.data {
                assert_eq!(
                    conclusion
                        .identities
                        .capability
                        .as_ref()
                        .unwrap()
                        .provider_outcome,
                    Some(AuditProviderOutcome::HttpResponseReceived)
                );
                terminal += 1;
            }
        }
        cursor = page.next_cursor().cloned();
        if cursor.is_none() {
            break;
        }
    }
    assert_eq!((total, terminal), (requests * 2, requests));
}

#[cfg(feature = "measurement-stages")]
fn stages() {
    use std::collections::BTreeMap;
    let mut bytes = Vec::new();
    latent_core::measurement::write(&mut bytes).unwrap();
    let records = String::from_utf8(bytes).unwrap();
    let mut lines = records.lines();
    assert_eq!(lines.next(), Some("lsf.stages.v1\t1\t0\t0\t0"));
    let mut phases: BTreeMap<(&str, &str), Vec<u64>> = BTreeMap::new();
    for line in lines {
        let fields: Vec<_> = line.split('\t').collect();
        if fields[3].starts_with("Http") {
            phases
                .entry((fields[1], fields[3]))
                .or_default()
                .push(fields[5].parse().unwrap());
        }
    }
    assert_eq!(phases[&("11", "HttpDnsHit")].len(), 6);
    assert_eq!(phases[&("11", "HttpReuse")].len(), 7);
    assert_eq!(phases[&("11", "HttpTls")].len(), 1);
    assert_eq!(phases[&("11", "HttpAudit")].len(), 8);
    for ((batch, stage), mut ns) in phases {
        ns.sort_unstable();
        let n = ns.len();
        if matches!(stage, "HttpReuse" | "HttpDnsHit") {
            println!("outbound-count batch={batch} stage={stage} count={n}");
        } else {
            println!(
                "outbound-time batch={batch} stage={stage} n={n} p50_ns={} p95_ns={} p99_ns={}",
                ns[(n - 1) / 2],
                ns[(n * 95).div_ceil(100) - 1],
                ns[(n * 99).div_ceil(100) - 1]
            );
        }
    }
}
