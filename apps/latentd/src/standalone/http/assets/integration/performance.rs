use super::*;

// Exercise the socket, release resolution and read permits in one measurement.
// Each row includes a fresh connection and a complete client-side read.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn versioned_navigation_cost() {
    let h = Harness::new().await;
    let bundle = b"globalThis.value = (globalThis.value | 0) + 1;\n".repeat(8192);
    let sources: [(&str, &str, &[u8]); 4] = [
        ("/index.html", "text/html", b"<link rel='stylesheet' href='site.css'><img src='icon.svg'><script src='app.js'></script>"),
        ("/app.js", "text/javascript", &bundle),
        ("/site.css", "text/css", b"body { background: white }"),
        ("/icon.svg", "image/svg+xml", br#"<svg xmlns="http://www.w3.org/2000/svg"><circle r="8" /></svg>"#),
    ];
    let urls = publish_navigation(&h, &sources);
    let stores = h.node.node.backend.resource_snapshot().stores_created;
    let mut validators = Vec::<String>::new();
    for mode in ["first", "repeat", "conditional", "negotiated", "parallel"] {
        let mut timings = Vec::new();
        let mut wire = 0usize;
        let mut payload = 0usize;
        let read = |index: usize| {
            let url = &urls[index];
            let extra = match mode {
                "conditional" => format!("If-None-Match: {}\r\n", validators[index]),
                "negotiated" => "Accept-Encoding: br, gzip, identity\r\n".to_owned(),
                _ => String::new(),
            };
            let harness = &h;
            async move {
                // EOF can arrive before the previous route/read owner retires.
                // Keep the two concurrent reads within each parallel wave.
                if mode != "parallel" {
                    tokio::time::timeout(
                        Duration::from_secs(8),
                        harness.previous_response_retired(),
                    )
                    .await
                    .unwrap();
                }
                let sent = Instant::now();
                let reply = harness.call("GET", url, &extra, node_fixture::TOKEN).await;
                (sent.elapsed().as_nanos(), reply)
            }
        };
        let started = Instant::now();
        let replies = if mode == "parallel" {
            let (html, script) = tokio::join!(read(0), read(1));
            tokio::time::timeout(Duration::from_secs(8), h.previous_response_retired())
                .await
                .unwrap();
            let (css, icon) = tokio::join!(read(2), read(3));
            [html, script, css, icon]
        } else {
            [read(0).await, read(1).await, read(2).await, read(3).await]
        };
        let ns = started.elapsed().as_nanos();
        for (index, (elapsed, reply)) in replies.into_iter().enumerate() {
            timings.push(elapsed);
            let (status, head, body) = reply;
            wire += head.len() + body.len();
            payload += body.len();
            assert_eq!(
                status,
                if mode == "conditional" { 304 } else { 200 },
                "{mode} asset {index}"
            );
            if mode == "first" {
                validators.push(etag(&head).to_owned());
            }
            assert_eq!(etag(&head), validators[index]);
            if mode == "conditional" {
                assert!(body.is_empty());
            } else {
                assert_eq!(body, sources[index].2);
            }
        }
        tokio::time::timeout(Duration::from_secs(8), h.previous_response_retired())
            .await
            .unwrap();
        assert_eq!(
            h.node.node.backend.resource_snapshot().stores_created,
            stores
        );
        println!(
            "{}",
            serde_json::json!({"static":mode,"durationNs":ns,"requestsNs":timings,
            "wireBytes":wire,"payloadBytes":payload,"assets":h.store().snapshot(),"guestStarts":0})
        );
    }
    h.finish().await;
}

fn publish_navigation(h: &Harness, sources: &[(&str, &str, &[u8]); 4]) -> Vec<String> {
    let mut layers = *sources;
    layers.sort_by_key(|(name, _, _)| *name);
    let publication = h
        .repository
        .publish_web_package(
            fixture::context("navigation", 0),
            fixture::browser_upload(&layers),
            &mut |_| Ok(()),
        )
        .unwrap()
        .receipt
        .publication;
    {
        let version = h.repository.select_web_publication(&publication).unwrap();
        sources
            .iter()
            .map(|(path, _, _)| version.asset_url(path).unwrap())
            .collect()
    }
}
