//! Opt-in exact-package transfer and raw cache comparison.
use super::{config, credentials, fixtures::Fixture, reference, shutdown};
use latent_artifacts::{
    package::{artifact_blob_digest, decode_manifest, package_digest, PackageLimits},
    RawArtifactCache, RawArtifactCacheLimits,
};
use latent_oci::{HttpOciRegistry, OciReference, OciRegistry};
use latent_packaging::{read_package_directory, PackagingLimits};
use std::time::Instant;

fn packages() -> (Fixture, Fixture) {
    let source = std::env::var_os("LSF_OCI_MEASURE_PACKAGE").unwrap();
    let bundle = read_package_directory(source.as_ref(), PackagingLimits::default()).unwrap();
    assert!(bundle.surface().is_some());
    let descriptors = bundle.layout().manifest().layers.clone();
    let parts = bundle.into_input();
    let first = Fixture {
        kind: "capsule".into(),
        evidence: false,
        manifest: parts.manifest,
        config: parts.configuration,
        layers: descriptors
            .into_iter()
            .zip(parts.layers.into_iter().map(|(_, b)| b))
            .collect(),
    };
    // A distribution revision. Only the config and manifest change. Do not
    // reuse the original revision's publisher or admission decision.
    let mut config: serde_json::Value = serde_json::from_slice(&first.config).unwrap();
    config["version"] = "1.2.3-benchmark.2".into();
    let config = serde_json::to_vec(&config).unwrap();
    assert_ne!(config, first.config);
    let mut manifest = decode_manifest(&first.manifest, PackageLimits::default()).unwrap();
    manifest.config.digest = artifact_blob_digest(&config);
    manifest.config.size = config.len() as u64;
    let second = Fixture {
        kind: "capsule".into(),
        evidence: false,
        manifest: serde_json::to_vec(&manifest).unwrap(),
        config,
        layers: first.layers.clone(),
    };
    (first, second)
}

async fn pull(registry: &HttpOciRegistry, name: &str, target: &OciReference, package: &Fixture) {
    let before = registry.cache_usage().unwrap();
    let started = Instant::now();
    let received = registry.pull_package(target).await.unwrap();
    let elapsed = started.elapsed();
    let usage = registry.usage();
    let after = registry.cache_usage().unwrap();
    package.check(received.request());
    let (hits, misses, disk) = if let (Some(a), Some(b)) = (before, after) {
        (b.hits - a.hits, b.misses - a.misses, b.resident_disk_bytes)
    } else {
        (0, 0, 0)
    };
    println!(
        "registry case={name} ns={} retained={} disk={disk} hits={hits} misses={misses}",
        elapsed.as_nanos(),
        usage.retained_bytes
    );
    drop(received);
    assert_eq!(registry.usage().retained_bytes, 0);
}

#[tokio::test]
#[ignore = "opt-in performance schedule with an owned pinned registry and SDK package"]
async fn benchmark_tls_registry_delivery() {
    let origin = std::env::var("LSF_OCI_TEST_ORIGIN").unwrap();
    let address: std::net::SocketAddr = origin.strip_prefix("https://").unwrap().parse().unwrap();
    assert!(address.ip().is_loopback());
    let start = Instant::now();
    let (first, second) = packages();
    println!(
        "local prepare_pair_ns={} layers={} payload={}",
        start.elapsed().as_nanos(),
        first.layers.len(),
        first.layers.iter().map(|(_, b)| b.len()).sum::<usize>()
    );
    let (packages, _) = super::fixtures::load();
    let tiny = packages.iter().find(|f| f.kind == "capsule").unwrap();
    let settings = || {
        let mut settings = config(&origin, credentials());
        settings.limits.max_retained_bytes = 128 * 1024 * 1024;
        settings
    };
    let raw = HttpOciRegistry::new(settings()).unwrap();
    let tag = reference(&origin, "speed");
    for (name, fixture) in [("small", tiny), ("sdk", &first)] {
        let request = fixture.request(tag.clone());
        let push = Instant::now();
        raw.push(request).await.unwrap();
        println!("registry push={name} ns={}", push.elapsed().as_nanos());
        pull(&raw, name, &tag, fixture).await;
    }
    let root = tempfile::tempdir().unwrap();
    let cache = RawArtifactCache::open(root.path(), RawArtifactCacheLimits::default()).unwrap();
    let client = HttpOciRegistry::new_with_cache(settings(), cache.clone()).unwrap();
    let pinned = reference(&origin, package_digest(&first.manifest).as_str());
    pull(&client, "empty", &pinned, &first).await;
    for _ in 0..5 {
        pull(&client, "warm", &pinned, &first).await;
    }
    // Retain a live name for the original digest. A moved tag alone does
    // not require a registry to keep the now unreferenced manifest.
    raw.push(first.request(reference(&origin, "speed-original")))
        .await
        .unwrap();
    let before = cache.snapshot().unwrap();
    raw.push(second.request(tag.clone())).await.unwrap();
    pull(&client, "moved", &tag, &second).await;
    let moved = cache.snapshot().unwrap();
    assert_eq!(moved.entries, before.entries + 1);
    assert!(moved.hits >= before.hits + first.layers.len() as u64);
    let start = Instant::now();
    let (one, two) = tokio::join!(client.pull_package(&pinned), client.pull_package(&pinned));
    println!("registry concurrent=2 ns={}", start.elapsed().as_nanos());
    first.check(one.unwrap().request());
    first.check(two.unwrap().request());
    let mut bad = settings();
    bad.credentials = latent_oci::RegistryCredentials::Anonymous;
    let denied = HttpOciRegistry::new_with_cache(bad, cache.clone()).unwrap();
    assert!(denied.pull_package(&pinned).await.is_err());
    shutdown(&denied).await;
    shutdown(&client).await;
    shutdown(&raw).await;
    let end = cache.snapshot().unwrap();
    assert_eq!(
        (
            end.pins,
            end.staging_entries,
            end.active_work,
            end.reserved_disk_bytes
        ),
        (0, 0, 0, 0)
    );
}
