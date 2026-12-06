use std::collections::{BTreeMap, BTreeSet};

use latent_admission::{
    CellClassPolicy, DeadlinePolicy, NodeAdmissionPolicy, OverloadPolicy, QueueClassPolicy,
    QuotaLimits, TenantAdmissionPolicy, TrustClassPolicy,
};
use latent_core::{InvocationPrincipal, PlatformError, PrincipalKind, ResourceBudget, TenantId};
use latent_routing::revision_policy::ThreadingModel;

use super::validation::Capacity;
use super::{
    invalid, CredentialConfig, CredentialRole, NodeConfig, CONTEXT_BYTES, IDENTIFIER_BYTES,
    TRUST_CLASS,
};

pub(super) fn admission(
    config: &NodeConfig,
    capacity: &Capacity,
    wasmtime: &latent_wasmtime::WasmtimeConfig,
    transactional_triggers: Option<&super::triggers::TriggerSettings>,
) -> Result<NodeAdmissionPolicy, PlatformError> {
    let limits = quota(config, capacity)?;
    let threading_models = threading_models(config, wasmtime)?;
    let classes: BTreeSet<_> = config.cells.iter().map(|cell| cell.class.clone()).collect();
    let tenants = tenant_policies(config, limits, &classes, transactional_triggers)?;
    let policy = NodeAdmissionPolicy {
        budget_ceiling: budget(config, capacity.maximum_memory),
        limits,
        tenants,
        trust_classes: BTreeMap::from([(
            TRUST_CLASS.to_owned(),
            TrustClassPolicy {
                limits,
                allowed_cell_classes: classes,
            },
        )]),
        queue_classes: BTreeMap::from([(
            "default".to_owned(),
            QueueClassPolicy {
                minimum_priority: 0,
                maximum_priority: u8::MAX,
                maximum_queued_activations: capacity.reservations,
            },
        )]),
        cell_classes: config
            .cells
            .iter()
            .map(|cell| {
                (
                    cell.class.clone(),
                    CellClassPolicy {
                        maximum_memory_bytes: cell.maximum_memory_bytes,
                        parallelism: cell.capacity,
                        threading_models: threading_models.clone(),
                        features: BTreeSet::new(),
                    },
                )
            })
            .collect(),
        maximum_payload_bytes: config.limits.maximum_payload_bytes as u64,
        maximum_priority: u8::MAX,
        maximum_identifier_bytes: IDENTIFIER_BYTES,
        // Request metadata, the trusted operator claim, and the two packed
        // catalog revision attributes share this aggregate admission bound.
        maximum_metadata_entries: 67,
        maximum_metadata_bytes: CONTEXT_BYTES,
        overload: OverloadPolicy {
            maximum_cpu_pressure_milli: 950,
            maximum_memory_pressure_milli: 950,
            maximum_sample_age_millis: 2000,
        },
        deadline: DeadlinePolicy {
            estimated_service_time_millis: 1,
            minimum_execution_time_millis: 1,
            safety_margin_millis: 0,
        },
        architecture: std::env::consts::ARCH.to_owned(),
        region: None,
        zone: None,
    };
    policy
        .validate_profile(config.budget_profile.profile())
        .map_err(|_| invalid("admission"))?;
    Ok(policy)
}

fn tenant_policies(
    config: &NodeConfig,
    limits: QuotaLimits,
    classes: &BTreeSet<String>,
    transactional_triggers: Option<&super::triggers::TriggerSettings>,
) -> Result<BTreeMap<TenantId, TenantAdmissionPolicy>, PlatformError> {
    let mut tenants: BTreeMap<TenantId, TenantAdmissionPolicy> = BTreeMap::new();
    let new_tenant = || TenantAdmissionPolicy {
        limits,
        maximum_payload_bytes: config.limits.maximum_payload_bytes as u64,
        maximum_priority: u8::MAX,
        allowed_subjects: BTreeSet::new(),
        allowed_principal_kinds: Vec::new(),
        allowed_trust_classes: BTreeSet::from([TRUST_CLASS.to_owned()]),
        allowed_cell_classes: classes.clone(),
    };
    for credential in &config.credentials {
        let policy = tenants
            .entry(TenantId(credential.tenant.clone()))
            .or_insert_with(&new_tenant);
        policy.allowed_subjects.insert(credential.subject.clone());
        let kind = principal_kind(credential.role);
        if !policy.allowed_principal_kinds.contains(&kind) {
            policy.allowed_principal_kinds.push(kind);
        }
    }
    if let Some(super::HttpIngressConfig {
        authentication: super::HttpAuthentication::PublicOrigins { origins },
        ..
    }) = &config.http_ingress
    {
        for origin in origins {
            let tenant = tenants
                .get_mut(&TenantId(origin.tenant.clone()))
                .ok_or_else(|| invalid("httpIngress.publicOriginTenant"))?;
            add_trigger_principal(tenant, &origin.subject);
        }
    }
    local_service_principals(config, &mut tenants)?;
    if let Some(triggers) = transactional_triggers {
        for binding in &triggers.configuration.bindings {
            let tenant = tenants
                .entry(TenantId(binding.tenant.clone()))
                .or_insert_with(&new_tenant);
            add_trigger_principal(tenant, &binding.principal_subject);
        }
    }
    Ok(tenants)
}

fn add_trigger_principal(tenant: &mut TenantAdmissionPolicy, subject: &str) {
    tenant.allowed_subjects.insert(subject.to_owned());
    if !tenant
        .allowed_principal_kinds
        .contains(&PrincipalKind::Trigger)
    {
        tenant.allowed_principal_kinds.push(PrincipalKind::Trigger);
    }
}

fn threading_models(
    config: &NodeConfig,
    wasmtime: &latent_wasmtime::WasmtimeConfig,
) -> Result<Vec<ThreadingModel>, PlatformError> {
    let models = vec![ThreadingModel::SingleThreaded, ThreadingModel::Reentrant];
    let selected = match config.engine.threading_profile {
        super::model::EngineThreadingProfile::SingleThreaded => None,
        super::model::EngineThreadingProfile::CContext144SyncCooperativeV1 => {
            Some(latent_wasmtime::NativeThreadProfile::CContext144SyncCooperativeV1)
        }
        #[cfg(feature = "development-c-library-verification")]
        super::model::EngineThreadingProfile::CContext144LargeLibraryV1 => {
            Some(latent_wasmtime::NativeThreadProfile::CContext144LargeLibraryV1)
        }
        super::model::EngineThreadingProfile::RustContext40SyncCooperativeV1 => {
            Some(latent_wasmtime::NativeThreadProfile::RustContext40SyncCooperativeV1)
        }
        #[cfg(feature = "development-rust-http-combined")]
        super::model::EngineThreadingProfile::RustContext40CombinedHttpDiagnosticV1 => {
            Some(latent_wasmtime::NativeThreadProfile::RustContext40CombinedHttpDiagnosticV1)
        }
        #[cfg(feature = "development-rust-worker-http")]
        super::model::EngineThreadingProfile::RustContext40WorkerHttpV1 => {
            Some(latent_wasmtime::NativeThreadProfile::RustContext40WorkerHttpV1)
        }
    };
    if let Some(selected) = selected {
        let installation = config
            .providers
            .as_ref()
            .and_then(|providers| providers.activation_runtime.as_ref())
            .ok_or_else(|| invalid("admission.threadingProfile.activationRuntime"))?;
        // All configured cell classes use this same validated engine. Match
        // its original per-Store owner limits; engine capability alone must
        // never advertise a cooperative cell or create additional capacity.
        if !installation.native_threads
            || !wasmtime.owned_native_threads
            || !wasmtime.owned_native_stacks
            || wasmtime.native_thread_profile != selected
            || wasmtime.activation_runtime != Some(installation.runtime_limits())
        {
            return Err(invalid("admission.threadingProfile.runtime"));
        }
        // Both selected sync verifiers accept only Cooperative manifests. Do not
        // advertise the ordinary models on this differently configured engine.
        return Ok(vec![ThreadingModel::Cooperative]);
    }
    Ok(models)
}

fn quota(config: &NodeConfig, capacity: &Capacity) -> Result<QuotaLimits, PlatformError> {
    let count = u64::from(capacity.reservations);
    Ok(QuotaLimits {
        // Admission's active count includes both queued and executing work.
        // Every request briefly reserves queued capacity, even on idle cells.
        maximum_concurrent_activations: capacity.reservations,
        maximum_queued_activations: capacity.reservations,
        maximum_reserved_cpu_fuel: count
            .checked_mul(config.execution.maximum_cpu_fuel)
            .ok_or_else(|| invalid("execution.maximumCpuFuel"))?,
        maximum_reserved_memory_bytes: count
            .checked_mul(capacity.maximum_memory)
            .ok_or_else(|| invalid("cells.maximumMemoryBytes"))?,
    })
}

fn local_service_principals(
    config: &NodeConfig,
    tenants: &mut BTreeMap<TenantId, TenantAdmissionPolicy>,
) -> Result<(), PlatformError> {
    let Some(providers) = &config.providers else {
        return Ok(());
    };
    let Some(local) = &providers.local_service else {
        return Ok(());
    };
    let definitions = providers.definitions()?;
    let tenant_id = TenantId(local.identity.tenant.clone());
    let tenant = tenants
        .get_mut(&tenant_id)
        .ok_or_else(|| invalid("providers.localService.tenant"))?;
    for binding in definitions {
        if binding.manifest.mode == latent_manifest::BindingMode::IsolatedLocal {
            let subject = InvocationPrincipal::local_service_subject(
                &tenant_id,
                &binding.manifest.consumer.service,
            );
            if subject.len() > IDENTIFIER_BYTES {
                return Err(invalid("providers.localService.consumer"));
            }
            tenant.allowed_subjects.insert(subject);
            if !tenant
                .allowed_principal_kinds
                .contains(&PrincipalKind::Service)
            {
                tenant.allowed_principal_kinds.push(PrincipalKind::Service);
            }
        }
    }
    Ok(())
}

pub(super) fn budget(config: &NodeConfig, memory: u64) -> ResourceBudget {
    let mut budget = ResourceBudget {
        cpu_fuel: config.execution.maximum_cpu_fuel,
        memory_bytes: memory,
        wall_time_limit_millis: Some(config.execution.maximum_wall_time_millis),
        child_calls: 0,
        outbound_requests: 0,
        state_read_bytes: 0,
        state_write_bytes: 0,
        blob_read_bytes: 0,
        blob_write_bytes: 0,
        log_bytes: config.execution.maximum_log_bytes,
        effect_count: 0,
    };
    config.budget_profile.apply(&mut budget);
    budget
}

pub(super) fn principal(credential: &CredentialConfig) -> InvocationPrincipal {
    InvocationPrincipal {
        subject: credential.subject.clone(),
        kind: principal_kind(credential.role),
        tenant: Some(TenantId(credential.tenant.clone())),
        service: None,
        claims: if credential.role == CredentialRole::Operator {
            BTreeMap::from([("latent.node.operator".to_owned(), "true".to_owned())])
        } else {
            BTreeMap::new()
        },
    }
}

const fn principal_kind(role: CredentialRole) -> PrincipalKind {
    match role {
        CredentialRole::Invoke => PrincipalKind::User,
        CredentialRole::Admin | CredentialRole::Operator => PrincipalKind::Administrator,
    }
}
