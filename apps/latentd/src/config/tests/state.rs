use super::*;
use latent_core::BudgetProfile;

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
fn incoming() -> (TempDir, NodeConfig, serde_json::Value) {
    use std::os::unix::fs::PermissionsExt;

    let (directory, mut config) = configured();
    write_test_admission_policy(&directory.path().join("policy.json"));
    let path = directory.path().join("incoming.json");
    let configuration = serde_json::json!({
        "formatVersion": 1,
        "endpoint": {"peer":"127.0.0.1:4222","serverName":"localhost","allowNonPublicPeer":true},
        "publicRoots": true, "extraRoots": [], "bindings": [{
            "id":"input", "tenant":"a", "principalSubject":"input",
            "service":"a/service", "contract":"a:service/api@1.0.0", "function":"update",
            "route":null, "stream":"INPUT", "consumer":"PROCESS", "filterSubject":"input.event",
            "budget":{"cpuFuel":1000,"memoryBytes":65536,"wallTimeMillis":1000,
                "childCalls":0,"outboundRequests":0,"blobReadBytes":0,"blobWriteBytes":0,"logBytes":0},
            "transaction":{"processingScope":"orders", "namespace":"orders", "incarnation":1,
                "qualification":{"formatVersion":1,"serverVersion":"2.14.6",
                    "streamCreated":"2026-10-06T00:00:00Z","maximumMessages":10000,
                    "maximumBytes":67_108_864,"maximumAgeMillis":0,"maximumMessageBytes":16384},
                "duplicateWindowMillis":30000,"stateReadBytes":4096,"stateWriteBytes":2048,"effectCount":2}
        }], "maximumPayloadBytes":1024,"operationTimeoutMillis":1000,"pollIntervalMillis":10,
        "maximumDeliveries":3,"ackWaitMillis":3000,"redeliveryDelayMillis":100
    });
    std::fs::write(&path, serde_json::to_vec(&configuration).unwrap()).unwrap();
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600)).unwrap();
    config.transactional_triggers = Some(super::super::TriggerInstallation {
        id: "incoming".into(),
        epoch: 1,
        start_paused: true,
        configuration_file: path,
        credential_directory: directory.path().to_path_buf(),
        credentials: vec![super::super::TriggerCredentialFile {
            tenant: "a".into(),
            reference: "input".into(),
            file: "credential".into(),
            username: None,
        }],
    });
    (directory, config, configuration)
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[test]
fn incoming_configuration_requires_private_leaf_before_runtime_custody_check() {
    use std::os::unix::fs::PermissionsExt;

    let (directory, config, _) = incoming();
    let path = directory.path().join("incoming.json");
    assert!(super::super::triggers::derive(&config).unwrap().is_some());
    // Deriving settings does not open the store or admit the input owner.
    let settings = config.derive().unwrap();
    let selected = settings.transactional_triggers.as_ref().unwrap();
    assert!(selected.installation.start_paused);
    let incoming = &settings.admission.tenants[&latent_core::TenantId("a".into())];
    assert_eq!(
        incoming.allowed_subjects,
        std::collections::BTreeSet::from(["input".to_owned()])
    );
    assert_eq!(
        incoming.allowed_principal_kinds,
        [latent_core::PrincipalKind::Trigger]
    );
    let other = &settings.admission.tenants[&latent_core::TenantId("examples".into())];
    assert!(!other.allowed_subjects.contains("input"));
    assert!(!other
        .allowed_principal_kinds
        .contains(&latent_core::PrincipalKind::Trigger));
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
    assert!(failure(config.derive())
        .message
        .contains("transactionalTriggers.configurationProtection"));
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[test]
fn incoming_principals_are_deduplicated_and_merge_only_into_their_tenant() {
    let (directory, mut config, mut document) = incoming();
    let baseline = config.derive().unwrap();
    let original = &baseline.admission.tenants[&TenantId("examples".into())];
    let template = document["bindings"][0].clone();
    let mut alias = template.clone();
    alias["id"] = "input-alias".into();
    alias["consumer"] = "ALIAS".into();
    document["bindings"].as_array_mut().unwrap().push(alias);
    let mut existing = template;
    existing["id"] = "existing-tenant-input".into();
    existing["tenant"] = "examples".into();
    existing["principalSubject"] = "existing-input".into();
    existing["service"] = "examples/service".into();
    existing["consumer"] = "EXAMPLES".into();
    existing["filterSubject"] = "examples.event".into();
    document["bindings"].as_array_mut().unwrap().push(existing);
    let credentials = &mut config.transactional_triggers.as_mut().unwrap().credentials;
    credentials[0].username = Some("input-consumer".into());
    credentials.push(super::super::TriggerCredentialFile {
        tenant: "examples".into(),
        reference: "examples-input".into(),
        file: "examples-credential".into(),
        username: Some("example-consumer".into()),
    });
    fs::write(
        directory.path().join("incoming.json"),
        serde_json::to_vec(&document).unwrap(),
    )
    .unwrap();

    let settings = config.derive().unwrap();
    let incoming = &settings.admission.tenants[&TenantId("a".into())];
    assert_eq!(
        incoming.allowed_subjects,
        std::collections::BTreeSet::from(["input".to_owned()])
    );
    assert_eq!(incoming.allowed_principal_kinds, [PrincipalKind::Trigger]);
    assert_eq!(incoming.allowed_cell_classes, original.allowed_cell_classes);
    assert_eq!(
        incoming.allowed_trust_classes,
        original.allowed_trust_classes
    );
    assert_eq!(
        incoming.maximum_payload_bytes,
        original.maximum_payload_bytes
    );
    assert_eq!(
        incoming.limits.maximum_concurrent_activations,
        original.limits.maximum_concurrent_activations
    );
    let existing = &settings.admission.tenants[&TenantId("examples".into())];
    let mut subjects = original.allowed_subjects.clone();
    subjects.insert("existing-input".into());
    assert_eq!(existing.allowed_subjects, subjects);
    assert_eq!(
        existing.allowed_principal_kinds,
        [PrincipalKind::Administrator, PrincipalKind::Trigger]
    );
    assert!(!existing.allowed_subjects.contains("input"));

    let credentials = &mut config.transactional_triggers.as_mut().unwrap().credentials;
    credentials[1].username = credentials[0].username.clone();
    assert!(failure(config.derive())
        .message
        .contains("transactionalTriggers.credentials"));
    config
        .transactional_triggers
        .as_mut()
        .unwrap()
        .credentials
        .truncate(1);
    assert!(failure(config.derive())
        .message
        .contains("transactionalTriggers.credentials"));

    config.transactional_triggers = None;
    let without = config.derive().unwrap();
    let tenants = &without.admission.tenants;
    assert!(!tenants.contains_key(&TenantId("a".into())));
    let existing = &tenants[&TenantId("examples".into())];
    assert_eq!(existing.allowed_subjects, original.allowed_subjects);
    assert_eq!(
        existing.allowed_principal_kinds,
        original.allowed_principal_kinds
    );
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[test]
fn shared_broker_requires_distinct_named_publish_and_consume_users() {
    let (directory, mut config, mut document) = incoming();
    config.providers =
        Some(serde_json::from_value(super::events::document()["providers"].clone()).unwrap());
    let set = |config: &mut NodeConfig, publisher: Option<&str>, consumer: Option<&str>| {
        config
            .providers
            .as_mut()
            .unwrap()
            .events
            .as_mut()
            .unwrap()
            .credential_username = publisher.map(str::to_owned);
        config.transactional_triggers.as_mut().unwrap().credentials[0].username =
            consumer.map(str::to_owned);
    };
    for (publisher, consumer) in [
        (None, None),
        (Some("publisher"), None),
        (None, Some("consumer")),
        (Some("both"), Some("both")),
    ] {
        set(&mut config, publisher, consumer);
        assert!(super::super::triggers::derive(&config)
            .err()
            .unwrap()
            .message
            .contains("transactionalTriggers.distinctPublisherUser"));
    }
    set(&mut config, Some("publisher"), Some("consumer"));
    assert!(super::super::triggers::derive(&config).unwrap().is_some());

    let path = directory.path().join("incoming.json");
    set(&mut config, Some("both"), Some("both"));
    document["endpoint"]["serverName"] = "broker-alias.example".into();
    fs::write(&path, serde_json::to_vec(&document).unwrap()).unwrap();
    assert!(super::super::triggers::derive(&config)
        .err()
        .unwrap()
        .message
        .contains("transactionalTriggers.distinctPublisherUser"));

    set(&mut config, None, None);
    document["endpoint"]["peer"] = "127.0.0.1:4223".into();
    fs::write(path, serde_json::to_vec(&document).unwrap()).unwrap();
    assert!(super::super::triggers::derive(&config).unwrap().is_some());
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[test]
fn incoming_refuses_non_recoverable_subject_before_opening_storage() {
    let (directory, config, mut document) = incoming();
    document["bindings"][0]["principalSubject"] = "input+alias".into();
    fs::write(
        directory.path().join("incoming.json"),
        serde_json::to_vec(&document).unwrap(),
    )
    .unwrap();
    assert!(failure(config.derive())
        .message
        .contains("transactionalTriggers.configuration"));
    assert!(!config.data_directory.exists());
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[test]
fn packaged_preflight_checks_actual_private_disjoint_state_roots_without_opening_storage() {
    use super::super::state::check_protected_roots;
    use latent_protected_files::ProtectedRoot;
    use std::os::unix::fs::{symlink, PermissionsExt};

    let directory = tempfile::tempdir().unwrap();
    let data = directory.path().join("state");
    let checkpoint = directory.path().join("checkpoint");
    for root in [&data, &checkpoint] {
        fs::create_dir(root).unwrap();
        fs::set_permissions(root, fs::Permissions::from_mode(0o700)).unwrap();
    }
    let local_ext4 = ProtectedRoot::open(&data)
        .unwrap()
        .filesystem_type()
        .unwrap()
        == 0xef53;
    assert_eq!(
        check_protected_roots(&data, &checkpoint).is_ok(),
        local_ext4
    );
    assert!(check_protected_roots(&data, &data).is_err());

    let linked = directory.path().join("linked");
    symlink(&checkpoint, &linked).unwrap();
    assert!(check_protected_roots(&data, &linked).is_err());
    fs::set_permissions(&checkpoint, fs::Permissions::from_mode(0o750)).unwrap();
    assert!(check_protected_roots(&data, &checkpoint).is_err());

    assert!(fs::read_dir(&data).unwrap().next().is_none());
    assert!(fs::read_dir(&checkpoint).unwrap().next().is_none());
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
fn write_test_admission_policy(path: &std::path::Path) {
    use std::os::unix::fs::PermissionsExt;

    use latent_artifacts::package::artifact_blob_digest;
    use serde_json::{json, Value};

    // An empty trust set is enough to exercise config derivation without opening
    // the store or authorizing a publisher.
    let publisher = r#"{"formatVersion":1,"scope":"config","generation":1,"validFrom":1,"validUntil":10000,"maxSignatureLifetimeSeconds":2000,"maxProofAgeSeconds":60,"keys":[]}"#;
    let builder = r#"{"formatVersion":1,"scope":"config","generation":1,"validFrom":1,"validUntil":10000,"maxSignatureLifetimeSeconds":2000,"maxProofAgeSeconds":60,"keys":[],"requirements":[]}"#;
    let revocations = |policy: &str, field: &str| {
        let mut snapshot = json!({
            "formatVersion":1,"scope":"config","generation":1,"validFrom":1,"validUntil":10000,
            "policyDigest":artifact_blob_digest(policy.as_bytes()).to_string(),"revokedKeys":[]
        });
        snapshot[field] = json!([]);
        snapshot
    };
    let policy = json!({
        "formatVersion":1,"scope":"config","generation":1,"validFrom":1,"validUntil":10000,
        "tenants":[],"publisher":serde_json::from_str::<Value>(publisher).unwrap(),
        "builder":serde_json::from_str::<Value>(builder).unwrap(),
        "publisherRevocations":revocations(publisher,"revokedPublishers"),
        "builderRevocations":revocations(builder,"revokedBuilders"),
        "sbom":{"formatVersion":1,"embedded":"required","detached":"optional","requireSource":[],"requireLicense":[]}
    });
    fs::write(path, serde_json::to_vec(&policy).unwrap()).unwrap();
    fs::set_permissions(path, fs::Permissions::from_mode(0o600)).unwrap();
}

fn configured() -> (TempDir, NodeConfig) {
    let (directory, mut config) = config();
    config.state = Some(serde_json::from_value(super::super::state::tests::input()).unwrap());
    config.budget_profile = serde_json::from_str(r#"{"mode":"phase4","maximumStateReadBytes":4096,"maximumStateWriteBytes":2048,"maximumEffectCount":2,"maximumOutboundRequests":3}"#).unwrap();
    config.supply_chain = super::super::SupplyChainConfig::Enforced {
        policy_file: directory.path().join("policy.json"),
        clock_lease_seconds: 5,
    };
    config.audit = Some(serde_json::from_str(r#"{"mode":"durable"}"#).unwrap());
    config.capability_policies = Some(serde_json::from_str(r#"{"formatVersion":1}"#).unwrap());
    (directory, config)
}

#[test]
fn phase4_requires_the_state_owner_and_all_current_authority_owners_together() {
    let (_directory, mut config) = configured();
    assert!(super::super::state::derive_optional(&config)
        .unwrap()
        .is_some());
    config.budget_profile = super::super::BudgetConfig::Phase1 {};
    assert!(super::super::state::derive_optional(&config).is_err());
    config.state = None;
    assert!(super::super::state::derive_optional(&config)
        .unwrap()
        .is_none());
    config.budget_profile = serde_json::from_str(r#"{"mode":"phase4","maximumStateReadBytes":0,"maximumStateWriteBytes":0,"maximumEffectCount":0}"#).unwrap();
    assert!(super::super::state::derive_optional(&config).is_err());
    for missing in ["supply", "audit", "policy"] {
        let (_directory, mut config) = configured();
        match missing {
            "supply" => config.supply_chain = super::super::SupplyChainConfig::TrustedLocal,
            "audit" => config.audit = None,
            "policy" => config.capability_policies = None,
            _ => unreachable!(),
        }
        assert!(
            super::super::state::derive_optional(&config).is_err(),
            "{missing}"
        );
    }
}

#[test]
fn explicit_phase4_counters_reach_wire_accounting_without_inventing_immediate_grants() {
    let (_directory, config) = configured();
    let mut budget = super::super::policy::budget(&config, 64 * super::super::MIB as u64);
    config.budget_profile.apply(&mut budget);
    assert_eq!(config.budget_profile.profile(), BudgetProfile::Phase4);
    assert_eq!(
        (
            budget.state_read_bytes,
            budget.state_write_bytes,
            budget.effect_count
        ),
        (4096, 2048, 2)
    );
    // Stateless installations may coexist, while the actual transaction
    // manifest/admission still requires its immediate counters to be zero.
    assert_eq!(budget.outbound_requests, 3);
    let capacity = super::super::validation::validate(&config).unwrap();
    let wire = super::super::runtime::invocation(&config, &capacity).unwrap();
    assert_eq!(
        (
            wire.max_state_read_bytes,
            wire.max_state_write_bytes,
            wire.max_effect_count
        ),
        (4096, 2048, 2)
    );
    assert_eq!(wire.budget_profile, BudgetProfile::Phase4);
    let runtime = super::super::runtime::wasmtime(&config, &capacity).unwrap();
    assert!(runtime.transactional_state);
    assert!(latent_manifest::ManifestValidationProfile::phase4(
        config.budget_profile.profile(),
        latent_core::PHASE4_HOST_ABI_V1,
        &latent_manifest::phase4_host_abi_digest()
    )
    .unwrap()
    .transactional());
}

#[test]
fn omitted_present_null_and_unsupported_phase4_counters_cannot_enable_state() {
    for input in [
        r#"{"mode":"phase4"}"#,
        r#"{"mode":"phase4","maximumStateReadBytes":1,"maximumStateWriteBytes":1}"#,
        r#"{"mode":"phase4","maximumStateReadBytes":1,"maximumStateWriteBytes":1,"maximumEffectCount":null}"#,
        r#"{"mode":"phase4","maximumStateReadBytes":1,"maximumStateWriteBytes":1,"maximumEffects":1}"#,
    ] {
        assert!(serde_json::from_str::<super::super::BudgetConfig>(input).is_err());
    }
    for (name, value) in [
        ("maximumStateReadBytes", 1_073_741_825),
        ("maximumStateWriteBytes", u64::MAX),
        ("maximumEffectCount", 129),
    ] {
        let mut wire = serde_json::json!({"mode":"phase4","maximumStateReadBytes":4096,"maximumStateWriteBytes":2048,"maximumEffectCount":2});
        wire[name] = value.into();
        let budget: super::super::BudgetConfig = serde_json::from_value(wire).unwrap();
        assert!(budget.limits().is_err(), "{name}");
    }
    let mut wire: serde_json::Value = serde_json::from_str(&document()).unwrap();
    wire["state"] = serde_json::Value::Null;
    assert!(input::decode(&serde_json::to_vec(&wire).unwrap()).is_err());
}

#[test]
fn checked_settings_refuse_mixed_state_budget_runtime_and_current_authority_owners() {
    for mismatch in ["budget", "runtime", "state", "authority"] {
        let (_directory, config) = config();
        let mut settings = config.derive().unwrap();
        match mismatch {
            "budget" => settings.budget_profile = BudgetProfile::Phase4,
            "runtime" => settings.wasmtime.transactional_state = true,
            "state" | "authority" => {
                settings.state = Some(
                    super::super::state::derive(
                        &serde_json::from_value(super::super::state::tests::input()).unwrap(),
                        &settings.data_directory,
                    )
                    .unwrap(),
                );
                if mismatch == "authority" {
                    settings.budget_profile = BudgetProfile::Phase4;
                    settings.wasmtime.transactional_state = true;
                    settings.manifest_profile = latent_manifest::ManifestValidationProfile::phase4(
                        BudgetProfile::Phase4,
                        latent_core::PHASE4_HOST_ABI_V1,
                        &latent_manifest::phase4_host_abi_digest(),
                    )
                    .unwrap();
                }
            }
            _ => unreachable!(),
        }
        assert!(settings.check_config().is_err(), "{mismatch}");
        assert!(settings.persist_execution_profile().is_err(), "{mismatch}");
    }
}
