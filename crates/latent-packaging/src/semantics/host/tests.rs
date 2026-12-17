use super::*;
use crate::semantics::compare::Comparison;
use latent_core::PHASE3_HOST_ABI_V3;

const STREAMING: &str = "latent:http/streaming@0.3.0";

#[test]
fn native_runtime_recognition_matches_exact_v6_wit_without_changing_current_installation() {
    let name = "latent:runtime-native/threads@0.1.0";
    assert!(latent_core::PHASE3_HOST_ABI_CURRENT
        .interface(name)
        .is_none());
    assert_eq!(
        latent_core::PHASE3_HOST_ABI_V6
            .interface(name)
            .unwrap()
            .binding,
        latent_core::HostInterfaceBinding::Provider
    );
    let native = latent_core::PHASE3_HOST_ABI_V6.interface(name).unwrap().wit;
    let activation = latent_core::PHASE3_HOST_ABI_CURRENT
        .interface("latent:runtime/activation@0.1.0")
        .unwrap()
        .wit;
    for (text, accepted) in [
        (native.to_owned(), true),
        (native.replace("start: func", "start: async func"), false),
        (
            native.replace("continuation: token", "continuation: u64"),
            false,
        ),
    ] {
        let mut resolve = Resolve::default();
        resolve.push_source("activation.wit", activation).unwrap();
        resolve.push_source("native.wit", &text).unwrap();
        let id = resolve
            .interfaces
            .iter()
            .find_map(|(id, _)| (resolve.id_of(id).as_deref() == Some(name)).then_some(id))
            .unwrap();
        assert_eq!(
            validate(
                &resolve,
                &BTreeMap::from([(name.into(), id)]),
                SemanticLimits::default()
            )
            .is_ok(),
            accepted
        );
    }
    assert!(specification("latent:runtime-native/threads@0.2.0").is_none());
}

#[test]
fn blob_v2_rejects_resource_ownership_and_async_substitutions() {
    let name = "latent:blob/blob@0.2.0";
    let wit = latent_core::PHASE3_HOST_ABI_CURRENT
        .interface(name)
        .unwrap()
        .wit;
    let (resolve, imports) = source(wit);
    validate(&resolve, &imports, SemanticLimits::default()).unwrap();
    for altered in [
        wit.replace("value: borrow<chunk>", "value: chunk"),
        wit.replace("read: async func", "read: func"),
        wit.replace("result<chunk, blob-error>", "result<u64, blob-error>"),
    ] {
        assert_ne!(altered, wit);
        let (resolve, imports) = source(&altered);
        assert!(validate(&resolve, &imports, SemanticLimits::default()).is_err());
    }
    let mut application = Comparison::new(&resolve, &resolve, SemanticLimits::default());
    assert!(application.interface(imports[name], imports[name]).is_err());
}
fn source(text: &str) -> (Resolve, BTreeMap<String, InterfaceId>) {
    let mut resolve = Resolve::default();
    resolve.push_source("fixture.wit", text).unwrap();
    let imports = resolve
        .interfaces
        .iter()
        .map(|(id, _)| (resolve.id_of(id).unwrap(), id))
        .collect();
    (resolve, imports)
}
#[test]
fn buffered_and_streaming_package_versions_coexist_without_aliasing() {
    let mut resolve = Resolve::default();
    for name in ["latent:http/client@0.2.0", STREAMING] {
        resolve
            .push_source(name, PHASE3_HOST_ABI_V3.interface(name).unwrap().wit)
            .unwrap();
    }
    let imports = resolve
        .interfaces
        .iter()
        .map(|(id, _)| (resolve.id_of(id).unwrap(), id))
        .collect();
    validate(&resolve, &imports, SemanticLimits::default()).unwrap();
}
#[test]
fn exact_resource_identity_ownership_and_async_shapes_are_required() {
    let trusted = PHASE3_HOST_ABI_V3.interface(STREAMING).unwrap().wit;
    for altered in [
        trusted.replace("target: borrow<upload>", "target: borrow<body>"),
        trusted.replace("target: borrow<upload>", "target: upload"),
        trusted.replace("read: async func", "read: func"),
        trusted.replace(
            "result<option<chunk>, http-error>",
            "result<option<stream<u8>>, http-error>",
        ),
    ] {
        assert_ne!(altered, trusted);
        let (resolve, imports) = source(&altered);
        assert!(validate(&resolve, &imports, SemanticLimits::default()).is_err());
    }
}
#[test]
fn resource_permission_is_not_a_general_application_value_profile() {
    let (resolve, imports) = source(PHASE3_HOST_ABI_V3.interface(STREAMING).unwrap().wit);
    validate(&resolve, &imports, SemanticLimits::default()).unwrap();
    let id = imports[STREAMING];
    let mut application = Comparison::new(&resolve, &resolve, SemanticLimits::default());
    assert!(application.interface(id, id).is_err());
}

fn transaction_sources(state: &str, intents: &str) -> (Resolve, BTreeMap<String, InterfaceId>) {
    let mut resolve = Resolve::default();
    resolve.push_source("state.wit", state).unwrap();
    resolve.push_source("intents.wit", intents).unwrap();
    let imports = resolve
        .interfaces
        .iter()
        .map(|(id, _)| (resolve.id_of(id).unwrap(), id))
        .collect();
    (resolve, imports)
}

#[test]
fn phase4_state_and_intents_require_exact_shared_resource_ownership_and_async_shapes() {
    let state = PHASE4_HOST_ABI_V1
        .interface("latent:state/key-value@0.2.0")
        .unwrap()
        .wit;
    let intents = PHASE4_HOST_ABI_V1
        .interface("latent:intents/staging@0.1.0")
        .unwrap()
        .wit;
    let (resolve, imports) = transaction_sources(state, intents);
    validate(&resolve, &imports, SemanticLimits::default()).unwrap();
    // The staging import alone still resolves its nominal state dependency.
    validate(
        &resolve,
        &BTreeMap::from([(
            "latent:intents/staging@0.1.0".into(),
            imports["latent:intents/staging@0.1.0"],
        )]),
        SemanticLimits::default(),
    )
    .unwrap();
    for changed in [
        intents.replace(
            "transaction: borrow<transaction>",
            "transaction: transaction",
        ),
        intents.replace("stage: async func", "stage: func"),
    ] {
        assert_ne!(changed, intents);
        let (resolve, imports) = transaction_sources(state, &changed);
        assert!(validate(&resolve, &imports, SemanticLimits::default()).is_err());
    }
    let changed = state.replace("get: async func", "get: func");
    assert_ne!(changed, state);
    let (resolve, imports) = transaction_sources(&changed, intents);
    assert!(validate(&resolve, &imports, SemanticLimits::default()).is_err());
}

#[test]
fn phase4_resources_are_never_accepted_as_application_export_authority() {
    let state = PHASE4_HOST_ABI_V1
        .interface("latent:state/key-value@0.2.0")
        .unwrap()
        .wit;
    let intents = PHASE4_HOST_ABI_V1
        .interface("latent:intents/staging@0.1.0")
        .unwrap()
        .wit;
    let (resolve, imports) = transaction_sources(state, intents);
    let mut application = Comparison::new(&resolve, &resolve, SemanticLimits::default());
    let interface = imports["latent:state/key-value@0.2.0"];
    assert!(application.interface(interface, interface).is_err());
}

#[test]
fn result_retention_uses_the_original_borrowed_command_resource() {
    let contract = latent_core::transaction_contract::RESULT_PAYLOAD_RETENTION;
    let state = PHASE4_HOST_ABI_V1
        .interface("latent:state/key-value@0.2.0")
        .unwrap()
        .wit;
    let original = latent_core::PHASE4_RESULT_PAYLOAD_ABI
        .interface(contract)
        .unwrap()
        .wit;
    for (source, accepted) in [
        (original.to_owned(), true),
        (
            original.replace("retain-result: async func", "retain-result: func"),
            false,
        ),
        (
            original.replace(
                "{transaction, state-error}",
                "{query-view as transaction, state-error}",
            ),
            false,
        ),
    ] {
        let (resolve, imports) = transaction_sources(state, &source);
        assert_eq!(
            validate(
                &resolve,
                &BTreeMap::from([(contract.into(), imports[contract])]),
                SemanticLimits::default(),
            )
            .is_ok(),
            accepted,
        );
    }
}

#[test]
fn phase_semantics_bind_original_resource_owners_and_exact_versioned_extension() {
    let cap = "latent:http/phase-timing@0.4.0";
    let original = latent_core::PHASE3_HOST_ABI_V3
        .interface(STREAMING)
        .unwrap()
        .wit;
    let selected = latent_core::PHASE3_HOST_ABI_V7.interface(cap).unwrap().wit;
    let local_owner = selected
        .replace(
            "{request, upload, body, chunk, header, http-error}",
            "{request, body, chunk, header, http-error}",
        )
        .replace(
            "    record response {",
            "    resource upload;\n    record response {",
        );
    assert_ne!(local_owner, selected);
    for (source, accepted) in [
        (selected.to_owned(), true),
        (local_owner, false),
        (selected.replace("option<u32>", "option<u64>"), false),
        (
            selected.replace(
                "reason-phrase: option<list<u8>>",
                "reason-phrase: option<string>",
            ),
            false,
        ),
        (selected.replace("open: async func", "open: func"), false),
    ] {
        let mut resolve = Resolve::default();
        resolve.push_source("original.wit", original).unwrap();
        resolve.push_source("phase.wit", &source).unwrap();
        let id = resolve
            .interfaces
            .iter()
            .find_map(|(id, _)| (resolve.id_of(id).as_deref() == Some(cap)).then_some(id))
            .unwrap();
        assert_eq!(
            validate(
                &resolve,
                &BTreeMap::from([(cap.into(), id)]),
                SemanticLimits::default()
            )
            .is_ok(),
            accepted
        );
    }
    assert!(specification("latent:http/phase-timing@0.3.0").is_none());
    assert!(latent_core::PHASE3_HOST_ABI_CURRENT
        .interface(cap)
        .is_none());
}

#[test]
fn phase_nominal_owner_requires_all_exact_types_no_calls_and_the_selected_phase() {
    let old = latent_core::PHASE3_HOST_ABI_V3
        .interface(STREAMING)
        .unwrap()
        .wit;
    let phase = "latent:http/phase-timing@0.4.0";
    let selected = latent_core::PHASE3_HOST_ABI_V7
        .interface(phase)
        .unwrap()
        .wit;
    let nominal: String = old
        .lines()
        .filter(|line| !line.contains(": async func"))
        .map(|line| format!("{line}\n"))
        .collect();
    let check = |old: &str, phase_source: Option<&str>, limits| {
        let mut resolve = Resolve::default();
        if resolve.push_source("old.wit", old).is_err() {
            return false;
        }
        if let Some(source) = phase_source {
            if resolve.push_source("phase.wit", source).is_err() {
                return false;
            }
        }
        let imports = resolve
            .interfaces
            .iter()
            .filter_map(|(id, _)| {
                let name = resolve.id_of(id)?;
                (name == STREAMING || name == phase).then_some((name, id))
            })
            .collect();
        validate(&resolve, &imports, limits).is_ok()
    };
    assert!(check(old, None, SemanticLimits::default()));
    assert!(check(old, Some(selected), SemanticLimits::default()));
    assert!(check(&nominal, Some(selected), SemanticLimits::default()));
    assert!(!check(&nominal, None, SemanticLimits::default()));
    for changed in [
        nominal.replace("resource upload;", "resource upload; hidden: async func();"),
        nominal.replace("option<u64>", "option<u32>"),
        nominal.replace("resource chunk;", "resource chunk; type foreign = u32;"),
        nominal.replace("resource body;", "type body = u32;"),
        nominal.replace("record response {", "record renamed-response {"),
    ] {
        assert!(!check(&changed, Some(selected), SemanticLimits::default()));
    }
    let changed_phase = selected.replace(
        "reason-phrase: option<list<u8>>",
        "reason-phrase: option<string>",
    );
    assert!(!check(
        &nominal,
        Some(&changed_phase),
        SemanticLimits::default()
    ));
    let mut exhausted = SemanticLimits::default();
    exhausted.max_type_nodes = 1;
    assert!(!check(&nominal, Some(selected), exhausted));
    assert!(latent_core::PHASE3_HOST_ABI_CURRENT
        .interface(phase)
        .is_none());
}

#[test]
fn phase_component_nominal_pruning_rejects_missing_or_changed_owned_types() {
    let old = latent_core::PHASE3_HOST_ABI_V3
        .interface(STREAMING)
        .unwrap()
        .wit;
    let phase = "latent:http/phase-timing@0.4.0";
    let selected = latent_core::PHASE3_HOST_ABI_V7
        .interface(phase)
        .unwrap()
        .wit;
    let nominal: String = old
        .lines()
        .filter(|line| !line.contains(": async func"))
        .map(|line| format!("{line}\n"))
        .collect();
    let (before, response) = nominal.split_once("    record response {\n").unwrap();
    let (_, after) = response.split_once("    }\n").unwrap();
    let pruned = format!("{before}{after}");
    let check = |source: &str, phase_source: Option<&str>, limits| {
        let mut resolve = Resolve::default();
        if resolve.push_source("old.wit", source).is_err() {
            return false;
        }
        if let Some(source) = phase_source {
            if resolve.push_source("phase.wit", source).is_err() {
                return false;
            }
        }
        let imports = resolve
            .interfaces
            .iter()
            .filter_map(|(id, _)| {
                let name = resolve.id_of(id)?;
                (name == STREAMING || name == phase).then_some((name, id))
            })
            .collect();
        validate(&resolve, &imports, limits).is_ok()
    };
    assert!(check(&pruned, Some(selected), SemanticLimits::default()));
    assert!(!check(&pruned, None, SemanticLimits::default()));
    for changed in [
        pruned.replace("option<u64>", "option<u32>"),
        pruned.replace("resource chunk;", "resource chunk; type extra = u32;"),
        pruned.replace("resource body;", "type body = u32;"),
        pruned.replace("resource upload;", "resource upload; hidden: async func();"),
        pruned.replace("resource chunk;", ""),
        nominal.replace("status: u16", "status: u32"),
    ] {
        assert!(!check(&changed, Some(selected), SemanticLimits::default()));
    }
    assert!(!check(
        &pruned,
        Some(&selected.replace("option<u32>", "option<u64>")),
        SemanticLimits::default()
    ));
    let limits = SemanticLimits {
        max_type_nodes: 1,
        ..SemanticLimits::default()
    };
    assert!(!check(&pruned, Some(selected), limits));
}

#[test]
fn companion_requires_exact_original_authority_flag_order_and_affine_handles() {
    let old = "latent:network/streams@0.1.0";
    let name = "latent:network-nonblocking/streams@0.2.0";
    let v1 = specification(old).unwrap().wit;
    let v2 = specification(name).unwrap().wit;
    assert!(latent_core::PHASE3_HOST_ABI_V7.interface(name).is_none());
    for (edited, original, accepted) in [
        (v2.to_owned(), true, true),
        (v2.to_owned(), false, false),
        (
            v2.replace(
                "readable,\n        writable,",
                "writable,\n        readable,",
            ),
            true,
            false,
        ),
        (
            v2.replace(
                "finish-connect: async func(attempt: connect-attempt)",
                "finish-connect: async func(attempt: borrow<connect-attempt>)",
            ),
            true,
            false,
        ),
        (
            v2.replace(
                "connecting(borrow<connect-attempt>)",
                "connecting(connect-attempt)",
            ),
            true,
            false,
        ),
    ] {
        let mut resolve = Resolve::default();
        resolve.push_source("network.wit", v1).unwrap();
        resolve.push_source("nonblocking.wit", &edited).unwrap();
        let imports = resolve
            .interfaces
            .iter()
            .filter_map(|(id, _)| {
                let identity = resolve.id_of(id)?;
                (identity == name || (original && identity == old)).then_some((identity, id))
            })
            .collect();
        let result = validate(&resolve, &imports, SemanticLimits::default());
        assert_eq!(result.is_ok(), accepted, "{result:?}");
    }
}
