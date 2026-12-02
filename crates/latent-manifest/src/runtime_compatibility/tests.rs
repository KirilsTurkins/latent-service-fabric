use super::*;
use crate::{JsonManifestCodec, ManifestCodec};

fn capsule() -> CapsuleManifest {
    JsonManifestCodec::default()
        .decode_capsule(include_bytes!(
            "../../../../examples/echo-contract/capsule.json"
        ))
        .unwrap()
}

fn host() -> RuntimeCompatibilityProfile {
    RuntimeCompatibilityProfile::new(
        "wasmtime",
        "47.0.3",
        "x86_64-unknown-linux-gnu",
        &["x86_64.sse2"],
        u64::MAX,
        u64::MAX,
    )
    .unwrap()
}

#[test]
fn cooperative_c_is_a_distinct_trusted_profile_and_default_fingerprint_is_stable() {
    let ordinary = RuntimeCompatibilityProfile::new(
        "wasmtime",
        "48.0.10",
        "x86_64-unknown-linux-gnu",
        &[],
        u64::MAX,
        u64::MAX,
    )
    .unwrap();
    let selected = ordinary.clone().with_c_cooperative_context().unwrap();
    assert_ne!(ordinary.digest(), selected.digest());
    let mut manifest = capsule();
    ordinary.check_capsule(&manifest).unwrap();
    assert!(selected.check_capsule(&manifest).is_err());
    manifest.execution.threading = crate::ThreadingModel::Cooperative;
    assert!(ordinary.check_capsule(&manifest).is_err());
    selected.check_capsule(&manifest).unwrap();
    assert!(host().with_c_cooperative_context().is_err());
    let rust = ordinary.clone().with_rust_cooperative_context().unwrap();
    assert_ne!(rust.digest(), ordinary.digest());
    assert_ne!(rust.digest(), selected.digest());
    rust.check_capsule(&manifest).unwrap();
    assert!(rust.clone().with_c_cooperative_context().is_err());
    assert!(selected.clone().with_rust_cooperative_context().is_err());
    manifest.execution.threading = crate::ThreadingModel::SingleThreaded;
    assert!(rust.check_capsule(&manifest).is_err());
    assert!(host().with_rust_cooperative_context().is_err());
}

#[test]
fn omitted_requirements_preserve_canonical_json_and_empty_arrays_normalize() {
    let codec = JsonManifestCodec::default();
    let original = capsule();
    let encoded = codec.encode_capsule(&original).unwrap();
    let mut json: serde_json::Value = serde_json::from_slice(&encoded).unwrap();
    assert_eq!(json["compatibility"].as_object().unwrap().len(), 1);
    json["compatibility"]["targetTriples"] = serde_json::json!([]);
    json["compatibility"]["cpuFeatures"] = serde_json::json!([]);
    assert_eq!(
        codec
            .encode_capsule(
                &codec
                    .decode_capsule(&serde_json::to_vec(&json).unwrap())
                    .unwrap()
            )
            .unwrap(),
        encoded
    );
}

#[test]
fn explicit_requirements_need_profile_and_check_each_independent_dimension() {
    let mut manifest = capsule();
    manifest.runtime_requirements.runtime = Some(RuntimeRequirement {
        engine: "wasmtime".into(),
        minimum_version: "47.0.3".into(),
    });
    assert!(check_runtime_compatibility(&manifest, None).is_err());
    let profile = host();
    check_runtime_compatibility(&manifest, Some(&profile)).unwrap();
    manifest
        .runtime_requirements
        .runtime
        .as_mut()
        .unwrap()
        .minimum_version = "48.0.7".into();
    assert!(profile.check_capsule(&manifest).is_err());
    manifest
        .runtime_requirements
        .runtime
        .as_mut()
        .unwrap()
        .minimum_version = "47.0.3-rc.1".into();
    manifest.runtime_requirements.target_triples = vec!["aarch64-unknown-linux-gnu".into()];
    assert!(profile.check_capsule(&manifest).is_err());
    manifest.runtime_requirements.target_triples[0] = "x86_64-unknown-linux-gnu".into();
    manifest.runtime_requirements.cpu_features = vec!["x86_64.avx2".into()];
    assert!(profile.check_capsule(&manifest).is_err());
    manifest.runtime_requirements.cpu_features[0] = "x86_64.sse2".into();
    profile.check_capsule(&manifest).unwrap();
    manifest.minimum_fabric_version = "0.2.0".into();
    assert!(profile.check_capsule(&manifest).is_err());
}

#[test]
fn requirement_shapes_and_typed_spare_capacities_fail_closed() {
    let codec = JsonManifestCodec::default();
    let original: serde_json::Value =
        serde_json::from_slice(&codec.encode_capsule(&capsule()).unwrap()).unwrap();
    for field in ["runtime", "renderer", "targetTriples", "cpuFeatures"] {
        let mut value = original.clone();
        value["compatibility"][field] = serde_json::Value::Null;
        assert!(codec
            .decode_capsule(&serde_json::to_vec(&value).unwrap())
            .is_err());
    }
    for runtime in [
        serde_json::json!({"engine":"other","minimumVersion":"47.0.3"}),
        serde_json::json!({"engine":"wasmtime","minimumVersion":"47.0.3","unknown":true}),
        serde_json::json!({"engine":"wasmtime","minimumVersion":"47.00.3"}),
    ] {
        let mut value = original.clone();
        value["compatibility"]["runtime"] = runtime;
        assert!(codec
            .decode_capsule(&serde_json::to_vec(&value).unwrap())
            .is_err());
    }
    let mut manifest = capsule();
    manifest.runtime_requirements.target_triples = Vec::with_capacity(1024);
    assert!(codec.encode_capsule(&manifest).is_err());
    manifest.runtime_requirements.target_triples = vec!["x86_64-unknown-linux-gnu".into(); 2];
    assert!(codec.encode_capsule(&manifest).is_err());
    manifest.runtime_requirements.target_triples.clear();
    manifest.runtime_requirements.cpu_features = vec![String::with_capacity(1024)];
    assert!(codec.encode_capsule(&manifest).is_err());
}

#[test]
fn renderer_requirements_are_explicit_immutable_and_separate_from_host_capacity() {
    use crate::{RendererProfile, RendererRequirement};
    let mut manifest = capsule();
    let required = RendererRequirement::angular();
    manifest.runtime_requirements.renderer = Some(required.clone());
    manifest.execution.threading = crate::ThreadingModel::SingleThreaded;
    manifest.execution.snapshot_eligible = false;
    manifest.execution.fusion_eligible = false;
    manifest
        .execution
        .resource_budget_ceiling
        .wall_time_limit_millis = Some(5000);
    let codec = JsonManifestCodec::default();
    assert_eq!(
        codec
            .decode_capsule(&codec.encode_capsule(&manifest).unwrap())
            .unwrap(),
        manifest
    );
    assert!(host().check_capsule(&manifest).is_err());
    assert!(
        host().with_renderer(required.clone()).is_err(),
        "the renderer pins its engine version"
    );
    let installed = RuntimeCompatibilityProfile::new(
        "wasmtime",
        "48.0.10",
        "x86_64-unknown-linux-gnu",
        &["x86_64.sse2"],
        u64::MAX,
        u64::MAX,
    )
    .unwrap()
    .with_renderer(required)
    .unwrap();
    assert_ne!(installed.digest(), host().digest());
    installed.check_capsule(&manifest).unwrap();
    manifest
        .runtime_requirements
        .renderer
        .as_mut()
        .unwrap()
        .profile_digest = format!("sha256:{}", "0".repeat(64));
    assert!(installed.check_capsule(&manifest).is_err());
    manifest.runtime_requirements.renderer = Some(RendererRequirement::angular());
    manifest
        .runtime_requirements
        .renderer
        .as_mut()
        .unwrap()
        .profile = RendererProfile::WasmWebBufferedV1;
    assert!(installed.check_capsule(&manifest).is_err());
    manifest.runtime_requirements.renderer = Some(RendererRequirement::angular());
    for wall in [None, Some(0), Some(5001)] {
        manifest
            .execution
            .resource_budget_ceiling
            .wall_time_limit_millis = wall;
        assert!(installed.check_capsule(&manifest).is_err());
    }
}

#[test]
fn profile_digest_binds_detected_facts_and_budgets_order_independently() {
    let make = |cpu: &[&str], fuel| {
        RuntimeCompatibilityProfile::new(
            "wasmtime",
            "47.0.3",
            "x86_64-unknown-linux-gnu",
            cpu,
            1024,
            fuel,
        )
        .unwrap()
    };
    let first = make(&["x86_64.sse2", "x86_64.avx2"], 10);
    assert_eq!(
        first.digest(),
        make(&["x86_64.avx2", "x86_64.sse2"], 10).digest()
    );
    assert_ne!(first.digest(), make(&["x86_64.sse2"], 10).digest());
    assert_ne!(
        first.digest(),
        make(&["x86_64.sse2", "x86_64.avx2"], 11).digest()
    );
    assert!(RuntimeCompatibilityProfile::new(
        "wasmtime",
        "47.0.3",
        "aarch64-unknown-linux-gnu",
        &["x86_64.sse2"],
        1024,
        10
    )
    .is_err());
}
