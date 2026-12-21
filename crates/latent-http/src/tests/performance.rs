//! Fixed local peer with a real provider call, retirement and deterministic response bytes.
use super::*;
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

async fn exercise(tls: bool, fresh: bool, length: usize, count: usize, delay: Duration) -> usize {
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
    for _ in 0..count {
        let (session, _) = f.session(5000);
        let observer = session.observer();
        let mut input = request(port, HttpMethod::Get);
        input.url = format!("{scheme}://localhost:{port}/allowed");
        let start = Instant::now();
        let completion = f.provider.start(&session, input).unwrap().await.unwrap();
        let output = completion.response.as_ref().unwrap();
        assert_eq!(output.status(), 200);
        assert_eq!(output.body(), payload);
        samples.push(start.elapsed().as_nanos());
        retained = retained.max(f.io.snapshot().result_bytes);
        drop(completion);
        drop(session);
        assert!(observer.is_quiescent());
    }
    let service = peer.await.unwrap();
    f.clean().await;
    let first = samples[0];
    samples.sort_unstable();
    println!("outbound scheme={scheme} accepts={accepts} useful={count} payload={length} retained={retained} first_ns={first} median_ns={} p99_ns={} peer_total_ns={service}",samples[count/2],samples[(count*99/100).min(count-1)]);
    retained
}

#[tokio::test]
async fn tiny_known_identity_body_retains_its_bytes_and_bounded_headers() {
    let retained = exercise(false, false, 3, 3, Duration::ZERO).await;
    assert!((3..128).contains(&retained));
}

#[tokio::test]
#[ignore = "local timing control, run release builds on a quiet host"]
async fn outbound_fixed_peer() {
    for tls in [false, true] {
        for fresh in [true, false] {
            for length in [32, 32768] {
                exercise(tls, fresh, length, 96, Duration::ZERO).await;
            }
        }
        exercise(tls, false, 1024, 24, Duration::from_millis(5)).await;
    }
}
