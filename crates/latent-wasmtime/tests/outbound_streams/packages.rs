use super::{component, support as runtime_fixture};
use latent_artifacts::package::{
    artifact_blob_digest, encode_wit_lock, LayerRole, WitLock, WitLockedPackage,
};
use latent_packaging::{PackageBundle, PackageInput};
use serde_json::{json, Value};
#[path = "../../../latent-packaging/tests/fixtures/mod.rs"]
mod fixture;

#[path = "../../../latent-packaging/tests/sbom_association/support.rs"]
#[allow(dead_code)]
mod sbom;

pub fn budget_json() -> Value {
    json!({"cpuFuel":100_000_000,"memoryBytes":4_194_304,"wallTimeLimitMillis":5000,"childCalls":0,
        "outboundRequests":8,"stateReadBytes":0,"stateWriteBytes":0,"blobReadBytes":0,"blobWriteBytes":0,"logBytes":0,"effectCount":0})
}
pub fn capsule(port: u16) -> PackageBundle {
    probe(
        component::bytes(port),
        include_str!("streams-probe.wit"),
        false,
    )
}

pub fn probe(bytes: Vec<u8>, source: &str, nonblocking: bool) -> PackageBundle {
    build(
        "outbound-streams",
        bytes,
        source,
        component::CONTRACT,
        vec![function(
            "run",
            true,
            vec![json!({"name":"which","value_type":"U32","documentation":null})],
            json!("U32"),
        )],
        nonblocking,
    )
}
#[expect(
    clippy::needless_pass_by_value,
    reason = "JSON fixture builder accepts owned nested values"
)]
fn function(name: &str, asynchronous: bool, parameters: Vec<Value>, result: Value) -> Value {
    json!({"id":name,"name":name,"asynchronous":asynchronous,"parameters":parameters,
        "results":[{"name":"result","value_type":result,"documentation":null}],"documentation":null,"attributes":{}})
}
#[expect(
    clippy::too_many_lines,
    clippy::needless_pass_by_value,
    reason = "assemble one checked immutable package with exact metadata and WIT sources"
)]
fn build(
    name: &str,
    bytes: Vec<u8>,
    source: &str,
    contract: &str,
    functions: Vec<Value>,
    nonblocking: bool,
) -> PackageBundle {
    let package = format!("tests:{name}");
    let world = format!("{package}/service@1.0.0");
    let mut interface = json!({"id":contract,"functions":functions,"documentation":null});
    interface["digest"] =
        json!(artifact_blob_digest(&serde_json::to_vec(&interface).unwrap()).as_str());
    let mut descriptor = json!({"id":contract,"package_name":package,"semantic_version":"1.0.0","interfaces":[interface],"dependencies":[]});
    descriptor["digest"] =
        json!(artifact_blob_digest(&serde_json::to_vec(&descriptor).unwrap()).as_str());
    let contracts =
        serde_json::to_vec(&json!({"format_version":1,"contracts":[descriptor]})).unwrap();
    let mut manifest: Value = serde_json::from_slice(&fixture::capsule_manifest(&bytes)).unwrap();
    manifest["metadata"]
        .as_object_mut()
        .unwrap()
        .remove("tenant");
    manifest["metadata"]["name"] = json!("caller");
    manifest["component"]["world"] = json!(world);
    manifest["exports"] = json!([contract]);
    let original = json!({"contract":component::CAP,"optional":false});
    manifest["imports"] = if nonblocking {
        json!([original, {"contract":latent_capabilities::broker::network::nonblocking::INTERFACE,"optional":false}])
    } else {
        json!([original])
    };
    manifest["execution"]["limits"] = budget_json();
    manifest["execution"]["threading"] = json!("single-threaded");
    let mut locked = vec![];
    let mut layers = vec![
        fixture::layer(
            "component.wasm",
            LayerRole::Component,
            "application/wasm",
            bytes,
        ),
        fixture::layer(
            "capsule.json",
            LayerRole::CapsuleManifest,
            "application/vnd.latent.capsule.manifest.v1+json",
            serde_json::to_vec(&manifest).unwrap(),
        ),
        fixture::layer(
            "contracts.json",
            LayerRole::Contracts,
            "application/vnd.latent.contracts.v1+json",
            contracts.clone(),
        ),
    ];
    {
        let wit = latent_core::PHASE3_HOST_ABI_V5
            .interface(component::CAP)
            .unwrap()
            .wit;
        locked.push(WitLockedPackage {
            id: "latent:network@0.1.0".into(),
            source_path: "wit/network.wit".into(),
            digest: artifact_blob_digest(wit.as_bytes()),
            dependencies: vec![],
        });
        layers.push(fixture::layer(
            "wit/network.wit",
            LayerRole::Asset,
            "text/plain",
            wit.as_bytes().to_vec(),
        ));
    }
    let mut dependencies = vec!["latent:network@0.1.0".to_owned()];
    if nonblocking {
        let path = "wit/network-nonblocking.wit";
        let wit = latent_core::PHASE3_HOST_ABI_V8
            .interface(latent_capabilities::broker::network::nonblocking::INTERFACE)
            .unwrap()
            .wit;
        let id = "latent:network-nonblocking@0.2.0".to_owned();
        locked.push(WitLockedPackage {
            id: id.clone(),
            source_path: path.into(),
            digest: artifact_blob_digest(wit.as_bytes()),
            dependencies: dependencies.clone(),
        });
        layers.push(fixture::layer(
            path,
            LayerRole::Asset,
            "text/plain",
            wit.as_bytes().to_vec(),
        ));
        dependencies.push(id);
        dependencies.sort();
    }
    locked.push(WitLockedPackage {
        id: format!("{package}@1.0.0"),
        source_path: "wit/service.wit".into(),
        digest: artifact_blob_digest(source.as_bytes()),
        dependencies,
    });
    layers.push(fixture::layer(
        "wit/service.wit",
        LayerRole::Asset,
        "text/plain",
        source.as_bytes().to_vec(),
    ));
    locked.sort_by(|left, right| left.id.cmp(&right.id));
    let lock = WitLock {
        format_version: 1,
        world,
        contracts_digest: artifact_blob_digest(&contracts),
        packages: locked,
    };
    layers.push(fixture::layer(
        "wit-lock.json",
        LayerRole::WitLock,
        "application/vnd.latent.wit-lock.v1+json",
        encode_wit_lock(&lock, latent_artifacts::package::PackageLimits::default()).unwrap(),
    ));
    let input = PackageInput {
        kind: latent_artifacts::package::PackageKind::Capsule,
        name: name.into(),
        version: "1.0.0".into(),
        entrypoint: "component.wasm".into(),
        annotations: std::collections::BTreeMap::default(),
        layers,
    };
    if nonblocking {
        let inventory = sbom::inventory(&input);
        latent_packaging::build_package_with_sbom(input, inventory, Default::default()).unwrap()
    } else {
        latent_packaging::build_package(input, latent_packaging::PackagingLimits::default())
            .unwrap()
    }
}
pub fn artifact(bundle: &PackageBundle) -> latent_artifacts::CapsuleArtifact {
    use latent_manifest::{JsonManifestCodec, ManifestCodec};
    let mut artifact =
        runtime_fixture::artifact_bytes(bundle.blob("component.wasm").unwrap().to_vec(), &[]);
    artifact.manifest = JsonManifestCodec::default()
        .decode_capsule(bundle.blob("capsule.json").unwrap())
        .unwrap();
    artifact.contracts = latent_artifacts::decode_contract_metadata(
        bundle.blob("contracts.json").unwrap(),
        latent_artifacts::ContractMetadataLimits::default(),
    )
    .unwrap();
    artifact
}
