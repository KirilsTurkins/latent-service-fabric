//! Local bounded package operations. Registry transfer uses its separate owner.
mod canonical_policy;
mod registry;

use crate::args::{Cli, PackageCommand};
use crate::{error::Failure, input, output::Outcome};
use latent_artifacts::ReleaseEvidenceUpload;
use latent_core::{PackageDigest, PlatformError, TenantId};
use latent_packaging::{PackageBundle, PackagingLimits};
use serde_json::json;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

pub(super) const MAX_EVIDENCE: usize = 16 * 1024 * 1024;

pub fn execute(cli: &Cli, command: &PackageCommand) -> Outcome {
    execute_inner(cli, command).unwrap_or_else(Into::into)
}

fn execute_inner(cli: &Cli, command: &PackageCommand) -> Result<Outcome, Failure> {
    let mut limits = limits();
    limits.manifest_profile = cli.manifest_profile()?;
    match command {
        PackageCommand::CanonicalPolicy(args) => {
            let publisher = input::read(&args.publisher_policy, 65_536, "publisher-policy")?;
            let builder = input::read(&args.builder_policy, 65_536, "builder-policy")?;
            Ok(Outcome::success(canonical_policy::canonicalize(
                &publisher, &builder,
            )?))
        }
        PackageCommand::RendererProfile => Ok(Outcome::success(json!({
            "profile": "angular-ssr-component-v1",
            "profileDigest": latent_artifacts::web::renderer_profile_digest(
                latent_artifacts::web::WebRendererProfile::AngularSsrComponentV1).to_string(),
            "maximumRendererBytes": latent_artifacts::web::MAX_WEB_RENDERER_BYTES.to_string(),
        }))),
        PackageCommand::Build(args) => {
            let source = input::read(&args.source, 256 * 1024, "package-source")?;
            let source =
                latent_packaging::decode_package_source(&source, limits).map_err(failure)?;
            let input = latent_packaging::read_package_input(&args.input_root, &source, limits)
                .map_err(failure)?;
            let package = if let Some(path) = &args.sbom_inputs {
                let bytes = input::read(path, 1024 * 1024, "sbom-inputs")?;
                let inventory = latent_packaging::decode_sbom_inventory(&bytes, limits.sbom)
                    .map_err(failure)?;
                latent_packaging::build_package_with_sbom(input, inventory, limits)
            } else {
                latent_packaging::build_package(input, limits)
            }
            .map_err(failure)?;
            if args.validate_web {
                latent_packaging::inspect_web_bundle(&package, limits.semantics)
                    .map_err(failure)?;
            }
            latent_packaging::write_package_directory(&package, &args.output_dir)
                .map_err(failure)?;
            Ok(Outcome::success(summary(&package)))
        }
        PackageCommand::Inspect(args) => Ok(Outcome::success(summary(&read_with_profile(
            &args.directory,
            limits.manifest_profile,
        )?))),
        PackageCommand::Verify(args) => {
            let package = read_with_profile(&args.directory, limits.manifest_profile)?;
            let evidence = evidence(
                &args.evidence_index,
                &args.evidence_root,
                package.layout().digest(),
            )?;
            let bytes = input::read(&args.policy, 256 * 1024, "verification-policy")?;
            let policy = latent_policy::supply_chain::SupplyChainPolicy::from_json(&bytes)
                .map_err(failure)?;
            let now = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_err(|_| {
                    Failure::local(
                        "clock-unavailable",
                        "The local verification clock is unavailable.",
                    )
                })?
                .as_secs();
            let tenant = TenantId(cli.tenant.clone().ok_or_else(|| {
                Failure::local("tenant-required", "Package verification requires --tenant.")
            })?);
            let request = latent_policy::supply_chain::PackageVerificationRequest {
                tenant: &tenant,
                package: &package,
                evidence: &evidence,
                unix_seconds: now,
            };
            let report = match package.layout().config().kind {
                latent_artifacts::package::PackageKind::BrowserAssets
                | latent_artifacts::package::PackageKind::SsrPackage => serde_json::to_value(
                    latent_policy::supply_chain::verify_web_package_once(&policy, request)
                        .map_err(failure)?,
                ),
                latent_artifacts::package::PackageKind::Capsule => serde_json::to_value(
                    latent_policy::supply_chain::verify_package_once(&policy, request)
                        .map_err(failure)?,
                ),
            };
            let mut document = report.map_err(|_| {
                Failure::local(
                    "report-limit",
                    "Could not encode the bounded verification report.",
                )
            })?;
            decimal_versions(&mut document);
            Ok(Outcome::success(document))
        }
        PackageCommand::Push(_) | PackageCommand::Pull(_) => registry::execute(cli, command),
    }
}

pub(super) fn limits() -> PackagingLimits {
    let mut limits = PackagingLimits::default();
    // The qualified renderer is about 24 MiB. These finite developer-plane
    // package limits remain independent of node admission and execution limits.
    limits.package.max_layer_bytes = 32 * 1024 * 1024;
    limits.package.max_total_layer_bytes = 64 * 1024 * 1024;
    limits
}

pub(crate) fn read(directory: &Path) -> Result<PackageBundle, Failure> {
    read_with_profile(
        directory,
        latent_manifest::ManifestValidationProfile::default(),
    )
}

pub(crate) fn read_with_profile(
    directory: &Path,
    profile: latent_manifest::ManifestValidationProfile,
) -> Result<PackageBundle, Failure> {
    let mut limits = limits();
    limits.manifest_profile = profile;
    latent_packaging::read_package_directory(directory, limits).map_err(failure)
}

pub(crate) fn evidence(
    index: &Path,
    root: &Path,
    package: &PackageDigest,
) -> Result<ReleaseEvidenceUpload, Failure> {
    let bytes = input::read(index, 16 * 1024, "evidence-index")?;
    latent_packaging::read_package_evidence(root, &bytes, package, MAX_EVIDENCE).map_err(failure)
}

pub(super) fn summary(package: &PackageBundle) -> serde_json::Value {
    let web_outputs = latent_artifacts::web::web_build_outputs(package.layout()).ok();
    json!({"packageDigest":package.layout().digest().to_string(),
        "componentDigest":package.layout().config().component_digest.as_ref().map(ToString::to_string),
        "kind":package.layout().config().kind,"name":package.layout().config().name,
        "version":package.layout().config().version,"layers":package.layers().len(),
        "layerBytes":package.layers().iter().map(|blob|blob.bytes().len()).sum::<usize>().to_string(),
        "sbomInventoryDigest":package.sbom().map(|sbom|sbom.inventory_digest().to_string()),
        "webBuildOutputs": web_outputs.map(|outputs| json!({"digest": outputs.digest().to_string(),
            "count": outputs.count(), "bytes": outputs.bytes().to_string()})),
        "trustEvaluated":false,"executionAuthorized":false})
}

#[expect(
    clippy::needless_pass_by_value,
    reason = "Owned Result::map_err callback."
)]
pub(super) fn failure(error: PlatformError) -> Failure {
    use latent_artifacts::web::WEB_RENDERER_PROFILE_DIGEST_MISMATCH;

    let (code, message) = if error.message == WEB_RENDERER_PROFILE_DIGEST_MISMATCH {
        (
            WEB_RENDERER_PROFILE_DIGEST_MISMATCH,
            "The web renderer profile does not match this CLI. Use the CLI for the target runtime when assembling the package, then sign the rebuilt package.",
        )
    } else {
        (
            "package-operation-failed",
            "The package operation failed validation, policy or resource checks.",
        )
    };
    let mut failure = Failure::local(code, message);
    failure.data = json!({"platformError": crate::error::platform_value(&error)});
    failure
}

// CLI u64 values remain lossless for consumers whose JSON number is IEEE-754.
fn decimal_versions(value: &mut serde_json::Value) {
    if let serde_json::Value::Object(fields) = value {
        for (key, value) in fields {
            if matches!(
                key.as_str(),
                "generation"
                    | "validFrom"
                    | "validUntil"
                    | "checkedAtUnixSeconds"
                    | "validUntilUnixSeconds"
            ) {
                if let Some(number) = value.as_u64() {
                    *value = json!(number.to_string());
                }
            } else {
                decimal_versions(value);
            }
        }
    }
}
