use super::*;

#[tokio::test]
#[ignore = "requires LSF_WEB_COMPONENT from the web contract build"]
async fn public_response_cost() {
    let fixture = Box::pin(approved(1)).await;
    for (mode, fields, reply, starts) in [
        ("cold", "", "public", 1),
        ("hit", "", "public", 0),
        ("private", "Cookie: session=alice\r\n", "alice", 1),
        ("expired", "", "public", 1),
        ("renewed", "", "public", 0),
    ] {
        if mode == "expired" {
            tokio::time::sleep(std::time::Duration::from_millis(1100)).await;
        }
        let count = fixture.node.backend.resource_snapshot().stores_created;
        let sent = std::time::Instant::now();
        let (status, head, body) = public_call(&fixture, "/cache", fields).await;
        let ns = sent.elapsed().as_nanos();
        assert_eq!(status, 200);
        assert_eq!(body, reply.as_bytes());
        assert_eq!(head.contains("\r\nage: "), starts == 0);
        fixture.idle().await;
        let delta = fixture.node.backend.resource_snapshot().stores_created - count;
        assert_eq!(delta, starts);
        let snapshot = fixture.node.http_snapshot().unwrap();
        assert_eq!(snapshot.response_cache_entries, 1);
        println!(
            "{}",
            json!({"cache":mode,"durationNs":ns,"guestStarts":delta,
            "payloadBytes":body.len(),"wireBytes":head.len()+body.len(),
            "reservedBytes":snapshot.response_cache_reserved_bytes,
            "entries":snapshot.response_cache_entries,"owners":snapshot.response_cache_owners})
        );
    }
    fixture.shutdown().await;
}
