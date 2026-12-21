use super::*;
use sha2::{Digest, Sha256};
use std::time::Instant;

const WINDOW: usize = 4096;
const MAXIMUM: usize = 131_072;

async fn transfer(length: usize, slow: bool) -> usize {
    let source: Vec<u8> = (0..length).map(|i| (i % 251) as u8).collect();
    let expected = Sha256::digest(&source);
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let server = tokio::spawn(async move {
        let (mut stream, _) = listener.accept().await.unwrap();
        read_request(&mut stream).await;
        let start = Instant::now();
        let head =
            format!("HTTP/1.1 200 OK\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n");
        stream.write_all(head.as_bytes()).await.unwrap();
        for part in source.chunks(WINDOW) {
            stream.write_all(part).await.unwrap();
        }
        start.elapsed()
    });
    let mut settings = config(port);
    settings.destinations[0].redirect_destinations.clear();
    let f = Fixture::streaming(
        settings,
        HttpStreamLimits {
            maximum_input_bytes: WINDOW as u64,
            maximum_output_bytes: MAXIMUM as u64,
            maximum_chunk_bytes: WINDOW,
            maximum_outstanding_chunks: 1,
        },
    );
    let (session, _) = f.session(5000);
    let observer = session.observer();
    let started = Instant::now();
    let upload = f
        .streaming
        .as_ref()
        .unwrap()
        .start(&session, input(port, Some(0)))
        .unwrap()
        .await
        .unwrap();
    let mut body = upload.finish().await.unwrap();
    let mut hash = Sha256::new();
    let mut chunks = 0;
    let mut moved = 0;
    let mut total = 0;
    let mut capacity = 0;
    let mut first = None;
    let mut waits = Duration::ZERO;
    let mut lowering = Duration::ZERO;
    let mut held = Duration::ZERO;
    loop {
        let wait = Instant::now();
        let next = body.read(WINDOW).await.unwrap();
        waits += wait.elapsed();
        let Some(mut piece) = next else { break };
        let address = piece.bytes().as_ptr() as usize;
        assert!((1..=WINDOW).contains(&piece.bytes().len()));
        let snapshot = f.io.snapshot();
        capacity = capacity.max(snapshot.staged_bytes + snapshot.result_bytes);
        let convert = Instant::now();
        let output = piece.take_for_lowering().unwrap();
        lowering += convert.elapsed();
        drop(piece);
        first.get_or_insert_with(|| started.elapsed());
        total += output.len();
        if address == output.as_ptr() as usize {
            moved += output.len();
        }
        hash.update(output.as_ref());
        chunks += 1;
        if slow {
            let since = Instant::now();
            tokio::time::sleep(Duration::from_millis(2)).await;
            held += since.elapsed();
        }
        drop(output);
    }
    let elapsed = started.elapsed();
    let producer = server.await.unwrap();
    assert_eq!(total, length);
    assert_eq!(hash.finalize(), expected);
    drop((body, session));
    assert!(observer.is_quiescent());
    f.clean().await;
    println!("stream bytes={total} moved={moved} copied={} chunks={chunks} peak_reserved={capacity} first_ns={} total_ns={} producer_ns={} read_ns={} lowering_ns={} held_ns={}",
             total - moved, first.unwrap().as_nanos(), elapsed.as_nanos(), producer.as_nanos(), waits.as_nanos(), lowering.as_nanos(), held.as_nanos());
    moved
}

#[tokio::test]
async fn coalesced_body_stays_within_charged_frame_limit() {
    assert_eq!(transfer(MAXIMUM, false).await, MAXIMUM);
}

#[tokio::test]
#[ignore = "opt-in fixed-content streaming transfer benchmark"]
async fn streaming_transfer_sizes() {
    for length in [1, WINDOW - 1, WINDOW, WINDOW + 1, 4 * WINDOW, MAXIMUM] {
        transfer(length, false).await;
    }
    transfer(4 * WINDOW, true).await;
}
