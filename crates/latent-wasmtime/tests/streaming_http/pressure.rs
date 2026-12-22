//! Fixed competing workload used by both arms of tools.performance.mixed.
use super::*;

async fn peer(listener: TcpListener, count: u32) -> Vec<u128> {
    let mut service = Vec::new();
    for _ in 0..count {
        let (mut stream, _) = listener.accept().await.unwrap();
        request(&mut stream).await;
        let start = Instant::now();
        stream.write_all(b"HTTP/1.1 201 Created\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n4\r\nabcd\r\n").await.unwrap();
        tokio::time::sleep(Duration::from_millis(60)).await;
        stream
            .write_all(b"4\r\nefgh\r\n0\r\nx-trailer: complete\r\n\r\n")
            .await
            .unwrap();
        service.push(start.elapsed().as_micros());
    }
    service
}

async fn drained(f: &Fixture, index: u32) {
    let (request, control) = f.request(&format!("mixed-stream-{index}"), 2);
    let report = tokio::time::timeout(
        Duration::from_secs(5),
        f.backend.invoke_contained(request, &control),
    )
    .await
    .unwrap();
    let GuestOutcome::Returned {
        output,
        consumption,
        ..
    } = report.outcome.unwrap()
    else {
        panic!("incomplete streaming response");
    };
    assert_eq!(
        serde_json::from_slice::<serde_json::Value>(&output).unwrap(),
        serde_json::json!([8201])
    );
    let budget = control
        .budget
        .finalize_at(Some(&consumption), Instant::now());
    assert!(budget.violation().is_none());
    assert_eq!(budget.consumption().outbound_requests, 1);
    assert_eq!(report.cleanup, ExecutionCleanup::Reusable);
    drop(output);
    f.idle();
    assert_eq!(f.io.snapshot(), IoSnapshot::default());
    assert_eq!(control.budget.outstanding_reservations(), 0);
    assert_eq!(control.budget.host_memory_bytes(), 0);
}

#[tokio::test]
async fn delayed_chunk_retires_before_the_next_stream() {
    measure(2).await;
}

#[tokio::test]
#[ignore = "paced Linux pressure companion for the sustained mixed run"]
async fn paced_slow_streams() {
    let count = match std::env::var("LSF_MIXED_STREAMS").unwrap().as_str() {
        "smoke" => 128,
        "full" => 680,
        _ => panic!("choose smoke or full"),
    };
    tokio::time::timeout(Duration::from_secs(105), measure(count))
        .await
        .unwrap();
}

async fn measure(count: u32) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let server = tokio::spawn(peer(listener, count));
    let f = Fixture::new(port, "/allowed").await;
    let mut samples = Vec::new();
    println!("lsf-stream-ready");
    let start = Instant::now();
    for index in 0..count {
        let scheduled = start + Duration::from_millis(100 * u64::from(index));
        tokio::time::sleep_until(scheduled.into()).await;
        let lag = scheduled.elapsed().as_micros();
        drained(&f, index).await;
        samples.push((lag, scheduled.elapsed().as_micros()));
    }
    let service = server.await.unwrap();
    assert_eq!(samples.len(), service.len());
    assert!(f
        .pools
        .shutdown(Instant::now() + Duration::from_secs(2))
        .await
        .unwrap()
        .is_clean());
    for (index, ((lag, elapsed), peer)) in samples.iter().zip(service).enumerate() {
        println!("lsf-stream {index} {lag} {elapsed} {peer}");
    }
}
