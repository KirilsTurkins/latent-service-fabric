//! Exercise the public offline grammar and the same profile the CLI selects.
use std::fs;
use std::path::Path;

use clap::Parser;
use latent_artifacts::{content_digest, package::artifact_blob_digest};
use latent_manifest::{phase4_host_abi_digest, ManifestValidationProfile, TransactionBinding};
use serde_json::{json, Value};
use tempfile::tempdir;

use crate::args::{Cli, Command, ValidateCommand, ValidateDeploymentArgs};
use crate::error::Failure;
use crate::output::Outcome;

use super::prepare;

const CAPSULE: &[u8] = include_bytes!("../../../../../examples/echo-contract/capsule.json");
const DEPLOYMENT: &[u8] = include_bytes!("../../../../../examples/echo-contract/deployment.json");
const COMPONENT: &[u8] = b"component bytes for digest comparison";
const SCHEMA: &[u8] = br#"{"version":1}"#;

fn write(path: &Path, value: &Value) {
    fs::write(path, serde_json::to_vec(value).unwrap()).unwrap();
}

fn proposed(root: &Path) -> ValidateDeploymentArgs {
    let mut capsule: Value = serde_json::from_slice(CAPSULE).unwrap();
    let mut deployment: Value = serde_json::from_slice(DEPLOYMENT).unwrap();
    let digest = content_digest(COMPONENT);
    capsule["component"]["digest"] = json!(digest.0);
    capsule["imports"] = json!([{"contract":"latent:state/key-value@0.2.0","optional":false}]);
    let execution = &mut capsule["execution"];
    execution["threading"] = json!("single-threaded");
    execution["snapshotEligible"] = json!(false);
    execution["fusionEligible"] = json!(false);
    execution["limits"]["stateReadBytes"] = json!(4096);
    execution["limits"]["stateWriteBytes"] = json!(1024);
    execution["limits"]["wallTimeLimitMillis"] = json!(500);
    deployment["spec"]["release"] = json!(digest.0);
    deployment["spec"]["grants"] = json!([]);
    deployment["spec"]["resources"] = execution["limits"].clone();
    let binding = json!({
        "apiVersion":"latent.dev/v1","kind":"TransactionBinding","profile":"lsf-transaction-v1",
        "capsule":capsule["metadata"]["name"],"deployment":deployment["metadata"]["name"],
        "binding":"orders","namespace":"drafts","hostAbiDigest":phase4_host_abi_digest(),
        "stateSchema":artifact_blob_digest(SCHEMA).as_str(),
        "operations":[{"operation":"save","mode":"strict-command",
            "inputFormat":"lsf-wit-values-v1","resultFormat":"lsf-wit-values-v1"}]
    });
    write(&root.join("capsule.json"), &capsule);
    write(&root.join("deployment.json"), &deployment);
    write(&root.join("binding.json"), &binding);
    fs::write(root.join("schema.json"), SCHEMA).unwrap();
    fs::write(root.join("component.wasm"), COMPONENT).unwrap();
    ValidateDeploymentArgs {
        file: root.join("deployment.json"),
        capsule: Some(root.join("capsule.json")),
        component: Some(root.join("component.wasm")),
        transaction_binding: Some(root.join("binding.json")),
        binding: Some("orders".into()),
        namespace: Some("drafts".into()),
        state_schema: Some(root.join("schema.json")),
    }
}

fn check(args: ValidateDeploymentArgs) -> Result<Outcome, Failure> {
    let profile = latent_packaging::PackagingLimits::phase4()
        .unwrap()
        .manifest_profile;
    prepare::validate(&ValidateCommand::Deployment(args), profile)
}

fn rejects(args: ValidateDeploymentArgs, code: &str) {
    let failure = check(args).unwrap_err();
    assert_eq!(failure.error["code"], code);
    assert!(!failure.request_dispatched);
}

#[test]
fn command_checks_the_selected_inputs_without_credentials_or_a_node() {
    let directory = tempdir().unwrap();
    let root = directory.path();
    let args = proposed(root);
    let command = ValidateCommand::Deployment(args);
    let failure = prepare::validate(&command, ManifestValidationProfile::default()).unwrap_err();
    assert_eq!(failure.error["code"], "transaction-profile-required");
    let cli = Cli::try_parse_from([
        "latent",
        "--phase4",
        "validate",
        "deployment",
        root.join("deployment.json").to_str().unwrap(),
        "--capsule",
        root.join("capsule.json").to_str().unwrap(),
        "--component",
        root.join("component.wasm").to_str().unwrap(),
        "--transaction-binding",
        root.join("binding.json").to_str().unwrap(),
        "--binding",
        "orders",
        "--namespace",
        "drafts",
        "--state-schema",
        root.join("schema.json").to_str().unwrap(),
    ])
    .unwrap();
    cli.validate().unwrap();
    let Command::Validate(command) = &cli.command else {
        panic!("unexpected command")
    };
    let result = prepare::validate(command, cli.manifest_profile().unwrap()).unwrap();
    let binding = fs::read(root.join("binding.json")).unwrap();
    assert_eq!(
        result.data,
        json!({
            "kind":"Deployment","valid":true,"capsuleChecked":true,"componentDigest":content_digest(COMPONENT).0,
            "transactionBinding":{"operations":1,"stateSchema":artifact_blob_digest(SCHEMA).as_str(),
                "companionDigest":artifact_blob_digest(&binding).as_str()}
        })
    );
    assert!(!result.request_dispatched);
}

#[test]
fn mismatched_inputs_do_not_become_a_successful_standalone_check() {
    let directory = tempdir().unwrap();
    let root = directory.path();
    let mut args = proposed(root);
    args.namespace = Some("unrelated".into());
    rejects(args, "transaction-binding-mismatch");
    let mut args = proposed(root);
    args.binding = Some("other-binding".into());
    rejects(args, "transaction-binding-mismatch");
    let args = proposed(root);
    let mut deployment: Value = serde_json::from_slice(&fs::read(&args.file).unwrap()).unwrap();
    deployment["spec"]["resources"]["stateWriteBytes"] = json!(1025);
    write(&args.file, &deployment);
    rejects(args, "deployment-capsule-mismatch");
    let args = proposed(root);
    fs::write(root.join("component.wasm"), b"changed").unwrap();
    rejects(args, "component-digest-mismatch");
    let args = proposed(root);
    fs::write(root.join("schema.json"), [SCHEMA, b"\n"].concat()).unwrap();
    rejects(args, "state-schema-mismatch");
    let args = proposed(root);
    fs::write(
        root.join("binding.json"),
        vec![b' '; TransactionBinding::MAXIMUM_BYTES + 1],
    )
    .unwrap();
    rejects(args, "input-too-large");
}

#[test]
fn stateless_pairs_are_checked_and_never_gain_transaction_imports_from_a_binding() {
    let directory = tempdir().unwrap();
    let root = directory.path();
    let mut args = proposed(root);
    fs::write(&args.file, DEPLOYMENT).unwrap();
    fs::write(root.join("capsule.json"), CAPSULE).unwrap();
    args.component = None;
    let pair = ValidateDeploymentArgs {
        file: args.file.clone(),
        capsule: args.capsule.clone(),
        ..Default::default()
    };
    let result = prepare::validate(
        &ValidateCommand::Deployment(pair),
        ManifestValidationProfile::default(),
    )
    .unwrap();
    assert_eq!(
        result.data,
        json!({"kind":"Deployment","valid":true,"capsuleChecked":true})
    );
    rejects(args, "transaction-binding-mismatch");
}

#[test]
fn dependencies_and_single_stdin_are_enforced_before_opening_files() {
    for orphan in [
        "--state-schema",
        "--namespace",
        "--binding",
        "--transaction-binding",
        "--component",
    ] {
        assert!(Cli::try_parse_from([
            "latent",
            "validate",
            "deployment",
            "absent",
            orphan,
            "value"
        ])
        .is_err());
    }
    let args = ValidateDeploymentArgs {
        file: "absent".into(),
        capsule: Some("-".into()),
        component: Some("-".into()),
        ..Default::default()
    };
    rejects(args, "multiple-stdin-inputs");
}
