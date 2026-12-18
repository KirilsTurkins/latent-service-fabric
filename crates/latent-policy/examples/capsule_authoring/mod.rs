mod current_java;
mod early_http;
mod freshness;
mod inputs;
mod policy;
mod reference;
mod resource_neutral;

pub(super) use current_java::sign_captured_event_java;
pub(super) use current_java::sign_current_465_java;
pub(super) use current_java::sign_installed_java;
pub(super) use current_java::sign_live_event_java;
pub(super) use current_java::sign_november_current_java;
pub(super) use current_java::sign_poststage_http_java;
pub(super) use current_java::sign_reconstructed_current_java;
pub(super) use current_java::sign_recovery_event_java;
pub(super) use current_java::sign_refreshed_current_java;
pub(super) use current_java::sign_values_java;
pub(super) use current_java::{
    sign_current_java, sign_current_java_with_negative, sign_fresh_http_current_java,
    sign_native_memory_current_java, sign_rebuilt_current_java,
};
pub(super) use early_http::{
    sign_child, sign_early_http, sign_november_early_http, sign_rebuilt_early_http,
    sign_reconstructed_early_http,
};
pub(super) use freshness::check_stale_proofs;

use std::{
    collections::BTreeSet,
    ffi::OsString,
    fs,
    io::Write,
    path::Path,
    time::{SystemTime, UNIX_EPOCH},
};

use latent_artifacts::package::{artifact_blob_digest, package_digest, PackageLimits};
use latent_artifacts::{AdmissionEvidence, ReleaseEvidenceUpload};
use latent_core::{PublisherId, TenantId};
use latent_packaging::{write_package_directory, write_package_evidence};
use latent_policy::supply_chain::{verify_package_once, PackageVerificationRequest};
use latent_signing::{
    generate_signing_key, LocalBuilderSigner, LocalSigner, PackageSigningSubject, ProvenanceLimits,
    SignatureLimits, SignatureValidity,
};
use serde_json::json;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const PUBLISHER: &str = "local-demo-publisher";
const BUILDER: &str = "local-demo-builder";
const TENANT: &str = "examples";
// Only this explicit isolated-demo signer uses the documented 30-minute window.
// Production proof-age limits, revocation and currentness checks are unchanged.
const DEMO_VALIDITY_SECONDS: u64 = 1800;

pub(super) fn write(path: &Path, bytes: &[u8]) -> Result<()> {
    if bytes.len() > 4 * 1024 * 1024 {
        return Err("demo document byte limit".into());
    }
    let mut options = fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(path)?;
    file.write_all(bytes)?;
    Ok(())
}

pub(super) fn directory(path: &Path) -> Result<()> {
    fs::create_dir(path)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o700))?;
    }
    Ok(())
}

/// Explicit local demo trust for one Rust Phase 4 transaction build.
/// The ordinary demo path retains its existing stateless packaging profile.
pub(super) fn sign_rust_transaction(output: &Path, input: &Path) -> Result<()> {
    if !output.is_absolute() || output.exists() {
        return Err("choose a fresh absolute transaction demo output".into());
    }
    let build = inputs::load_rust_transaction(input)?;
    sign_checked(output, vec![build], false, None)
}

/// One short-lived local trust policy for a set of maintained transaction builds.
pub(super) fn sign_transaction(output: &Path, paths: &[OsString]) -> Result<()> {
    sign(output, paths, false, inputs::load_transaction)
}

pub(super) fn sign_stateful_reference(
    output: &Path,
    angular: &Path,
    paths: &[OsString],
) -> Result<()> {
    if !output.is_absolute() || output.exists() || !(1..=15).contains(&paths.len()) {
        return Err("choose a fresh absolute reference output and one to fifteen backends".into());
    }
    let web = reference::WebBuild::load(angular)?;
    let builds = load_unique(paths, inputs::load_transaction)?;
    if builds
        .iter()
        .any(|build| build.bundle.layout().config().name == web.name())
    {
        return Err("duplicate demo package name".into());
    }
    sign_checked_scoped(
        output,
        builds,
        false,
        None,
        FixtureTenants::Examples,
        Some(web),
    )
}

/// A loopback-only demo may consist entirely of immutable static assets.
pub(super) fn sign_static(output: &Path, web: &Path, api: Option<&Path>) -> Result<()> {
    let web = reference::WebBuild::load_static(web)?;
    let builds = api
        .map(inputs::load)
        .transpose()?
        .into_iter()
        .collect::<Vec<_>>();
    if builds
        .iter()
        .any(|build| build.bundle.layout().config().name == web.name())
    {
        return Err("static site and component must have distinct package names".into());
    }
    sign_checked_scoped(
        output,
        builds,
        false,
        None,
        FixtureTenants::Examples,
        Some(web),
    )
}

pub(super) fn sign_demo(output: &Path, paths: &[OsString]) -> Result<()> {
    sign(output, paths, false, inputs::load)
}

/// A fresh disposable fixture in exactly one application namespace. All
/// builds must already have this scope before generating either signing key.
pub(super) fn sign_application(tenant: &str, output: &Path, paths: &[OsString]) -> Result<()> {
    if tenant.len() > 48
        || !tenant.starts_with(|c: char| c.is_ascii_lowercase())
        || tenant.split('-').any(|part| {
            part.is_empty()
                || !part
                    .bytes()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
        })
        || !(1..=16).contains(&paths.len())
    {
        return Err("expected one application tenant and bounded completed builds".into());
    }
    let builds = load_unique(paths, |path| inputs::load_tenant(path, Some(tenant)))?;
    sign_checked_scoped(
        output,
        builds,
        false,
        None,
        FixtureTenants::Application(tenant),
        None,
    )
}

/// Two immutable builds of one service under a single disposable policy.
/// Keep package identities unchanged and put the second detached proof in its own directory.
pub(super) fn sign_update(output: &Path, before: &Path, after: &Path) -> Result<()> {
    let a = inputs::load(before)?;
    let b = inputs::load(after)?;
    if a.service != b.service
        || a.world != b.world
        || a.bundle.layout().config().name != b.bundle.layout().config().name
        || a.observation.component_digest == b.observation.component_digest
    {
        return Err("expected two distinct builds of the same example service".into());
    }
    sign_checked_scoped(
        output,
        vec![a, b],
        false,
        None,
        FixtureTenants::Update,
        None,
    )
}

pub(super) fn sign_shared_server(output: &Path, input: &Path) -> Result<()> {
    let build = inputs::load_shared_server(input)?;
    sign_checked_scoped(
        output,
        vec![build],
        false,
        None,
        FixtureTenants::SharedServer,
        None,
    )
}

pub(super) fn sign_neutral_resources(output: &Path, input: &Path) -> Result<()> {
    let build = resource_neutral::load(input)?;
    sign_checked_scoped(
        output,
        vec![build],
        false,
        None,
        FixtureTenants::NeutralResources,
        None,
    )
}

/// The first package keeps its original tenant. Only the resource package is
/// packaged for use by a second tenant in this isolated same-node fixture.
pub(super) fn sign_client_and_recovery(
    output: &Path,
    client: &Path,
    resource: &Path,
) -> Result<()> {
    let client = inputs::load(client)?;
    let resource = resource_neutral::load(resource)?;
    if client.observation.component_digest == resource.observation.component_digest {
        return Err("recovery requires two independently built components".into());
    }
    sign_checked_scoped(
        output,
        vec![client, resource],
        false,
        None,
        FixtureTenants::ClientAndRecovery,
        None,
    )
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum FixtureTenants<'a> {
    Examples,
    Update,
    Application(&'a str),
    SharedServer,
    NeutralResources,
    ClientAndRecovery,
}

impl FixtureTenants<'_> {
    fn verifies_foreign(self, ordinal: usize) -> bool {
        match self {
            Self::Examples | Self::Update | Self::Application(_) => false,
            Self::SharedServer | Self::NeutralResources => true,
            Self::ClientAndRecovery => ordinal == 1,
        }
    }
}

pub(super) fn sign_demo_separated(output: &Path, paths: &[OsString]) -> Result<()> {
    sign(output, paths, true, inputs::load)
}

fn sign(
    output: &Path,
    paths: &[OsString],
    separate_builders: bool,
    load: fn(&Path) -> Result<inputs::Build>,
) -> Result<()> {
    if !output.is_absolute() || output.exists() || !(1..=16).contains(&paths.len()) {
        return Err("choose a fresh absolute output and one to sixteen completed builds".into());
    }
    let builds = load_unique(paths, load)?;
    sign_checked(output, builds, separate_builders, None)
}

fn load_unique(
    paths: &[OsString],
    load: impl Fn(&Path) -> Result<inputs::Build>,
) -> Result<Vec<inputs::Build>> {
    let mut builds = Vec::new();
    let mut names = BTreeSet::new();
    for path in paths {
        let build = load(Path::new(path))?;
        if !names.insert(build.bundle.layout().config().name.clone()) {
            return Err("duplicate demo package name".into());
        }
        builds.push(build);
    }
    Ok(builds)
}

fn sign_checked(
    output: &Path,
    builds: Vec<inputs::Build>,
    separate_builders: bool,
    compiler_source: Option<&str>,
) -> Result<()> {
    sign_checked_scoped(
        output,
        builds,
        separate_builders,
        compiler_source,
        FixtureTenants::Examples,
        None,
    )
}

pub(super) fn sign_transaction_revision(generation: u64, output: &Path, path: &Path) -> Result<()> {
    if generation < 2 {
        return Err("select a new transaction fixture generation".into());
    }
    sign_generation(
        output,
        vec![inputs::load_transaction(path)?],
        false,
        None,
        FixtureTenants::Examples,
        None,
        generation,
    )
}

fn sign_checked_scoped(
    output: &Path,
    builds: Vec<inputs::Build>,
    separate_builders: bool,
    compiler_source: Option<&str>,
    tenants: FixtureTenants<'_>,
    web: Option<reference::WebBuild>,
) -> Result<()> {
    sign_generation(
        output,
        builds,
        separate_builders,
        compiler_source,
        tenants,
        web,
        1,
    )
}

fn sign_generation(
    output: &Path,
    builds: Vec<inputs::Build>,
    separate_builders: bool,
    compiler_source: Option<&str>,
    tenants: FixtureTenants<'_>,
    web: Option<reference::WebBuild>,
    generation: u64,
) -> Result<()> {
    if !output.is_absolute()
        || output.exists()
        || (builds.is_empty() && web.is_none())
        || builds.len() > 16
    {
        return Err("choose a fresh absolute fixture output and bounded checked builds".into());
    }
    let now = SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs();
    let validity = SignatureValidity {
        issued_at: now,
        expires_at: now + DEMO_VALIDITY_SECONDS,
    };
    // Keys are generated only AFTER every build input is read and checked. No
    // compiler runs in this process; private keys are never written or printed.
    let publisher_key = generate_signing_key()?;
    let publisher_public = *publisher_key.public_key();
    let publisher = LocalSigner::from_pkcs8(
        publisher_key.into_pkcs8(),
        PublisherId(PUBLISHER.into()),
        publisher_public,
    )?;
    let builders = (0..if separate_builders { builds.len() } else { 1 })
        .map(|ordinal| {
            let id = if separate_builders {
                format!("{BUILDER}-{:02}", ordinal + 1)
            } else {
                BUILDER.to_owned()
            };
            let key = generate_signing_key()?;
            let public = *key.public_key();
            let signer = LocalBuilderSigner::from_pkcs8(key.into_pkcs8(), id.clone(), public)?;
            Ok((id, public, signer))
        })
        .collect::<Result<Vec<_>>>()?;
    let mut assignments = builds
        .iter()
        .enumerate()
        .map(|(ordinal, build)| {
            let builder = &builders[if separate_builders { ordinal } else { 0 }];
            (
                builder.0.as_str(),
                &builder.1,
                build.observation.build_type.as_str(),
                &build.observation.source,
            )
        })
        .collect::<Vec<_>>();
    if let Some(frontend) = &web {
        let builder = &builders[0];
        assignments.push((
            builder.0.as_str(),
            &builder.1,
            frontend.observation.build_type.as_str(),
            &frontend.observation.source,
        ));
    }
    let tenant = match tenants {
        FixtureTenants::Application(name) => name,
        _ => TENANT,
    };
    let (mut policy, mut policy_document) =
        policy::create_for_builders(tenant, now, &publisher_public, &assignments, generation)?;
    if !matches!(
        tenants,
        FixtureTenants::Examples | FixtureTenants::Update | FixtureTenants::Application(_)
    ) {
        let mut value: serde_json::Value = serde_json::from_slice(&policy_document)?;
        value["tenants"]
            .as_array_mut()
            .ok_or("fixture tenant policy")?
            .push(json!({"tenant":"foreign","publishers":[PUBLISHER]}));
        policy_document = serde_json::to_vec(&value)?;
        policy = latent_policy::supply_chain::SupplyChainPolicy::from_json(&policy_document)
            .map_err(|error| error.message)?;
    }
    directory(output)?;
    write(&output.join("policy.json"), &policy_document)?;
    let mut releases = Vec::new();
    for (ordinal, build) in builds.into_iter().enumerate() {
        let (builder_id, _, builder) = &builders[if separate_builders { ordinal } else { 0 }];
        let subject = PackageSigningSubject::from_package(
            build.bundle.manifest_bytes(),
            build.bundle.config_bytes(),
            PackageLimits::default(),
        )?;
        let signature = publisher.sign_package(&subject, validity, SignatureLimits::default())?;
        let provenance = builder.sign_build(
            &subject,
            &build.observation,
            validity,
            ProvenanceLimits::default(),
        )?;
        let evidence = ReleaseEvidenceUpload {
            signatures: vec![AdmissionEvidence {
                manifest: signature.manifest_bytes().to_vec(),
                configuration: b"{}".to_vec(),
                payload: signature.payload_bytes().to_vec(),
            }],
            provenance: vec![AdmissionEvidence {
                manifest: provenance.manifest_bytes().to_vec(),
                configuration: b"{}".to_vec(),
                payload: provenance.payload_bytes().to_vec(),
            }],
            sboms: vec![],
        };
        // The same enforced-policy verifier is used again by the actual node.
        verify_package_once(
            &policy,
            PackageVerificationRequest {
                tenant: &TenantId(tenant.into()),
                package: &build.bundle,
                evidence: &evidence,
                unix_seconds: now,
            },
        )
        .map_err(|error| error.message)?;
        if tenants.verifies_foreign(ordinal) {
            verify_package_once(
                &policy,
                PackageVerificationRequest {
                    tenant: &TenantId("foreign".into()),
                    package: &build.bundle,
                    evidence: &evidence,
                    unix_seconds: now,
                },
            )
            .map_err(|error| error.message)?;
        }
        let name = &build.bundle.layout().config().name;
        let destination = if matches!(
            tenants,
            FixtureTenants::ClientAndRecovery | FixtureTenants::Update
        ) && ordinal == 1
        {
            let directory_path = output.join(if tenants == FixtureTenants::Update {
                "update"
            } else {
                "foreign"
            });
            directory(&directory_path)?;
            directory_path.join(name)
        } else {
            output.join(name)
        };
        directory(&destination)?;
        write_package_directory(&build.bundle, &destination.join("package"))
            .map_err(|error| error.message)?;
        let digest = package_digest(build.bundle.manifest_bytes());
        write_package_evidence(
            &digest,
            &evidence,
            &destination.join("evidence"),
            1024 * 1024,
        )
        .map_err(|error| error.message)?;
        write(&destination.join("deployment.json"), &build.deployment)?;
        write(
            &destination.join("build-observation.json"),
            &serde_json::to_vec(&build.observation)?,
        )?;
        let mut release = json!({"name": name, "world": build.world, "service": build.service,
            "buildType": build.observation.build_type,
            "packageDigest": digest.to_string(), "componentDigest": build.observation.component_digest,
            "sourceSnapshotDigest": build.observation.source.snapshot_digest,
            "observationDigest": artifact_blob_digest(&serde_json::to_vec(&build.observation)?).to_string()});
        if tenants == FixtureTenants::Update && ordinal == 1 {
            release["directory"] = json!(format!("update/{name}"));
        }
        if separate_builders {
            release["builderId"] = json!(builder_id);
            release["builderKeyFingerprint"] = json!(builder.key_fingerprint().as_str());
        }
        releases.push(release);
    }
    let frontend = web
        .map(|build| build.sign(output, &publisher, &builders[0].2, &policy, validity))
        .transpose()?;
    // Written last; failed/partial signing attempts have no success marker.
    let mut record = json!({"schemaVersion":"latent.capsule.demo.v1", "tenant":tenant,
        "trust":"isolated-short-lived-demo-only", "expiresAtUnixSeconds": validity.expires_at,
        "policyDigest": artifact_blob_digest(&policy_document).to_string(), "releases": releases});
    if let Some(frontend) = frontend {
        record["frontend"] = frontend;
    }
    if tenants == FixtureTenants::SharedServer {
        record["tenant"] = serde_json::Value::Null;
        record["tenants"] = json!([TENANT, "foreign"]);
        record["trust"] = json!("isolated-neutral-server-two-tenant-test-only");
    }
    if tenants == FixtureTenants::NeutralResources {
        record["tenant"] = serde_json::Value::Null;
        record["tenants"] = json!([TENANT, "foreign"]);
        record["trust"] = json!("isolated-neutral-resource-two-tenant-test-only");
        record["packagingOnly"] = json!(true);
        record["componentCompilationPerformed"] = json!(false);
        record["inheritedCompilerObservationAsset"] =
            json!("resource-original-build-observation.json");
    }
    if tenants == FixtureTenants::ClientAndRecovery {
        record["tenant"] = serde_json::Value::Null;
        record["tenants"] = json!([TENANT, "foreign"]);
        record["trust"] = json!("isolated-client-and-foreign-recovery-test-only");
        record["releases"][0]["verifiedTenants"] = json!([TENANT]);
        record["releases"][1]["verifiedTenants"] = json!([TENANT, "foreign"]);
    }
    if let Some(source) = compiler_source {
        record["schemaVersion"] = json!("latent.component.signing-fixture.v1");
        record["trust"] = json!("ephemeral-native-package-test-only");
        record["evidenceKind"] = json!("synthetic-native-package-trust");
        record["compilerSource"] = json!(source);
        record["compilerExecutedBySigner"] = json!(false);
        record["signedNodeExecutionQualified"] = json!(false);
        record["packagedDistributionQualified"] = json!(false);
    }
    write(
        &output.join("release-set.json"),
        &serde_json::to_vec_pretty(&record)?,
    )?;
    println!("{}", serde_json::to_string(&record)?);
    Ok(())
}
