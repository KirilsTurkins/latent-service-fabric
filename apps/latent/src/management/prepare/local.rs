//! Offline checks use the same decoder and selected profile as package preparation.
//! No operation here reads credentials or resolves a live publication.
use std::path::Path;

use latent_artifacts::{content_digest, package::artifact_blob_digest};
use latent_manifest::{
    CapsuleManifest, ManifestCodec, ManifestValidationProfile, ManifestValidator,
    TransactionBinding,
};
use serde_json::{json, Value};

use super::{codec, invalid_manifest};
use crate::args::{ValidateCommand, ValidateDeploymentArgs};
use crate::config::InputLimits;
use crate::error::Failure;
use crate::input::{self, MAXIMUM_MANIFEST_BYTES};
use crate::output::Outcome;

pub fn validate(
    command: &ValidateCommand,
    profile: ManifestValidationProfile,
) -> Result<Outcome, Failure> {
    match command {
        ValidateCommand::Capsule(args) => {
            capsule(&args.file, profile)?;
            Ok(Outcome::success(json!({"kind":"Capsule","valid":true})))
        }
        ValidateCommand::Deployment(args) => deployment(args, profile),
    }
}

fn capsule(path: &Path, profile: ManifestValidationProfile) -> Result<CapsuleManifest, Failure> {
    let bytes = input::read(path, MAXIMUM_MANIFEST_BYTES, "manifest")?;
    let manifest = codec()
        .decode_capsule(&bytes)
        .map_err(|_| invalid_manifest())?;
    profile
        .validate_capsule(&manifest)
        .map_err(|_| invalid_manifest())?;
    Ok(manifest)
}

fn deployment(
    args: &ValidateDeploymentArgs,
    profile: ManifestValidationProfile,
) -> Result<Outcome, Failure> {
    if args.transaction_binding.is_some() && !profile.transactional() {
        return Err(Failure::local(
            "transaction-profile-required",
            "Use --phase4 to check a transaction binding.",
        ));
    }
    if args.capsule.is_none() && (args.component.is_some() || args.transaction_binding.is_some()) {
        return Err(invalid_manifest());
    }
    input::single_stdin(&args.inputs().collect::<Vec<_>>())?;
    let bytes = input::read(&args.file, MAXIMUM_MANIFEST_BYTES, "manifest")?;
    let deployment = codec()
        .decode_deployment(&bytes)
        .map_err(|_| invalid_manifest())?;
    profile
        .validate_deployment(&deployment)
        .map_err(|_| invalid_manifest())?;
    let mut result = json!({"kind":"Deployment","valid":true});
    if let Some(path) = &args.capsule {
        let manifest = capsule(path, profile)?;
        profile
            .validate_deployment_against_capsule(&deployment, &manifest)
            .map_err(|_| {
                Failure::local(
                    "deployment-capsule-mismatch",
                    "The deployment is incompatible with the capsule.",
                )
            })?;
        result["capsuleChecked"] = json!(true);
        if let Some(component) = &args.component {
            let raw = input::read(
                component,
                InputLimits::default().maximum_component_bytes,
                "component",
            )?;
            if raw.is_empty() || content_digest(&raw) != manifest.component_digest {
                return Err(Failure::local(
                    "component-digest-mismatch",
                    "Component bytes do not match the capsule digest.",
                ));
            }
            result["componentDigest"] = json!(manifest.component_digest.0);
        }
        if let Some(binding) = &args.transaction_binding {
            result["transactionBinding"] = companion(args, binding, &manifest, &deployment.id.0)?;
        }
    }
    Ok(Outcome::success(result))
}

fn companion(
    args: &ValidateDeploymentArgs,
    path: &Path,
    manifest: &CapsuleManifest,
    deployment: &str,
) -> Result<Value, Failure> {
    let (Some(expected), Some(namespace), Some(schema)) =
        (&args.binding, &args.namespace, &args.state_schema)
    else {
        return Err(invalid_manifest());
    };
    let bytes = input::read(
        path,
        TransactionBinding::MAXIMUM_BYTES,
        "transaction binding",
    )?;
    let declaration = TransactionBinding::decode(&bytes).map_err(|_| {
        Failure::local(
            "invalid-transaction-binding",
            "The transaction binding or its host ABI is invalid.",
        )
    })?;
    if !manifest.requires_transaction_state()
        || declaration.namespace != *namespace
        || declaration
            .check_links(&manifest.metadata.name, deployment, expected)
            .is_err()
    {
        return Err(Failure::local(
            "transaction-binding-mismatch",
            "Check the state import, capsule, deployment, binding and namespace.",
        ));
    }
    let raw = input::read(schema, MAXIMUM_MANIFEST_BYTES, "state schema")?;
    if raw.is_empty() || artifact_blob_digest(&raw).as_str() != declaration.state_schema {
        return Err(Failure::local(
            "state-schema-mismatch",
            "The state schema bytes do not match the transaction binding.",
        ));
    }
    Ok(json!({
        "companionDigest": artifact_blob_digest(&bytes).as_str(),
        "stateSchema": declaration.state_schema,
        "operations": declaration.operations.len(),
    }))
}
