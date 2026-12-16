//! Signed requirements constrain the existing HTTP provider and effect authority.
mod dispatch;
use crate::config::state::OperationSettings;
pub(in crate::standalone::state) use dispatch::DispatchRegistry;
use latent_artifacts::SelectedTransactionAsset;
use latent_capabilities::{broker::http::HTTP_CAPABILITY, namespace::INTENT_CONTRACT};
use latent_core::{InvocationPrincipal, Metadata, PlatformError, PrincipalKind, ServiceId};
use latent_effects::{
    authority::{DispatchCeiling, EffectAuthorityOwner, EffectScope},
    runtime::DeferredEffectAdapter,
};
use latent_http::deferred::HttpEffectAdapter;
use latent_manifest::{DeploymentManifest, TransactionOperationMode};
use latent_node::{transaction_runtime::TransactionInstallationSelection, PolicyCallBinding};
use latent_policy::capability::{GrantRestriction, PolicyStore};
use serde::Deserialize;
use std::sync::Arc;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Requirements {
    format_version: u32,
    protocol: String,
    capsule: String,
    deployment: String,
    state_binding: String,
    namespace: String,
    companion_digest: String,
    binding: String,
    operation: String,
    adapter: String,
    payload_format: String,
    idempotency_profile: String,
    ceiling: DispatchCeiling,
}

/// Retained decoder association only. This reads the same signed requirements
/// and current configured adapter; it installs no authority or dispatch rule.
pub(in crate::standalone::state) fn recovery_profile(
    asset: &SelectedTransactionAsset,
    operation: &OperationSettings,
    adapters: &[Arc<HttpEffectAdapter>],
) -> Result<Option<(EffectScope, latent_effects::authority::DispatchProfile)>, PlatformError> {
    let Some(config) = &operation.deferred_http else {
        return Ok(None);
    };
    let (digest, bytes) = asset.deferred_http_requirements().ok_or_else(denied)?;
    if digest.to_string() != config.requirements_digest || bytes.len() > 8192 {
        return Err(denied());
    }
    let requirement: Requirements = serde_json::from_slice(bytes).map_err(|_| denied())?;
    let declaration = asset.declaration();
    if requirement.format_version != 1
        || requirement.protocol != "lsf-atomic-idempotent-http-v1"
        || requirement.capsule != declaration.capsule
        || requirement.deployment != declaration.deployment
        || requirement.state_binding != declaration.binding
        || requirement.namespace != declaration.namespace
        || requirement.companion_digest != asset.asset_digest().to_string()
        || requirement.operation != "http"
        || requirement.adapter != "qualified-http-effect-v1"
        || requirement.payload_format != "http-body-value-v1"
    {
        return Err(denied());
    }
    let mut matching = adapters.iter().filter(|adapter| {
        adapter.profile().provider == config.provider_id
            && adapter.endpoint().endpoint_incarnation == config.provider_incarnation
            && adapter.profile().idempotency_profile == requirement.idempotency_profile
    });
    let adapter = matching.next().ok_or_else(denied)?;
    if matching.next().is_some() {
        return Err(denied());
    }
    let scope = EffectScope {
        tenant: operation.tenant.0.clone(),
        namespace: declaration.namespace.clone(),
        incarnation: operation.incarnation,
        publication: operation.publication.as_str().into(),
        binding: requirement.binding,
        operation: "http".into(),
    };
    let rule = adapter
        .rule(
            scope,
            1,
            adapter.provider_reference().configuration_epoch(),
            requirement.ceiling,
        )
        .map_err(|_| denied())?;
    if rule.protected_credential_reference != config.credential_reference {
        return Err(denied());
    }
    Ok(Some((rule.scope, rule.profile)))
}

#[allow(
    clippy::too_many_arguments,
    reason = "Each original installed owner remains explicit at the startup seal"
)]
#[expect(
    clippy::too_many_lines,
    reason = "Signed capture, policy generation, selected namespace and original native acceptance remain one visible seal"
)]
pub(super) fn install(
    asset: &SelectedTransactionAsset,
    writer: Option<&SelectedTransactionAsset>,
    operation: &OperationSettings,
    deployment: &DeploymentManifest,
    adapters: &[Arc<HttpEffectAdapter>],
    policy: &Arc<PolicyStore>,
    authority: &EffectAuthorityOwner,
    selected: Option<&latent_control_store::InstalledTransactionSelection>,
    original: &Arc<latent_core::native_capacity::NativeReservation>,
    deadline: std::time::Instant,
    registry: &DispatchRegistry,
    metadata: Arc<latent_core::native_capacity::NativeBufferPermit>,
) -> Result<Option<(String, Arc<PolicyCallBinding>)>, PlatformError> {
    let Some(config) = &operation.deferred_http else {
        return Ok(None);
    };
    let (digest, bytes) = asset.deferred_http_requirements().ok_or_else(denied)?;
    if digest.to_string() != config.requirements_digest || bytes.len() > 8192 {
        return Err(denied());
    }
    let requirements: Requirements = serde_json::from_slice(bytes).map_err(|_| denied())?;
    let declaration = asset.declaration();
    let export = declaration
        .operations
        .iter()
        .find(|e| e.operation == operation.function)
        .ok_or_else(denied)?;
    if requirements.format_version != 1
        || requirements.protocol != "lsf-atomic-idempotent-http-v1"
        || requirements.capsule != declaration.capsule
        || requirements.deployment != declaration.deployment
        || requirements.state_binding != declaration.binding
        || requirements.namespace != declaration.namespace
        || requirements.companion_digest != asset.asset_digest().to_string()
        || requirements.operation != "http"
        || requirements.adapter != "qualified-http-effect-v1"
        || requirements.payload_format != "http-body-value-v1"
        || export.mode != TransactionOperationMode::StrictCommand
    {
        return Err(denied());
    }
    latent_core::transaction_contract::identity(&requirements.binding).map_err(|_| denied())?;
    let mut matches = adapters.iter().filter(|a| {
        a.profile().provider == config.provider_id
            && a.endpoint().endpoint_incarnation == config.provider_incarnation
            && a.profile().idempotency_profile == requirements.idempotency_profile
    });
    let adapter = matches.next().ok_or_else(denied)?;
    if matches.next().is_some() {
        return Err(denied());
    }
    let reference = adapter.provider_reference();
    let generation = policy.capture_control_generation(deadline)?;
    let grants: Vec<_> = deployment
        .grants
        .iter()
        .filter(|g| g.capability.0 == INTENT_CONTRACT)
        .collect();
    if grants.len() != 1
        || config.staging_policies != [grants[0].policy.0.clone()]
        || !grants[0].constraints.is_empty()
    {
        return Err(denied());
    }
    let binding = Arc::new(PolicyCallBinding {
        policies: config.staging_policies.clone(),
        binding: config.staging_binding.clone(),
        profile: adapter.profile().adapter.clone(),
        configuration_digest: format!(
            "sha256:{}",
            adapter
                .profile()
                .idempotency_profile
                .strip_prefix("qualified-http-v1:")
                .ok_or_else(denied)?
        ),
        configuration_epoch: reference.configuration_epoch(),
        operations: vec!["stage".into()],
        deployment: GrantRestriction {
            operations: grants[0].operations.clone(),
            resources: None,
            ceiling: None,
        },
        provider_configuration: GrantRestriction {
            operations: Vec::new(),
            resources: None,
            ceiling: None,
        },
    });
    let staging = policy.snapshot(
        &operation.tenant,
        &binding.policies,
        &binding.binding,
        deadline,
    )?;
    staging.check_provider_configuration(
        INTENT_CONTRACT,
        &binding.profile,
        &binding.configuration_digest,
        binding.configuration_epoch,
    )?;
    binding.deployment.validate(INTENT_CONTRACT)?;
    let scope = EffectScope {
        tenant: operation.tenant.0.clone(),
        namespace: declaration.namespace.clone(),
        incarnation: operation.incarnation,
        publication: operation.publication.as_str().into(),
        binding: requirements.binding,
        operation: "http".into(),
    };
    let mut rule = adapter
        .rule(
            scope,
            generation.persisted_generation(),
            reference.configuration_epoch(),
            requirements.ceiling,
        )
        .map_err(|_| denied())?;
    if rule.protected_credential_reference != config.credential_reference {
        return Err(denied());
    }
    rule.enabled = super::policy::dispatch_enabled(
        policy,
        &operation.tenant.0,
        &config.dispatch_policies,
        &config.dispatch_binding,
        deadline,
    )?;
    let intent_name = rule.scope.binding.clone();
    let dispatch = dispatch_policy(
        Arc::clone(policy),
        asset,
        operation,
        deployment,
        adapter,
        rule.clone(),
        metadata,
    )?;
    if rule.enabled {
        dispatch.authorize(
            "POST",
            &adapter.endpoint().operation_path,
            requirements.ceiling.maximum_payload_bytes,
            deadline,
        )?;
        dispatch.authorize("GET", &adapter.endpoint().operation_path, 0, deadline)?;
    }
    // An absent namespace is management-only. It cannot authorize staging or
    // dispatch until an actual current incarnation is captured on restart.
    if let Some(selected) = selected {
        let fresh = registry.register(dispatch)?;
        let mut rule = Some(rule);
        policy.with_control_generation(&generation, deadline, &mut |_| {
            let mut publish = || {
                original
                    .with_live(|| {
                        if fresh {
                            authority
                                .publish(rule.take().ok_or_else(denied)?)
                                .map_err(|_| denied())
                        } else {
                            Ok(())
                        }
                    })
                    .map_err(|_| denied())?
            };
            if let Some(current) = writer {
                selected.with_dispatch_source(
                    current.publication(),
                    asset.publication(),
                    &mut publish,
                )
            } else {
                selected.with_current(asset.publication(), &mut publish)
            }
        })?;
    }
    // A prior publication has no guest installation or staging binding.
    Ok(writer.is_none().then_some((intent_name, binding)))
}

/// Keep a specific already-authorized HTTP service source after the
/// in-place v1 -> v2 rewrite. No route, immediate grant or caller moves.
pub(super) fn check_migrated_source(
    view: &latent_state::embedded::ReadView,
    namespace: &latent_state::namespace::NamespaceRecord,
    sender: &SelectedTransactionAsset,
    writer: &SelectedTransactionAsset,
) -> Result<(), PlatformError> {
    let source = sender.declaration();
    let target = writer.declaration();
    if source.capsule != target.capsule
        || source.deployment != target.deployment
        || source.binding != target.binding
        || source.namespace != target.namespace
        || source.namespace != namespace.id.0
        || target.state_schema != namespace.state_schema
        || source.host_abi_digest != target.host_abi_digest
        || source.profile != target.profile
        || sender.deferred_event_requirements().is_some()
        || writer.deferred_event_requirements().is_some()
        || !latent_state::recovery::migration::matches_effect_source(
            view,
            namespace,
            &source.state_schema,
        )
        .map_err(|_| denied())?
    {
        return Err(denied());
    }
    let requirements = |asset: &SelectedTransactionAsset| -> Result<Requirements, PlatformError> {
        let (_, document) = asset.deferred_http_requirements().ok_or_else(denied)?;
        if document.len() > 8192 {
            return Err(denied());
        }
        serde_json::from_slice(document).map_err(|_| denied())
    };
    let original = requirements(sender)?;
    let active = requirements(writer)?;
    if original.binding != active.binding
        || original.idempotency_profile != active.idempotency_profile
    {
        return Err(denied());
    }
    Ok(())
}

// The ordinary service mode rejects an HTTP import entirely. The explicit
// denial mode requires its ABI for typed permission-denied responses, while
// both the signed capsule and deployment must have zero outbound budget.
fn service_imports_match(
    imports: &[latent_manifest::ContractImport],
    deny_guest_http: bool,
    capsule_requests: u32,
    deployment_requests: u32,
) -> bool {
    if !imports
        .iter()
        .any(|entry| entry.contract.0 == INTENT_CONTRACT && !entry.optional)
    {
        return false;
    }
    let mut http = imports
        .iter()
        .filter(|entry| entry.contract.0 == HTTP_CAPABILITY);
    if deny_guest_http {
        capsule_requests == 0
            && deployment_requests == 0
            && http.next().is_some_and(|entry| !entry.optional)
            && http.next().is_none()
    } else {
        http.next().is_none()
    }
}

fn dispatch_policy(
    policy: Arc<PolicyStore>,
    asset: &SelectedTransactionAsset,
    operation: &OperationSettings,
    deployment: &DeploymentManifest,
    adapter: &HttpEffectAdapter,
    rule: latent_effects::authority::EffectRule,
    metadata: Arc<latent_core::native_capacity::NativeBufferPermit>,
) -> Result<dispatch::DispatchPolicy, PlatformError> {
    let config = operation.deferred_http.as_ref().ok_or_else(denied)?;
    let grants: Vec<_> = deployment
        .grants
        .iter()
        .filter(|g| g.capability.0 == HTTP_CAPABILITY)
        .collect();
    let restriction = if config.service_integration() {
        // This explicit native effect owner has no immediate HTTP guest grant.
        // Signed INTENT/source requirements and current dispatch policy still
        // constrain the exact rule, provider and every HTTP acceptance fence.
        let manifest = asset.metadata().manifest();
        if !grants.is_empty()
            || !service_imports_match(
                &manifest.imports,
                config.requires_denied_http_import(),
                manifest.execution.resource_budget_ceiling.outbound_requests,
                deployment.resources.outbound_requests,
            )
        {
            return Err(denied());
        }
        GrantRestriction {
            operations: vec!["send".into()],
            resources: None,
            ceiling: None,
        }
    } else {
        if grants.len() != 1
            || config.dispatch_policies != [grants[0].policy.0.clone()]
            || !grants[0].constraints.is_empty()
        {
            return Err(denied());
        }
        GrantRestriction {
            operations: grants[0].operations.clone(),
            resources: None,
            ceiling: None,
        }
    };
    let reference = adapter.provider_reference();
    let service = ServiceId(declaration_service(asset).into());
    let principal = InvocationPrincipal {
        subject: InvocationPrincipal::local_service_subject(&operation.tenant, &service),
        kind: PrincipalKind::Service,
        tenant: Some(operation.tenant.clone()),
        service: Some(service),
        claims: Metadata::new(),
    };
    let selection = if config.service_integration() {
        latent_capabilities::namespace::RecoverySelection::ServiceIntegration
    } else {
        latent_capabilities::namespace::RecoverySelection::OriginalCaller
    };
    let caller_scope = latent_capabilities::namespace::CallerScope::derive(&principal, &selection)?;
    Ok(dispatch::DispatchPolicy {
        rule,
        policy,
        publication: asset.publication().clone(),
        principal,
        caller_scope,
        service: declaration_service(asset).into(),
        policies: config.dispatch_policies.clone(),
        binding: config.dispatch_binding.clone(),
        restriction,
        reference: reference.clone(),
        origin: adapter.endpoint().origin.clone(),
        _metadata: metadata,
    })
}

fn declaration_service(asset: &SelectedTransactionAsset) -> &str {
    &asset.metadata().manifest().metadata.name
}
fn denied() -> PlatformError {
    crate::standalone::error(
        latent_core::PlatformErrorCode::PermissionDenied,
        "signed-http-effect-installation-refused",
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use latent_core::ContractId;
    use latent_manifest::ContractImport;

    #[test]
    fn denied_guest_http_needs_an_exact_import_and_no_outbound_budget() {
        let intent = ContractImport {
            contract: ContractId(INTENT_CONTRACT.into()),
            optional: false,
        };
        let http = ContractImport {
            contract: ContractId(HTTP_CAPABILITY.into()),
            optional: false,
        };
        let imports = [intent.clone(), http.clone()];
        assert!(service_imports_match(&imports, true, 0, 0));
        assert!(service_imports_match(
            std::slice::from_ref(&intent),
            false,
            0,
            0
        ));
        assert!(!service_imports_match(&imports, false, 0, 0));
        assert!(!service_imports_match(&imports, true, 1, 0));
        assert!(!service_imports_match(&imports, true, 0, 1));
        assert!(!service_imports_match(
            std::slice::from_ref(&intent),
            true,
            0,
            0
        ));
        assert!(!service_imports_match(
            std::slice::from_ref(&http),
            true,
            0,
            0
        ));
        assert!(!service_imports_match(
            &[intent.clone(), http.clone(), http.clone()],
            true,
            0,
            0
        ));
        assert!(!service_imports_match(
            &[
                intent,
                ContractImport {
                    optional: true,
                    ..http
                }
            ],
            true,
            0,
            0
        ));
    }
}
