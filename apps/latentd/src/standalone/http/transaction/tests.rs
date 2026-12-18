use super::*;
use latent_activation::ActivationSuccess;
use latent_core::{BudgetConsumption, Metadata};

fn success(size: usize) -> ActivationOutcome {
    ActivationOutcome::Succeeded(ActivationSuccess {
        output: (vec![b' '; size]).into(),
        output_media_type: http::VALUE_MEDIA_TYPE.into(),
        consumption: BudgetConsumption::default(),
        committed_state_version: None,
        effect_ids: vec![],
        metadata: Metadata::new(),
    })
}

#[test]
fn promised_http_result_rejects_unrepresentable_body_media_and_headers() {
    let validator = HttpResultValidator;
    assert!(validator.validate(&success(RESULT_BYTES)).is_ok());
    let mut hosted = success(2);
    let ActivationOutcome::Succeeded(value) = &mut hosted else {
        unreachable!()
    };
    value.metadata.insert("cell-id".into(), "cell-1".into());
    value
        .metadata
        .insert("cell-disposition".into(), "released".into());
    assert!(validator.validate(&hosted).is_ok());
    assert!(validator.validate(&success(RESULT_BYTES + 1)).is_err());
    let mut outcome = success(2);
    let ActivationOutcome::Succeeded(value) = &mut outcome else {
        unreachable!()
    };
    value.output_media_type = "text/html".into();
    assert!(validator.validate(&outcome).is_err());
    for name in ["set-cookie", "csrf-token", "authorization", "cache-control"] {
        let mut outcome = success(2);
        let ActivationOutcome::Succeeded(value) = &mut outcome else {
            unreachable!()
        };
        value.metadata.insert(name.into(), "private".into());
        assert!(validator.validate(&outcome).is_err());
    }
}

#[test]
fn http_commit_and_recovery_accept_deferred_guest_cleanup_metadata() {
    let mut outcome = success(2);
    let ActivationOutcome::Succeeded(value) = &mut outcome else {
        unreachable!()
    };
    value.metadata.insert("cell-id".into(), "cell-1".into());
    value.metadata.insert(
        "cell-disposition".into(),
        DEFERRED_GUEST_CLEANUP_DISPOSITION.into(),
    );
    let retained = i::Success {
        payload: value.output.as_ref().to_vec().into(),
        media_type: value.output_media_type.clone(),
        metadata: value.metadata.clone().into_iter().collect(),
        ..Default::default()
    };
    assert!(HttpResultValidator.validate(&outcome).is_ok());

    let (status, body) = project(
        t::LookupCommandResponse {
            command: Some(t::CommandInspection {
                command_id: "c".repeat(64),
                attempt_id: "1".into(),
                outcome: t::CommandOutcome::Committed as i32,
                retained_result: Some(t::command_inspection::RetainedResult::Success(retained)),
                ..Default::default()
            }),
        }
        .into(),
    )
    .unwrap();
    assert_eq!(status, 200);
    assert_eq!(
        body.result.as_ref().unwrap().body_base64,
        STANDARD.encode(b"  ")
    );
    assert!(!serde_json::to_string(&body)
        .unwrap()
        .contains(DEFERRED_GUEST_CLEANUP_DISPOSITION));
}

#[test]
fn durable_receipt_status_is_independent_of_application_body_availability() {
    for (outcome, status, disposition) in [
        (t::CommandOutcome::Committed, 200, "committed"),
        (t::CommandOutcome::Rejected, 422, "rejected"),
        (t::CommandOutcome::Aborted, 409, "aborted"),
        (
            t::CommandOutcome::RecoveryRequired,
            503,
            "recovery-required",
        ),
    ] {
        let (actual, body) = project(
            t::LookupCommandResponse {
                command: Some(t::CommandInspection {
                    command_id: "c".repeat(64),
                    attempt_id: "1".into(),
                    outcome: outcome as i32,
                    ..Default::default()
                }),
            }
            .into(),
        )
        .unwrap();
        assert_eq!(
            (actual, body.disposition, body.representation),
            (status, disposition, "receipt-only")
        );
        assert!(body.result.is_none());
    }
}

#[test]
fn query_platform_failures_have_bounded_http_statuses_without_error_details() {
    for (code, expected) in [
        ("unauthenticated", 401),
        ("permission-denied", 403),
        ("invalid-argument", 400),
        ("not-found", 404),
        ("state-conflict", 409),
        ("deadline-exceeded", 504),
        ("guest-trap", 502),
        ("future-unknown-error", 503),
    ] {
        let response = t::QueryResponse {
            view: Some(t::ViewIdentity {
                version: b"stale-view".to_vec(),
                ..Default::default()
            }),
            invocation: Some(i::InvokeResponse {
                result: Some(i::invoke_response::Result::PlatformFailure(
                    i::PlatformError {
                        code: code.into(),
                        message: "private detail".into(),
                        ..Default::default()
                    },
                )),
                ..Default::default()
            }),
            ..Default::default()
        };
        let (status, body) = project(response.into()).unwrap();
        assert_eq!(status, expected);
        let encoded = serde_json::to_string(&body).unwrap();
        assert!(!encoded.contains("private detail"));
        assert!(body.result.is_none());
        assert!(body.state_view.is_none());
    }
}

#[test]
fn query_without_invocation_does_not_advertise_a_view() {
    let response = t::QueryResponse {
        view: Some(t::ViewIdentity {
            version: b"stale-view".to_vec(),
            ..Default::default()
        }),
        invocation: None,
        ..Default::default()
    };
    let (status, body) = project(response.into()).unwrap();
    assert_eq!(status, 503);
    assert!(body.state_view.is_none());
    assert!(body.result.is_none());
}

#[test]
fn effect_lookup_exposes_only_bounded_delivery_state() {
    let response = t::GetEffectResponse {
        effect: Some(t::EffectReceipt {
            effect_id: "a".repeat(64),
            disposition: t::EffectDisposition::UncertainAfterDispatch as i32,
            dispatch_attempt: 2,
            provider_receipt: Some("private-provider-receipt".into()),
            failure_code: Some("private-failure".into()),
            ..Default::default()
        }),
    };
    let (status, body) = project(response.into()).unwrap();
    assert_eq!(
        (status, body.disposition, body.representation),
        (200, "effect", "effect-status")
    );
    let encoded = serde_json::to_string(&body).unwrap();
    assert!(encoded.contains("uncertain"));
    assert!(!encoded.contains("private-provider-receipt"));
    assert!(!encoded.contains("private-failure"));
    let invalid = t::GetEffectResponse {
        effect: Some(t::EffectReceipt {
            effect_id: "a".repeat(64),
            disposition: 999,
            ..Default::default()
        }),
    };
    assert!(project(invalid.into()).is_err());
}

#[test]
fn platform_failure_does_not_override_a_committed_command_disposition() {
    let response = t::InvokeCommandResponse {
        command: Some(t::CommandInspection {
            outcome: t::CommandOutcome::Committed as i32,
            ..Default::default()
        }),
        invocation: Some(i::InvokeResponse {
            result: Some(i::invoke_response::Result::PlatformFailure(
                i::PlatformError {
                    code: "permission-denied".into(),
                    ..Default::default()
                },
            )),
            ..Default::default()
        }),
        ..Default::default()
    };
    let (status, body) = project(response.into()).unwrap();
    assert_eq!((status, body.disposition), (200, "committed"));
}

#[test]
fn command_without_durable_disposition_cannot_return_application_success() {
    let response = t::InvokeCommandResponse {
        command: None,
        invocation: Some(i::InvokeResponse {
            result: Some(i::invoke_response::Result::Success(i::Success::default())),
            ..Default::default()
        }),
        ..Default::default()
    };
    let (status, body) = project(response.into()).unwrap();
    assert_eq!((status, body.disposition), (503, "recovery-required"));
    assert!(body.result.is_none());
    assert!(body.command_id.is_none());
}
