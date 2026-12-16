use super::*;
pub(crate) fn input() -> serde_json::Value {
    let mut owners = owners::tests::input();
    owners["store"]["recovery"]["maximumJobBytes"] = (32 * 1024 * 1024).into();
    owners["store"]["recovery"]["retainedBytes"] = (64 * 1024 * 1024).into();
    serde_json::json!({"formatVersion":2,"configurationEpoch":1,"storeIdentity":"state-test",
        "checkpointRoot":std::env::temp_dir().join("state-checkpoint"),"startupTimeoutMillis":5_000,
        "store":owners["store"],"native":owners["native"],"dispatcher":owners["dispatcher"],
        "tenantQuotas":[tenant::tests::quota("a")],"operations":[{
        "tenant":"a","componentDigest":format!("sha256:{}","a".repeat(64)),
        "publication":format!("publication:sha256:{}","b".repeat(64)),"contract":"test:state/api@1.0.0",
        "function":"save","deployment":"state","binding":"state","companionDigest":format!("sha256:{}","c".repeat(64)),
        "incarnation":1,"resultPolicy":"owner","statePolicies":["state"]}]})
}

pub(in crate::config) fn data() -> PathBuf {
    std::env::temp_dir().join("state-settings")
}
#[test]
fn installed_constraints_preserve_exact_unsigned_incarnation_and_do_not_contain_grants() {
    let mut value = input();
    value["operations"][0]["incarnation"] = u64::MAX.into();
    let config: StateConfig = serde_json::from_value(value).unwrap();
    let settings = derive(&config, &data()).unwrap();
    assert_eq!(settings.operations[0].incarnation, u64::MAX);
    assert!(!settings.create_if_missing);
    assert_eq!(settings.operations[0].policies, ["state"]);
    assert!(serde_json::from_value::<StateConfig>(serde_json::json!([])).is_err());
    assert!(serde_json::from_value::<StateOperationConfig>(serde_json::json!([])).is_err());
}
#[test]
fn unsafe_present_values_duplicate_targets_and_permission_fields_refuse() {
    for (name, value) in [
        ("entity", serde_json::Value::Null),
        ("grant", true.into()),
        ("continuityProven", true.into()),
    ] {
        let mut wire = input();
        wire["operations"][0][name] = value;
        assert!(serde_json::from_value::<StateConfig>(wire).is_err());
    }
    let mut wire = input();
    wire["operations"][0]["incarnation"] = 0.into();
    assert!(derive(&serde_json::from_value(wire).unwrap(), &data()).is_err());
    let mut config: StateConfig = serde_json::from_value(input()).unwrap();
    config.operations.push(config.operations[0].clone());
    assert!(derive(&config, &data()).is_err());
    config.operations.pop();
    config.operations[0].state_policies.push("state".into());
    assert!(derive(&config, &data()).is_err());
}

#[test]
fn native_effect_installation_pins_reject_implicit_grants_null_and_ambiguous_policy_ids() {
    let effect = serde_json::json!({"requirementsDigest":format!("sha256:{}", "d".repeat(64)),
        "providerId":"http","providerIncarnation":"e".repeat(64),"credentialReference":"effect-secret",
        "stagingBinding":"intent-stage","stagingPolicies":["stage"],"dispatchBinding":"intent-dispatch","dispatchPolicies":["dispatch"]});
    let mut wire = input();
    wire["operations"][0]["deferredHttp"] = effect.clone();
    assert!(derive(&serde_json::from_value(wire.clone()).unwrap(), &data()).is_ok());
    for name in ["enabled", "grant", "credential", "continuityProven"] {
        let mut hostile = wire.clone();
        hostile["operations"][0]["deferredHttp"][name] = true.into();
        assert!(serde_json::from_value::<StateConfig>(hostile).is_err());
    }
    let mut absent = input();
    absent["operations"][0]["deferredHttp"] = serde_json::Value::Null;
    assert!(serde_json::from_value::<StateConfig>(absent).is_err());
    wire["operations"][0]["deferredHttp"]["dispatchPolicies"] =
        serde_json::json!(["dispatch", "dispatch"]);
    assert!(derive(&serde_json::from_value(wire).unwrap(), &data()).is_err());
    assert!(serde_json::from_value::<DeferredHttpConfig>(serde_json::json!([])).is_err());
}

#[test]
fn retained_dispatch_needs_its_own_signed_source_and_a_service_only_grant() {
    let mut wire = input();
    wire["operations"][0]["deferredHttp"] = serde_json::json!({
        "requirementsDigest":format!("sha256:{}", "d".repeat(64)),
        "providerId":"http", "providerIncarnation":"e".repeat(64),"credentialReference":"effect-secret",
        "stagingBinding":"intent-stage","stagingPolicies":["stage"],"dispatchBinding":"intent-dispatch",
        "dispatchPolicies":["dispatch"], "dispatchAuthority":{"formatVersion":1,"mode":"signed-service-integration"},
        "retainedDispatch":{
            "publication":format!("publication:sha256:{}", "8".repeat(64)),
            "componentDigest":format!("sha256:{}", "1".repeat(64)),
            "companionDigest":format!("sha256:{}", "2".repeat(64)),
            "requirementsDigest":format!("sha256:{}", "3".repeat(64))
        }
    });
    let config = derive(&serde_json::from_value(wire.clone()).unwrap(), &data()).unwrap();
    let current = &config.operations[0];
    let previous = current.retained_http().unwrap().unwrap();
    assert!(previous.retained_http().unwrap().is_none());
    assert_eq!(current.incarnation, previous.incarnation);
    assert_ne!(current.publication, previous.publication);
    assert_eq!(previous.component.0, format!("sha256:{}", "1".repeat(64)));
    let validate = |input| {
        serde_json::from_value::<StateConfig>(input)
            .is_ok_and(|settings| derive(&settings, &data()).is_ok())
    };
    for name in [
        "publication",
        "componentDigest",
        "companionDigest",
        "requirementsDigest",
    ] {
        let mut changed = wire.clone();
        let original = &wire["operations"][0];
        let value = original
            .get(name)
            .unwrap_or(&original["deferredHttp"][name]);
        changed["operations"][0]["deferredHttp"]["retainedDispatch"][name] = value.clone();
        assert!(!validate(changed));
    }
    let mut swapped = wire.clone();
    swapped["operations"][0]["deferredHttp"]["retainedDispatch"]["dispatchPolicies"] =
        serde_json::json!(["other"]);
    assert!(!validate(swapped));
    let mut missing = wire.clone();
    missing["operations"][0]["deferredHttp"]["retainedDispatch"] = serde_json::Value::Null;
    assert!(!validate(missing));
    wire["operations"][0]["deferredHttp"]
        .as_object_mut()
        .unwrap()
        .remove("dispatchAuthority");
    assert!(!validate(wire));
}

#[test]
fn signed_service_dispatch_selection_is_explicit_closed_and_never_a_guest_http_grant() {
    let effect = serde_json::json!({"requirementsDigest":format!("sha256:{}", "d".repeat(64)),
        "providerId":"http","providerIncarnation":"e".repeat(64),"credentialReference":"effect-secret",
        "stagingBinding":"intent-stage","stagingPolicies":["stage"],"dispatchBinding":"intent-dispatch","dispatchPolicies":["dispatch"]});
    let mut wire = input();
    wire["operations"][0]["deferredHttp"] = effect;
    let old = derive(&serde_json::from_value(wire.clone()).unwrap(), &data()).unwrap();
    assert!(!old.operations[0]
        .deferred_http
        .as_ref()
        .unwrap()
        .service_integration());
    wire["operations"][0]["deferredHttp"]["dispatchAuthority"] =
        serde_json::json!({"formatVersion":1,"mode":"signed-service-integration"});
    let selected = derive(&serde_json::from_value(wire.clone()).unwrap(), &data()).unwrap();
    assert!(selected.operations[0]
        .deferred_http
        .as_ref()
        .unwrap()
        .service_integration());
    assert!(!selected.operations[0]
        .deferred_http
        .as_ref()
        .unwrap()
        .requires_denied_http_import());
    let mut denied = wire.clone();
    denied["operations"][0]["deferredHttp"]["dispatchAuthority"]["mode"] =
        serde_json::json!("signed-service-integration-deny-guest-http");
    let selected = derive(&serde_json::from_value(denied).unwrap(), &data()).unwrap();
    let http = selected.operations[0].deferred_http.as_ref().unwrap();
    assert!(http.service_integration() && http.requires_denied_http_import());
    for hostile in [
        serde_json::Value::Null,
        serde_json::json!([]),
        serde_json::json!({"formatVersion":1,"mode":"signed-service-integration","grant":true}),
        serde_json::json!({"formatVersion":1}),
        serde_json::json!({"mode":"signed-service-integration"}),
    ] {
        let mut value = wire.clone();
        value["operations"][0]["deferredHttp"]["dispatchAuthority"] = hostile;
        assert!(serde_json::from_value::<StateConfig>(value).is_err());
    }
    for hostile in [
        serde_json::json!({"formatVersion":2,"mode":"signed-service-integration"}),
        serde_json::json!({"formatVersion":1,"mode":"original-caller"}),
    ] {
        let mut value = wire.clone();
        value["operations"][0]["deferredHttp"]["dispatchAuthority"] = hostile;
        assert!(derive(&serde_json::from_value(value).unwrap(), &data()).is_err());
    }
}

#[test]
fn persisted_owner_identity_and_finite_limits_cannot_be_omitted_or_downgraded() {
    for name in [
        "storeIdentity",
        "checkpointRoot",
        "startupTimeoutMillis",
        "store",
        "native",
        "dispatcher",
    ] {
        let mut value = input();
        value.as_object_mut().unwrap().remove(name);
        assert!(
            serde_json::from_value::<StateConfig>(value).is_err(),
            "{name}"
        );
    }
    for name in [
        "clockCheckpoint",
        "continuityProven",
        "restoreApproved",
        "startPaused",
    ] {
        let mut value = input();
        value[name] = true.into();
        assert!(
            serde_json::from_value::<StateConfig>(value).is_err(),
            "{name}"
        );
    }
    for version in [0, 1, 3] {
        let mut value = input();
        value["formatVersion"] = version.into();
        assert!(derive(&serde_json::from_value(value).unwrap(), &data()).is_err());
    }
}

#[test]
fn result_delegation_is_an_exact_subject_pair_and_fixed_selector() {
    let mut wire = input();
    let good = serde_json::json!({"selector":"support","owner":"alice","delegate":"bob"});
    wire["operations"][0]["resultDelegation"] = good.clone();
    let valid = |value| {
        serde_json::from_value::<StateConfig>(value)
            .ok()
            .is_some_and(|cfg| derive(&cfg, &data()).is_ok())
    };
    assert!(valid(wire.clone()));
    for bad in [
        serde_json::Value::Null,
        serde_json::json!({"owner":"alice","delegate":"bob"}),
        serde_json::json!({"owner":"alice","delegate":"bob","selector":"support","grant":true}),
    ] {
        wire["operations"][0]["resultDelegation"] = bad;
        assert!(!valid(wire.clone()));
    }
    for (name, value) in [("delegate", "alice"), ("owner", ""), ("selector", "\n")] {
        let mut bad = good.clone();
        bad[name] = value.into();
        wire["operations"][0]["resultDelegation"] = bad;
        assert!(!valid(wire.clone()));
    }
}

#[test]
fn response_retention_defaults_to_a_day_and_rejects_out_of_range_or_null_values() {
    let mut wire = input();
    let default = derive(&serde_json::from_value(wire.clone()).unwrap(), &data()).unwrap();
    assert_eq!(default.result_retention_millis, 86_400_000);
    for duration in [60_000u64, 86_400_000] {
        wire["resultRetentionMillis"] = duration.into();
        let config = serde_json::from_value(wire.clone()).unwrap();
        assert_eq!(
            derive(&config, &data()).unwrap().result_retention_millis,
            duration
        );
    }
    for duration in [0u64, 59_999, 86_400_001, u64::MAX] {
        wire["resultRetentionMillis"] = duration.into();
        let config = serde_json::from_value(wire.clone()).unwrap();
        assert!(derive(&config, &data()).is_err());
    }
    wire["resultRetentionMillis"] = serde_json::Value::Null;
    assert!(serde_json::from_value::<StateConfig>(wire).is_err());
}

#[test]
fn checkpoint_paths_and_original_startup_duration_remain_bounded_and_separate() {
    for path in [
        PathBuf::from("relative"),
        data(),
        data().join("state"),
        data().join("state/subdir"),
        data().join("state/../checkpoint"),
    ] {
        let mut value: StateConfig = serde_json::from_value(input()).unwrap();
        value.checkpoint_root = path;
        assert!(derive(&value, &data()).is_err());
    }
    for duration in [0, 1, 999, 60_001, u64::MAX] {
        let mut value: StateConfig = serde_json::from_value(input()).unwrap();
        value.startup_timeout_millis = duration;
        assert!(derive(&value, &data()).is_err());
    }
    for duration in [1_000, 60_000] {
        let mut value: StateConfig = serde_json::from_value(input()).unwrap();
        value.startup_timeout_millis = duration;
        assert!(derive(&value, &data()).is_ok());
    }
    let value: StateConfig = serde_json::from_value(input()).unwrap();
    let settings = derive(&value, &data()).unwrap();
    assert_eq!(settings.store.root, data().join("state"));
    assert_eq!(settings.startup_timeout, Duration::from_secs(5));
    assert!(settings.dispatcher.start_paused);
    assert!(!settings.dispatcher.start_in_restore_review);
}

#[test]
fn deferred_event_requires_explicit_signed_authority_and_unambiguous_pins() {
    let event = serde_json::json!({"requirementsDigest":format!("sha256:{}", "d".repeat(64)),
        "providerId":"events","providerIncarnation":"e".repeat(64),"credentialReference":"event-secret",
        "stagingBinding":"intent-stage","stagingPolicies":["stage"],"dispatchBinding":"intent-dispatch",
        "dispatchPolicies":["dispatch"],"dispatchAuthority":{"formatVersion":1,"mode":"signed-service-integration"}});
    let mut wire = input();
    wire["operations"][0]["deferredEvent"] = event;
    assert!(derive(&serde_json::from_value(wire.clone()).unwrap(), &data()).is_ok());
    for bad in [
        serde_json::Value::Null,
        serde_json::json!({"formatVersion":1,"mode":"original-caller"}),
        serde_json::json!({"formatVersion":1,"mode":"signed-service-integration","grant":true}),
    ] {
        let mut changed = wire.clone();
        changed["operations"][0]["deferredEvent"]["dispatchAuthority"] = bad;
        if let Ok(config) = serde_json::from_value::<StateConfig>(changed) {
            assert!(derive(&config, &data()).is_err());
        }
    }
    let mut duplicate = wire.clone();
    duplicate["operations"][0]["deferredEvent"]["dispatchPolicies"] =
        serde_json::json!(["dispatch", "dispatch"]);
    assert!(derive(&serde_json::from_value(duplicate).unwrap(), &data()).is_err());
    let mut omitted = wire.clone();
    omitted["operations"][0]["deferredEvent"]
        .as_object_mut()
        .unwrap()
        .remove("dispatchAuthority");
    assert!(serde_json::from_value::<StateConfig>(omitted).is_err());
    wire["operations"][0]["deferredEvent"] = serde_json::Value::Null;
    assert!(serde_json::from_value::<StateConfig>(wire).is_err());
}

mod combined_effects;
