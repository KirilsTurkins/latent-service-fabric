mod admission;
pub(super) mod execution;
mod fingerprint;
mod index;
mod inspection;
#[cfg(target_pointer_width = "64")]
mod lookup;
#[cfg(test)]
pub(in crate::deployments) mod ownership;
mod packing;
mod records;
mod reuse;
mod search;
#[cfg(test)]
mod tests;

use std::borrow::Cow;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use latent_artifacts::{ArtifactRepository, ReleaseUseEligibility, VerifiedArtifactMetadata};
use latent_core::{Metadata, PlatformError, PlatformErrorCode, ReleaseDigest, RouteGeneration};
use latent_manifest::{__serde_json as json, JsonManifestCodec, ManifestCodec, ManifestValidator};

use super::observation::{count, Work};
use super::pagination::DeploymentIndex;
use super::{
    deployment_revision_id_observed, error, manifest_error, DirectoryDeploymentRepositoryConfig,
};
use fingerprint::contract_fingerprint;
pub(super) use index::RouteView;
use index::{EndpointRow, RouteRow, WeightedCandidate};
pub(super) use records::{DesiredDeployments, ObjectVersions, RecordIndex, RevisionRecord};

#[cfg(not(test))]
type CompilationMetadata = VerifiedArtifactMetadata;
#[cfg(test)]
type CompilationMetadata = ownership::Owned<VerifiedArtifactMetadata>;

pub(super) type PublicationPins = BTreeMap<latent_core::DeploymentId, latent_core::PublicationId>;

pub(super) struct CompiledCatalog {
    pub bindings: super::bindings::BindingCatalog,
    pub deployments: DesiredDeployments,
    pub versions: ObjectVersions,
    pub generation: RouteGeneration,
    pub generated_at_unix_millis: u64,
    pub records: Box<[Arc<RevisionRecord>]>,
    pub publication_references: Box<[RecordIndex]>,
    pub paging_index: DeploymentIndex,
    pub eligibility: Box<[ReleaseUseEligibility]>,
    pub local_releases: usize,
    pub inactive: Box<[execution::InactiveRelease]>,
    routes: Box<[RouteRow]>,
    route_revisions: Box<[RecordIndex]>,
    endpoints: Box<[EndpointRow]>,
    candidates: Box<[WeightedCandidate]>,
    reuse: Option<Box<reuse::ReuseState>>,
}

#[cfg(test)]
pub(super) async fn compile(
    deployments: BTreeMap<latent_core::DeploymentId, latent_manifest::DeploymentManifest>,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
) -> Result<CompiledCatalog, PlatformError> {
    let versions = deployments
        .keys()
        .map(|id| (id.clone(), generation.0))
        .collect();
    compile_versioned(
        deployments
            .into_iter()
            .map(|(id, manifest)| (id, Arc::new(manifest)))
            .collect(),
        versions,
        generation,
        generated_at_unix_millis,
        artifacts,
        config,
        None,
        &mut Work::default(),
    )
    .await
    .map(super::persistence::EncodedCatalog::into_catalog)
}

#[cfg(test)]
#[expect(
    clippy::too_many_arguments,
    reason = "the local observer adds no policy or compilation input"
)]
pub(super) async fn compile_versioned(
    deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: Option<&CompiledCatalog>,
    work: &mut Work,
) -> Result<super::persistence::EncodedCatalog, PlatformError> {
    compile_versioned_inner(
        deployments,
        versions,
        generation,
        generated_at_unix_millis,
        artifacts,
        config,
        previous,
        work,
        false,
        None,
        None,
        None,
    )
    .await
}

#[expect(
    clippy::too_many_arguments,
    reason = "the local observer adds no policy or compilation input"
)]
pub(super) async fn compile_versioned_with_runtime(
    deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: Option<&CompiledCatalog>,
    work: &mut Work,
    runtime_profile: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    lifecycle: Option<&latent_artifacts::LifecycleAuthorityHandle>,
) -> Result<super::persistence::EncodedCatalog, PlatformError> {
    compile_versioned_inner(
        deployments,
        versions,
        generation,
        generated_at_unix_millis,
        artifacts,
        config,
        previous,
        work,
        false,
        runtime_profile,
        lifecycle,
        None,
    )
    .await
}

#[expect(
    clippy::too_many_arguments,
    reason = "startup adds bounded per-read retries without restarting compilation"
)]
pub(super) async fn compile_versioned_inner(
    deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: Option<&CompiledCatalog>,
    work: &mut Work,
    recovery: bool,
    runtime_profile: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    lifecycle: Option<&latent_artifacts::LifecycleAuthorityHandle>,
    pins: Option<&PublicationPins>,
) -> Result<super::persistence::EncodedCatalog, PlatformError> {
    let result = compile_catalog_inner(
        deployments,
        versions,
        generation,
        generated_at_unix_millis,
        artifacts,
        config,
        previous,
        work,
        recovery,
        runtime_profile,
        lifecycle,
        pins,
        true,
        None,
    )
    .await
    .and_then(|catalog| super::persistence::encode(catalog, config, work));
    finish_compilation(&result, work);
    result
}

/// Rollout control metadata is known only after compilation. Return the private
/// compiled owner so its final v3 envelope is encoded once after that metadata exists.
#[expect(
    clippy::too_many_arguments,
    reason = "same closed compiler inputs as ordinary encoding"
)]
pub(super) async fn compile_catalog_with_runtime(
    deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: Option<&CompiledCatalog>,
    work: &mut Work,
    runtime_profile: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    lifecycle: Option<&latent_artifacts::LifecycleAuthorityHandle>,
    control_authority: Option<&dyn latent_artifacts::AdmissionAuthority>,
) -> Result<CompiledCatalog, PlatformError> {
    compile_catalog_with_pins(
        deployments,
        versions,
        generation,
        generated_at_unix_millis,
        artifacts,
        config,
        previous,
        work,
        runtime_profile,
        lifecycle,
        None,
        control_authority,
    )
    .await
}

#[expect(
    clippy::too_many_arguments,
    reason = "exact captured publications accompany the existing bounded compiler inputs"
)]
pub(super) async fn compile_catalog_with_pins(
    deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: Option<&CompiledCatalog>,
    work: &mut Work,
    runtime_profile: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    lifecycle: Option<&latent_artifacts::LifecycleAuthorityHandle>,
    pins: Option<&PublicationPins>,
    control_authority: Option<&dyn latent_artifacts::AdmissionAuthority>,
) -> Result<CompiledCatalog, PlatformError> {
    let result = compile_catalog_inner(
        deployments,
        versions,
        generation,
        generated_at_unix_millis,
        artifacts,
        config,
        previous,
        work,
        false,
        runtime_profile,
        lifecycle,
        pins,
        true,
        control_authority,
    )
    .await;
    finish_compilation(&result, work);
    result
}

/// Compile routes for an explicit binding replacement without reserving a
/// second, immediately discarded set of inherited binding plans.
#[expect(
    clippy::too_many_arguments,
    reason = "same bounded compiler inputs as route updates"
)]
pub(super) async fn compile_catalog_for_bindings(
    deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: &CompiledCatalog,
    work: &mut Work,
    runtime_profile: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    lifecycle: Option<&latent_artifacts::LifecycleAuthorityHandle>,
    control_authority: Option<&dyn latent_artifacts::AdmissionAuthority>,
) -> Result<CompiledCatalog, PlatformError> {
    let result = compile_catalog_inner(
        deployments,
        versions,
        generation,
        generated_at_unix_millis,
        artifacts,
        config,
        Some(previous),
        work,
        false,
        runtime_profile,
        lifecycle,
        None,
        false,
        control_authority,
    )
    .await;
    finish_compilation(&result, work);
    result
}

fn finish_compilation<T>(result: &Result<T, PlatformError>, work: &mut Work) {
    if result.is_ok() {
        count!(work, compiler_completed, 1);
    } else {
        count!(work, compiler_failed, 1);
    }
}

#[expect(
    clippy::too_many_arguments,
    reason = "same bounded compiler inputs plus selected durable format"
)]
pub(super) async fn compile_for_publication(
    deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: Option<&CompiledCatalog>,
    work: &mut Work,
    runtime_profile: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    lifecycle: Option<&latent_artifacts::LifecycleAuthorityHandle>,
    combined: bool,
) -> Result<super::persistence::PublicationCandidate, PlatformError> {
    if combined {
        compile_catalog_with_runtime(
            deployments,
            versions,
            generation,
            generated_at_unix_millis,
            artifacts,
            config,
            previous,
            work,
            runtime_profile,
            lifecycle,
            None,
        )
        .await
        .map(super::persistence::PublicationCandidate::Combined)
    } else {
        compile_versioned_with_runtime(
            deployments,
            versions,
            generation,
            generated_at_unix_millis,
            artifacts,
            config,
            previous,
            work,
            runtime_profile,
            lifecycle,
        )
        .await
        .map(super::persistence::PublicationCandidate::Encoded)
    }
}

#[expect(
    clippy::too_many_arguments,
    reason = "the single compiler carries recovery and configured owner checks"
)]
async fn compile_catalog_inner(
    mut deployments: DesiredDeployments,
    versions: ObjectVersions,
    generation: RouteGeneration,
    generated_at_unix_millis: u64,
    artifacts: &dyn ArtifactRepository,
    config: DirectoryDeploymentRepositoryConfig,
    previous: Option<&CompiledCatalog>,
    work: &mut Work,
    recovery: bool,
    runtime_profile: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    lifecycle: Option<&latent_artifacts::LifecycleAuthorityHandle>,
    pins: Option<&PublicationPins>,
    inherit_bindings: bool,
    control_authority: Option<&dyn latent_artifacts::AdmissionAuthority>,
) -> Result<CompiledCatalog, PlatformError> {
    count!(work, compiler_calls, 1);
    work.generation(generation.0);
    let result = async {
        if deployments.len() > config.max_deployments {
            return Err(error(
                PlatformErrorCode::ResourceExhausted,
                "deployment-count-limit",
            ));
        }
        if versions.len() != deployments.len()
            || versions
                .iter()
                .zip(deployments.keys())
                .any(|((id, stamp), expected)| {
                    *stamp == 0 || *stamp > generation.0 || id != expected
                })
        {
            return Err(error(
                PlatformErrorCode::CorruptArtifact,
                "invalid-persisted-catalog",
            ));
        }
        let codec = JsonManifestCodec::default();
        let mut metadata_budget = config.max_state_bytes;
        for id in versions.keys() {
            charge(&mut metadata_budget, 128)?;
            charge(&mut metadata_budget, id.0.len())?;
        }
        // Group references, not cloned artifacts. At most one release's verified
        // metadata is alive; repository verification owns any component bytes.
        let mut ordered = Vec::with_capacity(deployments.len());
        for (index, manifest) in deployments.values().enumerate() {
            let tenant = manifest
                .metadata
                .tenant
                .as_ref()
                .ok_or_else(|| error(PlatformErrorCode::InvalidArgument, "missing-tenant"))?;
            let captured = pins.and_then(|pins| pins.get(&manifest.id)).or_else(|| {
                previous
                    .and_then(|catalog| catalog.record_by_id(&manifest.id))
                    .filter(|record| {
                        record.deployment.release == manifest.release
                            && record.deployment.metadata.tenant == manifest.metadata.tenant
                            && record.deployment.publication == manifest.publication
                    })
                    .and_then(|record| record.publication.as_ref())
            });
            if captured
                .zip(manifest.publication.as_ref())
                .is_some_and(|(a, b)| a != b)
            {
                return Err(error(
                    PlatformErrorCode::CorruptArtifact,
                    "deployment-publication-mismatch",
                ));
            }
            let selected = artifacts
                .select_execution_publication(
                    tenant,
                    &manifest.release,
                    manifest.publication.as_ref().or(captured),
                )?
                .map(|value| value.id);
            if let Some(publication) = &selected {
                // Charge the temporary ordering owner and retained record before
                // accumulating another selected publication.
                charge(&mut metadata_budget, 2 * publication.as_str().len())?;
            }
            ordered.push((RecordIndex(index), manifest, selected));
        }
        ordered.sort_unstable_by(|(_, left, lp), (_, right, rp)| {
            (&left.release, lp, &left.id).cmp(&(&right.release, rp, &right.id))
        });
        let mut release: Option<(
            ReleaseDigest,
            Option<latent_core::PublicationId>,
            CompilationMetadata,
        )> = None;
        let compatible = reuse::compatible(previous, config);
        let mut memo = reuse::MemoBuilder::new(deployments.len(), config);
        let mut release_surface = None;
        let mut fingerprints = BTreeMap::new();
        let mut scopes = BTreeMap::new();
        let mut contracts = BTreeMap::new();
        let mut indexes = index::IndexBudget::default();
        let mut revision_ids = BTreeSet::new();
        let mut eligibility = Vec::new();
        let mut inactive = Vec::new();
        let mut local_releases = 0;

        // The existing per-version allowance also covers bounded record/order slots.
        let mut records = vec![None; deployments.len()];
        for (position, deployment, publication) in ordered {
            config
                .manifest_profile
                .validate_deployment(deployment)
                .map_err(manifest_error)?;
            let equal_prior = compatible
                .and_then(|catalog| catalog.record_by_id(&deployment.id))
                .filter(|record| record.deployment.as_ref() == deployment.as_ref());
            let encoded = if let Some(record) = equal_prior {
                Cow::Borrowed(
                    record
                        .attributes
                        .get("lsf.deployment")
                        .expect("compiler-owned deployment")
                        .as_bytes(),
                )
            } else {
                count!(work, compiler_deployment_encodes, 1);
                Cow::Owned(
                    codec
                        .encode_deployment(deployment)
                        .map_err(manifest_error)?,
                )
            };
            charge(&mut metadata_budget, encoded.len())?;
            if deployment.id.0 == "default" {
                return Err(error(
                    PlatformErrorCode::AlreadyExists,
                    "reserved-default-route",
                ));
            }
            let tenant = deployment
                .metadata
                .tenant
                .as_ref()
                .ok_or_else(|| error(PlatformErrorCode::InvalidArgument, "missing-tenant"))?;
            for id in [&tenant.0, &deployment.service.0, &deployment.id.0] {
                if !valid_identifier(id, config.max_identifier_bytes) {
                    return Err(error(
                        PlatformErrorCode::InvalidArgument,
                        "invalid-route-identifier",
                    ));
                }
            }
            let scope_key = (tenant.clone(), deployment.service.clone());
            if let Some(namespace) =
                scopes.insert(scope_key.clone(), deployment.metadata.namespace.clone())
            {
                if namespace != deployment.metadata.namespace {
                    return Err(error(
                        PlatformErrorCode::PermissionDenied,
                        "namespace-route-conflict",
                    ));
                }
            }
            if release.as_ref().is_none_or(|(digest, selected, _)| {
                digest != &deployment.release || selected != &publication
            }) {
                // Drop before awaiting the next fetch, not after its result is allocated.
                drop(release.take());
                drop(release_surface.take());
                fingerprints.clear();
                // This opt-in owner exists only for authenticated control
                // preparation. Each distinct package is read and verified once
                // within a fresh finite durable lease; a catalog of individually
                // bounded reads may exceed one window in total. No invocation,
                // recovery, cache lookup or historical replay renews here.
                // Failure leaves this private catalog unpublished, and commit
                // still rechecks every grant under its existing currentness fence.
                if let Some(authority) = control_authority {
                    authority.renew_control_lease()?;
                }
                let (artifact, execution) = execution::load(
                    artifacts,
                    &deployment.release,
                    publication.as_ref(),
                    recovery,
                    runtime_profile,
                    lifecycle,
                    control_authority.is_some() && !recovery,
                )
                .await?;
                #[cfg(test)]
                let artifact = ownership::metadata(artifact);
                match execution {
                    execution::Execution::Eligible(grant) => {
                        charge(&mut metadata_budget, grant.retained_bytes())?;
                        eligibility.try_reserve_exact(1).map_err(|_| {
                            error(
                                PlatformErrorCode::ResourceExhausted,
                                "route-admission-allocation",
                            )
                        })?;
                        eligibility.push(grant);
                    }
                    execution::Execution::Inactive(denied) => {
                        charge(&mut metadata_budget, denied.retained_bytes())?;
                        inactive.try_reserve_exact(1).map_err(|_| {
                            error(
                                PlatformErrorCode::ResourceExhausted,
                                "route-inactive-allocation",
                            )
                        })?;
                        inactive.push(denied);
                    }
                    execution::Execution::Unmanaged => local_releases += 1,
                }
                let digest_matches = artifact.verified_digest() == &deployment.release
                    && artifact
                        .descriptor()
                        .release_digest
                        .0
                        .eq_ignore_ascii_case(&deployment.release.0)
                    && artifact
                        .manifest()
                        .component_digest
                        .0
                        .eq_ignore_ascii_case(&deployment.release.0);
                if !digest_matches {
                    return Err(error(
                        PlatformErrorCode::CorruptArtifact,
                        "release-digest-mismatch",
                    ));
                }
                let stamp = reuse::metadata_stamp(&artifact);
                memo.push(position, stamp);
                release_surface = reuse::prior_release(
                    compatible,
                    &deployment.release,
                    publication.as_ref(),
                    stamp,
                )
                .map(reuse::Surface::new)
                .transpose()?;
                release = Some((deployment.release.clone(), publication.clone(), artifact));
            }
            let artifact = &release.as_ref().expect("current release was fetched").2;
            if let Some(grant) = eligibility.last().filter(|grant| {
                grant.release() == &deployment.release
                    && Some(grant.publication()) == publication.as_ref()
            }) {
                grant.authorize_tenant(tenant)?;
            }
            if let Some(denied) = inactive.last().filter(|entry| {
                entry.release() == &deployment.release
                    && Some(entry.publication()) == publication.as_ref()
            }) {
                denied.authorize_tenant(tenant)?;
                let unchanged = previous.is_some_and(|old| {
                    old.versions.get(&deployment.id) == versions.get(&deployment.id)
                        && old
                            .deployments
                            .get(&deployment.id)
                            .is_some_and(|value| value.as_ref() == deployment.as_ref())
                });
                if !recovery && !unchanged {
                    return Err(denied.error());
                }
            }
            if artifact.is_web_execution_projection() {
                config
                    .manifest_profile
                    .validate_web_execution_projection(deployment, artifact.manifest())
            } else {
                config
                    .manifest_profile
                    .validate_deployment_against_capsule(deployment, artifact.manifest())
            }
            .map_err(manifest_error)?;
            let mut descriptors = BTreeMap::new();
            if release_surface.is_none() {
                for descriptor in artifact.contracts() {
                    if descriptors.insert(&descriptor.id, descriptor).is_some() {
                        return Err(error(
                            PlatformErrorCode::AlreadyExists,
                            "duplicate-contract-id",
                        ));
                    }
                }
            }
            let mut callable = BTreeSet::new();
            let mut exported = BTreeMap::new();
            for export in &artifact.manifest().exports {
                if !valid_identifier(&export.contract.0, config.max_identifier_bytes) {
                    return Err(error(
                        PlatformErrorCode::IncompatibleContract,
                        "invalid-contract-id",
                    ));
                }
                let reused = release_surface
                    .as_ref()
                    .map(|surface| {
                        surface
                            .exports
                            .get(&export.contract.0)
                            .ok_or_else(reuse::invariant)
                    })
                    .transpose()?;
                let descriptor = if reused.is_some() {
                    None
                } else {
                    Some(*descriptors.get(&export.contract).ok_or_else(|| {
                        error(
                            PlatformErrorCode::IncompatibleContract,
                            "missing-export-contract-metadata",
                        )
                    })?)
                };
                // Canonical trees and their encoded bytes are temporary for one contract.
                // Both caches retain only computed SHA-256 fingerprints, never documentation
                // or type trees. The canonical bytes (and persisted schema IDs) are unchanged.
                let schema = match fingerprints.get(&export.contract) {
                    Some(schema) => String::clone(schema),
                    None => {
                        let schema = if let Some(reused) = reused {
                            reused.schema.clone()
                        } else {
                            contract_fingerprint(descriptor.expect("fresh descriptor"), work)?
                        };
                        charge_fingerprint(&mut metadata_budget, &[&export.contract.0, &schema])?;
                        fingerprints.insert(export.contract.clone(), schema.clone());
                        schema
                    }
                };
                let contract_key = (scope_key.clone(), export.contract.clone());
                if let Some(previous) = contracts.get(&contract_key) {
                    if previous != &schema {
                        return Err(error(
                            PlatformErrorCode::IncompatibleContract,
                            "conflicting-contract-metadata",
                        ));
                    }
                } else {
                    charge_fingerprint(
                        &mut metadata_budget,
                        &[
                            &tenant.0,
                            &deployment.service.0,
                            &export.contract.0,
                            &schema,
                        ],
                    )?;
                    contracts.insert(contract_key, schema.clone());
                }
                let mut functions = BTreeSet::new();
                if let Some(reused) = reused {
                    for function in &reused.functions {
                        callable.insert((export.contract.0.clone(), function.clone()));
                    }
                } else {
                    let mut interface_ids = BTreeSet::new();
                    for interface in &descriptor.expect("fresh descriptor").interfaces {
                        if !interface_ids.insert(&interface.id) {
                            return Err(error(
                                PlatformErrorCode::AlreadyExists,
                                "duplicate-interface-id",
                            ));
                        }
                        for function in &interface.functions {
                            if !valid_identifier(&function.id.0, config.max_identifier_bytes) {
                                return Err(error(
                                    PlatformErrorCode::IncompatibleContract,
                                    "invalid-function-id",
                                ));
                            }
                            if !functions.insert(function.id.0.clone()) {
                                return Err(error(
                                    PlatformErrorCode::AlreadyExists,
                                    "duplicate-function-id",
                                ));
                            }
                            callable.insert((export.contract.0.clone(), function.id.0.clone()));
                        }
                    }
                    if functions.is_empty() {
                        return Err(error(
                            PlatformErrorCode::IncompatibleContract,
                            "export-has-no-functions",
                        ));
                    }
                }
                if release_surface.is_none() {
                    exported.insert(
                        export.contract.0.clone(),
                        json::json!({"schema":schema,"functions":functions}),
                    );
                }
            }
            let derivation_reuse = equal_prior.filter(|_| release_surface.is_some());
            let revision_id = if let Some(record) = derivation_reuse {
                record.revision.clone()
            } else {
                deployment_revision_id_observed(deployment, work, config.manifest_profile)?
            };
            admission::charge_policy(&revision_id, deployment, &mut metadata_budget)?;
            if !revision_ids.insert(revision_id.clone()) {
                return Err(error(
                    PlatformErrorCode::AlreadyExists,
                    "duplicate-revision-policy",
                ));
            }
            let record = if let Some(record) = derivation_reuse {
                count!(work, record_derivation_reuses, 1);
                count!(work, record_payload_reuses, 1);
                Arc::clone(record)
            } else {
                let deployment_json = String::from_utf8(encoded.into_owned()).map_err(|_| {
                    error(PlatformErrorCode::Internal, "deployment-encoding-failed")
                })?;
                let exports_json = if let Some(surface) = &release_surface {
                    surface.fragment.to_owned()
                } else {
                    json::to_string(&exported).map_err(|_| {
                        error(PlatformErrorCode::Internal, "contract-encoding-failed")
                    })?
                };
                count!(work, record_derivations, 1);
                let mut attributes = Metadata::from([
                    ("lsf.deployment".to_owned(), deployment_json),
                    ("lsf.exports".to_owned(), exports_json),
                ]);
                if let Some(publication) = &publication {
                    attributes.insert(
                        "lsf.publication".to_owned(),
                        publication.as_str().to_owned(),
                    );
                }
                let candidate = RevisionRecord {
                    deployment: Arc::clone(deployment),
                    revision: revision_id,
                    publication: publication.clone(),
                    attributes,
                    execution: artifact.manifest().execution.clone(),
                    transactional: artifact.manifest().imports.iter().any(|import| {
                        super::rollouts::comparison::state::transaction_import(&import.contract.0)
                    }) || artifact.manifest().execution.state_model
                        == latent_manifest::StateModel::TransactionalKeyed,
                };
                previous
                    .and_then(|catalog| catalog.record_by_id(&deployment.id))
                    .filter(|record| record.as_ref() == &candidate)
                    .map_or_else(
                        || Arc::new(candidate),
                        |record| {
                            count!(work, record_payload_reuses, 1);
                            Arc::clone(record)
                        },
                    )
            };
            indexes.charge_record(&record, callable.len(), config, &mut metadata_budget)?;
            records[position.0] = Some(record);
        }
        drop(release);
        drop(release_surface);
        drop(fingerprints);
        drop(contracts);
        let records = records
            .into_iter()
            .map(|record| record.expect("every deployment was verified"))
            .collect::<Vec<_>>()
            .into_boxed_slice();
        // Equal explicit reapply may have allocated a new manifest. Keep exactly the
        // finalized record's Arc in both owners; object versions remain independent.
        for (deployment, record) in deployments.values_mut().zip(records.iter()) {
            *deployment = Arc::clone(&record.deployment);
        }
        // Reserve the maximum index allocation before constructing it. Charge
        // every record slot, including unresolved (legacy/custom) records.
        charge(
            &mut metadata_budget,
            records
                .len()
                .checked_mul(std::mem::size_of::<RecordIndex>())
                .ok_or_else(|| {
                    error(
                        PlatformErrorCode::ResourceExhausted,
                        "publication-reference-index-limit",
                    )
                })?,
        )?;
        let publication_references = super::publication_deletion::reference_index(&records)?;
        let packed = packing::assemble(&records, compatible, work)?;
        let paging_index = DeploymentIndex::build(&records, &versions, config, metadata_budget)?;
        charge(&mut metadata_budget, paging_index.retained_bytes())?;
        let mut catalog = CompiledCatalog {
            bindings: super::bindings::BindingCatalog::default(),
            deployments,
            versions,
            generation,
            generated_at_unix_millis,
            records,
            publication_references,
            paging_index,
            eligibility: eligibility.into_boxed_slice(),
            local_releases,
            inactive: inactive.into_boxed_slice(),
            routes: packed.routes,
            route_revisions: packed.route_revisions,
            endpoints: packed.endpoints,
            candidates: packed.candidates,
            reuse: memo.finish(config, &mut metadata_budget),
        };
        if inherit_bindings {
            catalog.bindings =
                super::bindings::inherit(&catalog, previous, artifacts, control_authority).await?;
        }
        charge(&mut metadata_budget, catalog.bindings.retained_bytes())?;
        #[cfg(target_pointer_width = "64")]
        catalog.index_routes();
        Ok(catalog)
    }
    .await;
    result
}

fn valid_identifier(value: &str, maximum: usize) -> bool {
    !value.is_empty() && value.len() <= maximum && !value.chars().any(char::is_control)
}

fn charge(remaining: &mut usize, bytes: usize) -> Result<(), PlatformError> {
    *remaining = remaining.checked_sub(bytes).ok_or_else(|| {
        error(
            PlatformErrorCode::ResourceExhausted,
            "catalog-state-byte-limit",
        )
    })?;
    Ok(())
}

fn charge_fingerprint(remaining: &mut usize, fields: &[&str]) -> Result<(), PlatformError> {
    // Charge key/digest storage and conservative per-entry tree bookkeeping before
    // retaining it. Charges are not refunded when the single-release cache rotates.
    charge(remaining, 256)?;
    for field in fields {
        charge(remaining, field.len())?;
    }
    Ok(())
}
