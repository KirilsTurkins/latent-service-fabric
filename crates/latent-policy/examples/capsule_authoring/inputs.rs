use std::{collections::BTreeMap, path::Path};

use latent_artifacts::package::{artifact_blob_digest, decode_wit_lock, LayerRole, PackageLimits};
use latent_packaging::{
    build_package_with_sbom, decode_package_source, read_package_file, read_package_input,
    PackageBundle, PackageInput, PackagingLimits, SbomDependencyCompleteness, SbomDigestScope,
    SbomEntryKind, SbomEntryOrigin, SbomInventory, SbomInventoryEntry,
};
use latent_signing::{
    decode_build_observation, BuildObservation, BuildRecipe, ProvenanceLimits, C_GUEST_BUILD_TYPE,
    DOTNET_CAPSULE_BUILD_TYPE, GO_CAPSULE_BUILD_TYPE, JAVA_CAPSULE_BUILD_TYPE,
    RUST_CAPSULE_BUILD_TYPE, RUST_WASI_SOCKET_BUILD_TYPE, RUST_WASI_SOCKET_TIMERS_V3_BUILD_TYPE,
    RUST_WASI_SOCKET_TIMERS_V4_BUILD_TYPE, RUST_WASI_SOCKET_V2_BUILD_TYPE,
    RUST_WASI_SOCKET_V3_BUILD_TYPE, RUST_WASI_SOCKET_V4_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_BUILD_TYPE, RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V3_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V4_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_V2_BUILD_TYPE, RUST_WASI_SOCKET_WALL_ENTROPY_V3_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_V4_BUILD_TYPE, TYPESCRIPT_CAPSULE_BUILD_TYPE,
};
use serde_json::{json, Value};

use super::{Result, TENANT};

pub(super) struct Build {
    pub bundle: PackageBundle,
    pub observation: BuildObservation,
    pub deployment: Vec<u8>,
    pub service: String,
    pub world: String,
}

fn read(root: &Path, name: &str, maximum: u64) -> Result<Vec<u8>> {
    read_package_file(root, name, maximum).map_err(|error| error.message.into())
}

pub(super) fn load(root: &Path) -> Result<Build> {
    load_tenant(root, Some(TENANT))
}

pub(super) fn load_shared_server(root: &Path) -> Result<Build> {
    let build = load_tenant(root, None)?;
    if build.observation.build_type != JAVA_CAPSULE_BUILD_TYPE {
        return Err("shared fixture requires an observed neutral Java server build".into());
    }
    for (path, media) in [
        (
            "server-profile.json",
            "application/vnd.latent.server.source.profile.v1+json",
        ),
        (
            "server-source.json",
            "application/vnd.latent.server.source.v1+json",
        ),
    ] {
        if build
            .bundle
            .layout()
            .config()
            .layers
            .iter()
            .filter(|layer| {
                layer.path == path && layer.role == LayerRole::Asset && layer.media_type == media
            })
            .count()
            != 1
        {
            return Err("shared server metadata must be observed package assets".into());
        }
    }
    shared_server_metadata(
        build
            .bundle
            .blob("server-profile.json")
            .ok_or("missing observed server profile")?,
        build
            .bundle
            .blob("server-source.json")
            .ok_or("missing observed server declaration")?,
        &build.observation.component_digest,
        &build.observation.source.snapshot_digest,
    )?;
    Ok(build)
}

fn shared_server_metadata(
    profile: &[u8],
    declaration: &[u8],
    component: &str,
    source: &str,
) -> Result<()> {
    if profile.len() > 65536 || declaration.len() > 262144 {
        return Err("shared server metadata bound".into());
    }
    let selected: Value = serde_json::from_slice(profile)?;
    let declared: Value = serde_json::from_slice(declaration)?;
    if selected["schemaVersion"] != "lsf.server.source.profile.v1"
        || selected["id"] != "lsf.java.httpserver.buffered.v1"
        || selected["language"] != "java"
        || declared["schemaVersion"] != "lsf.server.source.v1"
        || declared["language"] != "java"
        || declared["authority"] != "none"
        || declared["lifecycle"] != "fresh-activation"
        || declared["export"]["contract"] != "latent:web/application@0.1.0"
        || declared["export"]["function"] != "handle"
        || declared["profileId"] != selected["id"]
        || declared["profileDigest"] != artifact_blob_digest(profile).as_str()
        || declared["componentDigest"] != component
        || declared["sourceDigest"] != source
    {
        return Err("shared server metadata differs from observed build".into());
    }
    Ok(())
}

pub(super) fn load_tenant(root: &Path, tenant: Option<&str>) -> Result<Build> {
    let marker: Value = serde_json::from_slice(&read(root, "BUILD-COMPLETE.json", 65536)?)?;
    let raw = read(root, "build-observation.json", 32768)?;
    let observation = decode_build_observation(&raw, ProvenanceLimits::default())?;
    if !matches!(
        observation.build_type.as_str(),
        RUST_CAPSULE_BUILD_TYPE
            | RUST_WASI_SOCKET_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_BUILD_TYPE
            | RUST_WASI_SOCKET_V2_BUILD_TYPE
            | RUST_WASI_SOCKET_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_TIMERS_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_TIMERS_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V2_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V4_BUILD_TYPE
            | C_GUEST_BUILD_TYPE
            | GO_CAPSULE_BUILD_TYPE
            | TYPESCRIPT_CAPSULE_BUILD_TYPE
            | DOTNET_CAPSULE_BUILD_TYPE
            | JAVA_CAPSULE_BUILD_TYPE
    ) || marker["formatVersion"] != 1
        || marker["observationDigest"] != artifact_blob_digest(&raw).as_str()
    {
        return Err("completed standalone build observation required".into());
    }
    load_observed(
        root,
        observation,
        PackagingLimits::default(),
        Some(&marker["sourceDigest"]),
        tenant,
    )
}

/// Loads only a completed observed Rust capsule under the trusted Phase 4
/// packaging profile. Input metadata never selects or widens that profile.
pub(super) fn load_rust_transaction(root: &Path) -> Result<Build> {
    load_transaction_profile(root, true)
}

/// Select the same host-owned transaction profile for the six maintained
/// standalone build types. The source observation cannot select the profile.
pub(super) fn load_transaction(root: &Path) -> Result<Build> {
    load_transaction_profile(root, false)
}

fn transaction_build_type(build_type: &str, rust_only: bool) -> bool {
    build_type == RUST_CAPSULE_BUILD_TYPE
        || (!rust_only
            && matches!(
                build_type,
                C_GUEST_BUILD_TYPE
                    | GO_CAPSULE_BUILD_TYPE
                    | TYPESCRIPT_CAPSULE_BUILD_TYPE
                    | DOTNET_CAPSULE_BUILD_TYPE
                    | JAVA_CAPSULE_BUILD_TYPE
            ))
}

fn load_transaction_profile(root: &Path, rust_only: bool) -> Result<Build> {
    let marker: Value = serde_json::from_slice(&read(root, "BUILD-COMPLETE.json", 65536)?)?;
    let raw = read(root, "build-observation.json", 32768)?;
    let observation = decode_build_observation(&raw, ProvenanceLimits::default())?;
    if !transaction_build_type(&observation.build_type, rust_only)
        || marker["formatVersion"] != 1
        || marker["observationDigest"] != artifact_blob_digest(&raw).as_str()
    {
        return Err("completed supported transaction build observation required".into());
    }
    let mut limits = PackagingLimits::default();
    limits.manifest_profile = latent_manifest::ManifestValidationProfile::phase4(
        latent_core::BudgetProfile::Phase4,
        latent_core::PHASE4_HOST_ABI_V1,
        &latent_manifest::phase4_host_abi_digest(),
    )
    .map_err(|_| "unsupported transaction packaging profile")?;
    let build = load_observed(
        root,
        observation,
        limits,
        Some(&marker["sourceDigest"]),
        Some(TENANT),
    )?;
    let companion = build
        .bundle
        .blob("transaction-binding.json")
        .ok_or("transaction companion missing")?;
    let deployment: Value = serde_json::from_slice(&build.deployment)?;
    let name = deployment["metadata"]["name"]
        .as_str()
        .ok_or("deployment identity missing")?;
    validate_transaction_binding(companion, &build.service, name)?;
    Ok(build)
}

fn validate_transaction_binding(bytes: &[u8], service: &str, deployment: &str) -> Result<()> {
    let binding = latent_manifest::TransactionBinding::decode(bytes)
        .map_err(|_| "invalid transaction companion")?;
    binding
        .check_links(service, deployment, &binding.binding)
        .map_err(|_| "transaction companion link mismatch")?;
    Ok(())
}

pub(super) fn load_current_java(root: &Path, raw: &[u8]) -> Result<Build> {
    let observation = decode_build_observation(raw, ProvenanceLimits::default())?;
    if observation.build_type != JAVA_CAPSULE_BUILD_TYPE {
        return Err("current Java fixture requires the exact Java build observation".into());
    }
    let mut limits = PackagingLimits::default();
    limits.manifest_profile = latent_manifest::ManifestValidationProfile::phase4(
        latent_core::BudgetProfile::Phase4,
        latent_core::PHASE4_HOST_ABI_V1,
        &latent_manifest::phase4_host_abi_digest(),
    )
    .map_err(|_| "unsupported current Java transaction packaging profile")?;
    load_observed(root, observation, limits, None, Some(TENANT))
}

fn load_observed(
    root: &Path,
    observation: BuildObservation,
    limits: PackagingLimits,
    marker_source: Option<&Value>,
    tenant: Option<&str>,
) -> Result<Build> {
    let snapshot = read(root, "source-inputs.json", 4 * 1024 * 1024)?;
    if observation.source.snapshot_digest != artifact_blob_digest(&snapshot).as_str()
        || marker_source.is_some_and(|source| *source != observation.source.snapshot_digest)
    {
        return Err("build source snapshot association mismatch".into());
    }
    let source_bytes = read(root, "package-source.json", 65536)?;
    let source = decode_package_source(&source_bytes, limits).map_err(|error| error.message)?;
    let input = read_package_input(root, &source, limits).map_err(|error| error.message)?;
    let mut identities =
        BTreeMap::from([("package-source.json".to_owned(), identity(&source_bytes))]);
    for layer in &input.layers {
        identities.insert(layer.path.clone(), identity(&layer.bytes));
    }
    let inventory_bytes = serde_json::to_vec(&identities)?;
    let material = observation
        .materials
        .iter()
        .find(|m| m.name == "package-inputs")
        .ok_or("missing package input observation")?;
    if material.digest != artifact_blob_digest(&inventory_bytes).as_str()
        || material.size != inventory_bytes.len() as u64
    {
        return Err("package inputs changed since the observed build".into());
    }
    let manifest = input
        .layers
        .iter()
        .find(|layer| layer.role == LayerRole::CapsuleManifest)
        .ok_or("capsule manifest missing")?;
    let manifest: Value = serde_json::from_slice(&manifest.bytes)?;
    require_fixture_tenant(&manifest, tenant)?;
    let service = manifest["metadata"]["name"]
        .as_str()
        .ok_or("service identity missing")?
        .to_owned();
    let world = manifest["component"]["world"]
        .as_str()
        .ok_or("world identity missing")?
        .to_owned();
    match &observation.parameters {
        BuildRecipe::RustCapsule(recipe) if input.name == recipe.cargo_package => {}
        BuildRecipe::C(recipe) if recipe.fixture == "application" => {}
        BuildRecipe::GoCapsule(recipe) if input.name == recipe.go_package => {}
        BuildRecipe::TypeScriptCapsule(_) => {}
        BuildRecipe::DotnetCapsule(_) => {}
        BuildRecipe::JavaCapsule(recipe) if recipe.entry_point == "dev.latent.app.Capsule" => {}
        _ => return Err("standalone recipe and matching package identity required".into()),
    }
    let inventory = sbom(&input, &observation.source.snapshot_digest)?;
    let bundle =
        build_package_with_sbom(input, inventory, limits).map_err(|error| error.message)?;
    let deployment = read(root, "deployment.json", 65536)?;
    let deployment_value: Value = serde_json::from_slice(&deployment)?;
    if deployment_value["metadata"]["tenant"] != json!(tenant)
        || deployment_value["spec"]["service"] != service
        || deployment_value["spec"]["release"] != observation.component_digest
        || deployment_value["spec"]["grants"] != json!([])
    {
        return Err("demo deployment must match the package and grant no authority".into());
    }
    Ok(Build {
        bundle,
        observation,
        deployment,
        service,
        world,
    })
}

pub(super) fn require_fixture_tenant(manifest: &Value, tenant: Option<&str>) -> Result<()> {
    if manifest["metadata"]["tenant"] != json!(tenant) {
        return Err("demo signer requires the exact selected tenant".into());
    }
    Ok(())
}

fn identity(bytes: &[u8]) -> Value {
    json!({"digest":artifact_blob_digest(bytes).as_str(),"size":bytes.len()})
}

pub(super) fn sbom(input: &PackageInput, source_snapshot_digest: &str) -> Result<SbomInventory> {
    let layer = input
        .layers
        .iter()
        .find(|layer| layer.role == LayerRole::WitLock)
        .ok_or("WIT lock missing")?;
    let lock =
        decode_wit_lock(&layer.bytes, PackageLimits::default()).map_err(|error| error.message)?;
    let mut entries = Vec::new();
    for layer in &input.layers {
        if !matches!(layer.role, LayerRole::Component | LayerRole::Asset) {
            continue;
        }
        let wit = lock
            .packages
            .iter()
            .find(|package| package.source_path == layer.path);
        let (kind, scope, name, version) = match wit {
            Some(wit) => {
                let (name, version) = wit.id.rsplit_once('@').ok_or("unversioned WIT package")?;
                (
                    SbomEntryKind::WitPackage,
                    SbomDigestScope::WitSource,
                    name.to_owned(),
                    Some(version.to_owned()),
                )
            }
            None => (
                if layer.role == LayerRole::Component {
                    SbomEntryKind::Component
                } else {
                    SbomEntryKind::Asset
                },
                SbomDigestScope::OutputBytes,
                layer.path.clone(),
                None,
            ),
        };
        entries.push(SbomInventoryEntry {
            kind,
            name,
            version,
            source: None,
            license_expression: None,
            digest: Some(artifact_blob_digest(&layer.bytes)),
            digest_scope: Some(scope),
            size: Some(layer.bytes.len() as u64),
            path: Some(layer.path.clone()),
            manifest_digest: None,
            manifest_size: None,
            origin: SbomEntryOrigin::PackageInput,
        });
    }
    Ok(SbomInventory {
        format_version: 1,
        package_kind: input.kind,
        package_name: input.name.clone(),
        package_version: input.version.clone(),
        dependency_completeness: SbomDependencyCompleteness::DeclaredInputsIncomplete,
        source_snapshot_digest: Some(source_snapshot_digest.parse()?),
        entries,
    })
}

#[cfg(test)]
#[path = "../../../latent-packaging/tests/fixtures/mod.rs"]
mod packaging_fixture;

#[cfg(test)]
mod tests {
    use super::*;
    use latent_packaging::LayerInput;

    #[test]
    fn transaction_demo_accepts_only_maintained_build_types_and_keeps_rust_mode_narrow() {
        for build in [
            RUST_CAPSULE_BUILD_TYPE,
            C_GUEST_BUILD_TYPE,
            GO_CAPSULE_BUILD_TYPE,
            TYPESCRIPT_CAPSULE_BUILD_TYPE,
            DOTNET_CAPSULE_BUILD_TYPE,
            JAVA_CAPSULE_BUILD_TYPE,
        ] {
            assert!(transaction_build_type(build, false));
            assert_eq!(
                transaction_build_type(build, true),
                build == RUST_CAPSULE_BUILD_TYPE
            );
        }
        assert!(!transaction_build_type(
            "https://example.invalid/unreviewed-build",
            false
        ));
    }

    #[test]
    fn rust_transaction_companion_requires_supported_profile_and_original_links() {
        let value = json!({
            "apiVersion": "latent.dev/v1", "kind": "TransactionBinding",
            "capsule": "examples/transaction-rust-aggregate", "deployment": "transaction-rust-aggregate",
            "binding": "transaction-rust-aggregate", "profile": "lsf-transaction-v1",
            "hostAbiDigest": latent_manifest::phase4_host_abi_digest(),
            "namespace": "transactional-aggregate", "stateSchema": format!("sha256:{}", "a".repeat(64)),
            "operations": [{"operation": "query", "mode": "fresh-query", "inputFormat": "lsf-wit-values-v1", "resultFormat": "lsf-wit-values-v1"}]
        });
        let encoded = serde_json::to_vec(&value).unwrap();
        assert!(validate_transaction_binding(
            &encoded,
            "examples/transaction-rust-aggregate",
            "transaction-rust-aggregate"
        )
        .is_ok());
        assert!(validate_transaction_binding(
            &encoded,
            "examples/other",
            "transaction-rust-aggregate"
        )
        .is_err());
        assert!(validate_transaction_binding(
            &encoded,
            "examples/transaction-rust-aggregate",
            "other"
        )
        .is_err());
        let mut wrong = value;
        wrong["hostAbiDigest"] = json!(format!("sha256:{}", "0".repeat(64)));
        assert!(validate_transaction_binding(
            &serde_json::to_vec(&wrong).unwrap(),
            "examples/transaction-rust-aggregate",
            "transaction-rust-aggregate"
        )
        .is_err());
        assert!(validate_transaction_binding(
            b"{}",
            "examples/transaction-rust-aggregate",
            "transaction-rust-aggregate"
        )
        .is_err());
    }

    #[test]
    fn shared_server_metadata_requires_observed_profile_component_source_and_web_lifecycle() {
        let profile = br#"{"schemaVersion":"lsf.server.source.profile.v1","id":"lsf.java.httpserver.buffered.v1","language":"java"}"#;
        let declaration = json!({"schemaVersion":"lsf.server.source.v1","language":"java",
            "profileId":"lsf.java.httpserver.buffered.v1","profileDigest":artifact_blob_digest(profile).as_str(),
            "componentDigest":"component-identity","sourceDigest":"source-identity", "authority":"none",
            "lifecycle":"fresh-activation", "export":{"contract":"latent:web/application@0.1.0","function":"handle"}});
        assert!(shared_server_metadata(
            profile,
            &serde_json::to_vec(&declaration).unwrap(),
            "component-identity",
            "source-identity"
        )
        .is_ok());
        for (key, wrong) in [
            ("schemaVersion", "future"),
            ("language", "rust"),
            ("profileId", "other"),
            ("profileDigest", "unobserved"),
            ("componentDigest", "other"),
            ("sourceDigest", "other"),
            ("authority", "grant"),
            ("lifecycle", "resident"),
        ] {
            let mut invalid = declaration.clone();
            invalid[key] = json!(wrong);
            assert!(
                shared_server_metadata(
                    profile,
                    &serde_json::to_vec(&invalid).unwrap(),
                    "component-identity",
                    "source-identity"
                )
                .is_err(),
                "{key}"
            );
        }
        let mut invalid = declaration;
        invalid["export"]["contract"] = json!("not:web/application@0.1.0");
        assert!(shared_server_metadata(
            profile,
            &serde_json::to_vec(&invalid).unwrap(),
            "component-identity",
            "source-identity"
        )
        .is_err());
        assert!(shared_server_metadata(b"{}", b"{}", "component", "source").is_err());
        assert!(shared_server_metadata(&vec![b' '; 65537], b"{}", "component", "source").is_err());
    }

    fn with_diagnostic_asset() -> PackageInput {
        let mut input =
            packaging_fixture::capsule(packaging_fixture::component::Options::default());
        input.layers.push(LayerInput {
            path: "compatibility-report.json".into(),
            role: LayerRole::Asset,
            media_type: "application/vnd.latent.guest.compatibility.v1+json".into(),
            bytes: br#"{"authority":"none","status":"incomplete"}"#.to_vec(),
        });
        input
    }

    #[test]
    fn diagnostic_assets_preserve_checked_component_and_wit_inventory() {
        let input = with_diagnostic_asset();
        let snapshot = artifact_blob_digest(b"captured source");
        let inventory = sbom(&input, snapshot.as_str()).unwrap();
        let bundle = build_package_with_sbom(input, inventory, PackagingLimits::default()).unwrap();
        let checked = bundle.sbom().unwrap();
        assert_eq!(checked.counts(SbomEntryKind::Component).entries(), 1);
        assert_eq!(checked.counts(SbomEntryKind::Asset).entries(), 1);
        assert_eq!(checked.counts(SbomEntryKind::WitPackage).entries(), 2);
    }

    #[test]
    fn diagnostic_asset_inventory_cannot_cover_replaced_bytes() {
        let mut input = with_diagnostic_asset();
        let snapshot = artifact_blob_digest(b"captured source");
        let inventory = sbom(&input, snapshot.as_str()).unwrap();
        input.layers.last_mut().unwrap().bytes.push(b'!');
        assert_eq!(
            build_package_with_sbom(input, inventory, PackagingLimits::default())
                .unwrap_err()
                .message,
            "sbom-output-identity-mismatch"
        );
    }
}
