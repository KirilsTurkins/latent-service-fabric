//! HTTP and event pins coexist, but neither family's validation is optional.
use super::{data, input};
use crate::config::state::{derive, StateConfig};

fn combined() -> serde_json::Value {
    let mut wire = input();
    for (field, family, digest, incarnation) in [
        ("deferredHttp", "http", "d", "e"),
        ("deferredEvent", "event", "f", "a"),
    ] {
        wire["operations"][0][field] = serde_json::json!({
            "requirementsDigest": format!("sha256:{}", digest.repeat(64)),
            "providerId": format!("{family}-provider"),
            "providerIncarnation": incarnation.repeat(64),
            "credentialReference": format!("{family}-secret"),
            "stagingBinding": format!("{family}-stage"),
            "stagingPolicies": [format!("{family}-stage-policy")],
            "dispatchBinding": format!("{family}-dispatch"),
            "dispatchPolicies": [format!("{family}-dispatch-policy")],
            "dispatchAuthority": {"formatVersion": 1, "mode": "signed-service-integration"}
        });
    }
    wire
}

#[test]
fn combined_effects_preserve_independent_installation_pins() {
    let config: StateConfig = serde_json::from_value(combined()).unwrap();
    let settings = derive(&config, &data()).unwrap();
    assert_eq!(settings.operations.len(), 1);
    let operation = &settings.operations[0];
    let http = operation.deferred_http.as_ref().unwrap();
    let event = operation.deferred_event.as_ref().unwrap();
    assert_eq!(
        http.requirements_digest,
        format!("sha256:{}", "d".repeat(64))
    );
    assert_eq!(
        event.requirements_digest,
        format!("sha256:{}", "f".repeat(64))
    );
    assert_eq!(http.provider_incarnation, "e".repeat(64));
    assert_eq!(event.provider_incarnation, "a".repeat(64));
    assert_eq!(http.provider_id, "http-provider");
    assert_eq!(event.provider_id, "event-provider");
    assert_eq!(http.credential_reference, "http-secret");
    assert_eq!(event.credential_reference, "event-secret");
    assert_eq!(http.staging_binding, "http-stage");
    assert_eq!(event.staging_binding, "event-stage");
    assert_eq!(http.staging_policies, ["http-stage-policy"]);
    assert_eq!(event.staging_policies, ["event-stage-policy"]);
    assert_eq!(http.dispatch_binding, "http-dispatch");
    assert_eq!(event.dispatch_binding, "event-dispatch");
    assert_eq!(http.dispatch_policies, ["http-dispatch-policy"]);
    assert_eq!(event.dispatch_policies, ["event-dispatch-policy"]);
    assert!(http.service_integration());
    assert_eq!(event.dispatch_authority.mode, "signed-service-integration");
    assert_eq!(event.dispatch_authority.format_version, 1);
    assert_eq!(operation.policies, ["state"]);
}

#[test]
fn valid_companion_effect_cannot_mask_an_invalid_family() {
    for family in ["deferredHttp", "deferredEvent"] {
        for (field, invalid) in [
            ("requirementsDigest", serde_json::json!("not-a-digest")),
            ("requirementsDigest", serde_json::json!("sha256:invalid")),
            (
                "providerIncarnation",
                serde_json::json!("not-an-incarnation"),
            ),
            ("providerIncarnation", serde_json::json!("invalid")),
            ("providerId", serde_json::json!("")),
            ("credentialReference", serde_json::json!("")),
            ("stagingBinding", serde_json::json!("")),
            ("dispatchBinding", serde_json::json!("")),
            ("stagingPolicies", serde_json::json!([])),
            ("dispatchPolicies", serde_json::json!([])),
            ("stagingPolicies", serde_json::json!(["stage", "stage"])),
            (
                "dispatchPolicies",
                serde_json::json!(["duplicate", "duplicate"]),
            ),
            (
                "dispatchAuthority",
                serde_json::json!({"formatVersion": 1, "mode": "original-caller"}),
            ),
            (
                "dispatchAuthority",
                serde_json::json!({"formatVersion": 2, "mode": "signed-service-integration"}),
            ),
        ] {
            let mut wire = combined();
            wire["operations"][0][family][field] = invalid;
            let config: StateConfig = serde_json::from_value(wire).unwrap();
            assert!(derive(&config, &data()).is_err(), "{family}.{field}");
        }
        let mut wire = combined();
        wire["operations"][0][family] = serde_json::Value::Null;
        assert!(serde_json::from_value::<StateConfig>(wire).is_err());
    }
    let mut wire = combined();
    wire["operations"][0]["deferredEvent"]
        .as_object_mut()
        .unwrap()
        .remove("dispatchAuthority");
    assert!(serde_json::from_value::<StateConfig>(wire).is_err());
}
