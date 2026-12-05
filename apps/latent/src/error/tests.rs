use super::*;
use latent_core::ErrorDetail;

#[test]
fn typed_memory_and_fuel_details_survive_cli_redaction_without_private_cell_or_reason() {
    for (kind, dimension, opposite) in [
        ("activation.memory-exhausted", "memory-bytes", "cpu-fuel"),
        ("activation.fuel-exhausted", "cpu-fuel", "memory-bytes"),
    ] {
        let detail = |value: &str| ErrorDetail {
            kind: kind.into(),
            fields: [
                ("dimension".into(), value.into()),
                ("cell_id".into(), "private-cell-identity".into()),
                ("reason".into(), "/private/backend/path".into()),
            ]
            .into(),
        };
        let error = |value| PlatformError {
            code: PlatformErrorCode::ResourceExhausted,
            message: "private backend allocation text".into(),
            retryable: false,
            details: vec![detail(value)],
        };
        let public = platform_value(&error(dimension));
        assert_eq!(public["code"], "resource-exhausted");
        assert_eq!(public["retryable"], false);
        assert_eq!(
            public["details"],
            json!([{"kind":kind, "fields":{"dimension":dimension}}])
        );
        assert!(!public.to_string().contains("private"));
        for invalid in [
            opposite,
            "",
            "MemoryBytes",
            "memory-bytes\n",
            "/private/backend/path",
        ] {
            assert_eq!(platform_value(&error(invalid))["details"], json!([]));
        }
    }
}

#[test]
fn runtime_phase_uses_only_closed_generic_failure_labels_without_transport_certainty() {
    let detail = |kind: &str, phase: &str| ErrorDetail {
        kind: "activation.guest-trap-kind".into(),
        fields: [
            ("kind".into(), kind.into()),
            ("phase".into(), phase.into()),
            ("provider".into(), "private-fixture-text".into()),
        ]
        .into(),
    };
    let error = |item| PlatformError {
        code: PlatformErrorCode::GuestTrap,
        message: "private-fixture-text".into(),
        retryable: false,
        details: vec![item],
    };
    for phase in ["instantiate", "export-lookup", "call-and-postreturn"] {
        let public = platform_value(&error(detail("runtime-error", phase)));
        assert_eq!(public["code"], "guest-trap");
        assert_eq!(public["retryable"], false);
        assert_eq!(
            public["details"],
            json!([{"kind":"activation.guest-trap-kind",
                "fields":{"kind":"runtime-error", "phase":phase}}])
        );
        assert!(!public.to_string().contains("private-fixture-text"));
    }
    for (kind, phase) in [
        ("runtime-error", "Instantiate"),
        ("runtime-error", " instantiate"),
        ("runtime-error", "instantiate\n"),
        ("runtime-error", "private-fixture-text"),
        ("unreachable-code", "instantiate"),
    ] {
        let public = platform_value(&error(detail(kind, phase)));
        assert_eq!(
            public["details"],
            json!([{"kind":"activation.guest-trap-kind", "fields":{"kind":kind}}])
        );
    }
    let response = proto::PlatformError {
        code: "guest-trap".into(),
        message: "private-fixture-text".into(),
        retryable: false,
        detail_items: vec![proto::ErrorDetail {
            kind: "activation.guest-trap-kind".into(),
            fields: [
                ("kind".into(), "runtime-error".into()),
                ("phase".into(), "instantiate".into()),
            ]
            .into(),
        }],
    };
    let status = Status::with_details(Code::Internal, "private", response.encode_to_vec().into());
    let failure = Failure::from_status(&status);
    assert!(!failure.outcome_known);
    assert!(failure.request_dispatched);
    assert_eq!(failure.error["code"], "guest-trap");
    assert_eq!(failure.error["retryable"], false);
    assert_eq!(
        failure.error["details"][0]["fields"]["phase"],
        "instantiate"
    );
}

#[test]
fn guest_host_failure_projects_only_closed_code_without_changing_known_outcome() {
    for code in [
        PlatformErrorCode::Unavailable,
        PlatformErrorCode::DeadlineExceeded,
        PlatformErrorCode::Cancelled,
        PlatformErrorCode::ResourceExhausted,
        PlatformErrorCode::PermissionDenied,
        PlatformErrorCode::Unauthenticated,
        PlatformErrorCode::InvalidArgument,
        PlatformErrorCode::NotFound,
        PlatformErrorCode::AlreadyExists,
        PlatformErrorCode::IncompatibleContract,
        PlatformErrorCode::StateConflict,
        PlatformErrorCode::DependencyFailed,
        PlatformErrorCode::GuestTrap,
        PlatformErrorCode::CorruptArtifact,
        PlatformErrorCode::RouteUnavailable,
        PlatformErrorCode::AdmissionRejected,
        PlatformErrorCode::Internal,
    ] {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private provider /private/path".into(),
            retryable: false,
            details: vec![
                ErrorDetail {
                    kind: "activation.guest-trap".into(),
                    fields: [("cell_id".into(), "private-cell".into())].into(),
                },
                ErrorDetail {
                    kind: "activation.guest-host-failure".into(),
                    fields: [
                        ("code".into(), code.wire_code().into()),
                        ("retryable".into(), "true".into()),
                        ("provider".into(), "private-provider".into()),
                        ("backtrace".into(), "private-backtrace".into()),
                        ("capabilityFailure".into(), "private-cause".into()),
                    ]
                    .into(),
                },
            ],
        };
        let data = json!({"terminalState":"guest_trap", "consumption":{
            "cpuFuel":"70119", "peakMemoryBytes":"2424832"}});
        let outcome = crate::output::Outcome::platform_failure(data.clone(), &error);
        assert_eq!(outcome.exit_code(), 4);
        assert_eq!(
            outcome.document("invoke"),
            json!({
                "schemaVersion":"latent.cli.result.v1", "command":"invoke",
                "category":"platform-failure", "data":data,
                "error":{"code":"guest-trap", "message":"The platform reported a failure.",
                    "retryable":false, "details":[{"kind":"activation.guest-host-failure",
                        "fields":{"code":code.wire_code()}}]},
                "requestDispatched":false, "outcomeKnown":true
            })
        );
        assert!(!outcome.document("invoke").to_string().contains("private"));
    }
}

#[test]
fn guest_host_failure_drops_unknown_codes_arbitrary_fields_and_oversized_details() {
    for (kind, fields) in [
        ("activation.guest-host-failure", [("code", "Unavailable")]),
        ("activation.guest-host-failure", [("code", "unavailable ")]),
        ("activation.guest-host-failure", [("code", " unavailable")]),
        ("activation.guest-host-failure", [("code", "unavailable\n")]),
        (
            "activation.guest-host-failure",
            [("code", "unavailable/private")],
        ),
        ("activation.guest-host-failure", [("code", "private")]),
        ("activation.guest-host-failure", [("code", "")]),
        (
            "activation.guest-host-failure",
            [("capabilityFailure", "unavailable")],
        ),
        (
            "activation.guest-host-failure/private",
            [("code", "unavailable")],
        ),
    ] {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private".into(),
            retryable: false,
            details: vec![ErrorDetail {
                kind: kind.into(),
                fields: fields
                    .into_iter()
                    .map(|(key, value)| (key.into(), value.into()))
                    .collect(),
            }],
        };
        let public = platform_value(&error);
        assert_eq!(public["details"], json!([]));
        assert_eq!(public["code"], "guest-trap");
        assert_eq!(public["retryable"], false);
        assert!(!public.to_string().contains("private"));
    }
    for fields in [
        [("code".into(), "private".repeat(172))].into(),
        [
            ("code".into(), "unavailable".into()),
            ("provider".into(), "private".repeat(172)),
        ]
        .into(),
    ] {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private".into(),
            retryable: false,
            details: vec![ErrorDetail {
                kind: "activation.guest-host-failure".into(),
                fields,
            }],
        };
        assert_eq!(platform_value(&error)["details"], json!([]));
    }
}

#[test]
fn guest_host_failure_never_makes_ambiguous_transport_outcome_known() {
    let error = proto::PlatformError {
        code: "guest-trap".into(),
        message: "private provider context".into(),
        retryable: false,
        detail_items: vec![proto::ErrorDetail {
            kind: "activation.guest-host-failure".into(),
            fields: [
                ("code".into(), "resource-exhausted".into()),
                ("provider".into(), "private".into()),
            ]
            .into(),
        }],
    };
    let status = Status::with_details(Code::Internal, "private", error.encode_to_vec().into());
    let failure = Failure::from_status(&status);
    assert_eq!(failure.category, Category::PlatformError);
    assert!(!failure.outcome_known);
    assert!(failure.request_dispatched);
    assert_eq!(failure.error["code"], "guest-trap");
    assert_eq!(failure.error["retryable"], false);
    assert_eq!(
        failure.error["details"],
        json!([{
            "kind":"activation.guest-host-failure", "fields":{"code":"resource-exhausted"}
        }])
    );
    assert!(!failure.error.to_string().contains("private"));
}

#[test]
fn currentness_diagnostic_never_changes_mutation_certainty_or_exposes_peer_text() {
    for reason in latent_core::error::ADMISSION_CURRENTNESS_REASONS
        .iter()
        .copied()
        .chain(["unknown-private-reason"])
    {
        let error = proto::PlatformError {
            code: "unavailable".into(),
            message: "private".into(),
            retryable: true,
            detail_items: vec![proto::ErrorDetail {
                kind: "admission.currentness".into(),
                fields: [
                    ("reason".into(), reason.into()),
                    ("secret".into(), "private".into()),
                ]
                .into(),
            }],
        };
        let status =
            Status::with_details(Code::Unavailable, "private", error.encode_to_vec().into());
        let result = Failure::from_status(&status);
        assert!(!result.outcome_known);
        assert!(!result.error.to_string().contains("private"));
        if reason == "unknown-private-reason" {
            assert_eq!(result.error["details"], serde_json::json!([]));
        } else {
            assert_eq!(result.error["details"][0]["fields"]["reason"], reason);
        }
    }
}

#[test]
fn guest_trap_currentness_keeps_known_invocation_failure_and_closed_details() {
    for reason in latent_core::error::ADMISSION_CURRENTNESS_REASONS
        .iter()
        .copied()
        .chain(["unknown-private-reason"])
    {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private provider context /private/path".into(),
            retryable: false,
            details: vec![
                ErrorDetail {
                    kind: "activation.guest-trap".into(),
                    fields: [
                        ("code".into(), "guest-runtime-error".into()),
                        ("cell_id".into(), "private-cell".into()),
                        ("capabilityFailure".into(), "Unavailable".into()),
                        ("admissionCurrentnessReason".into(), reason.into()),
                    ]
                    .into(),
                },
                ErrorDetail {
                    kind: "admission.currentness".into(),
                    fields: [
                        ("reason".into(), reason.into()),
                        ("private-field".into(), "private-value".into()),
                    ]
                    .into(),
                },
            ],
        };
        let data = json!({"terminalState":"guest_trap", "consumption":{
            "cpuFuel":u64::MAX.to_string(), "peakMemoryBytes":"53018624"}});
        // This is the existing invocation-response projection, not an
        // ambiguous transport Status. The diagnostic cannot change its result.
        let outcome = crate::output::Outcome::platform_failure(data.clone(), &error);
        assert_eq!(outcome.exit_code(), 4);
        let details = if reason == "unknown-private-reason" {
            json!([{"kind":"activation.guest-trap", "fields":{"code":"guest-runtime-error"}}])
        } else {
            json!([
                {"kind":"activation.guest-trap", "fields":{"code":"guest-runtime-error"}},
                {"kind":"admission.currentness", "fields":{"reason":reason}}
            ])
        };
        assert_eq!(
            outcome.document("invoke"),
            json!({"schemaVersion":"latent.cli.result.v1", "command":"invoke",
                "category":"platform-failure", "data":data,
                "error":{"code":"guest-trap", "message":"The platform reported a failure.",
                    "retryable":false, "details":details},
                "requestDispatched":false, "outcomeKnown":true})
        );
        assert!(!outcome.document("invoke").to_string().contains("private"));
    }
}

#[test]
fn guest_trap_private_metadata_cannot_expand_public_diagnostic_vocabulary() {
    for (kind, key, value) in [
        (
            "activation.guest-trap",
            "capabilityFailure",
            "Unavailable".to_owned(),
        ),
        (
            "activation.guest-trap",
            "classification",
            "runtime-error".to_owned(),
        ),
        (
            "activation.guest-trap",
            "trap",
            "unreachable-code".to_owned(),
        ),
        (
            "admission.currentness",
            "admissionCurrentnessReason",
            "admission-authority-busy".to_owned(),
        ),
        (
            "admission.currentness",
            "reason",
            "admission-authority-busy private".to_owned(),
        ),
        (
            "admission.currentness",
            "reason",
            "admission-authority-busy ".to_owned(),
        ),
        ("admission.currentness", "reason", "private".repeat(172)),
    ] {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private".into(),
            retryable: false,
            details: vec![ErrorDetail {
                kind: kind.into(),
                fields: [(key.into(), value)].into(),
            }],
        };
        let public = platform_value(&error);
        assert_eq!(public["details"], json!([]));
        assert_eq!(public["code"], "guest-trap");
        assert_eq!(public["retryable"], false);
        assert!(!public.to_string().contains("private"));
    }
}

#[test]
fn guest_trap_currentness_never_makes_an_ambiguous_transport_failure_known() {
    let error = proto::PlatformError {
        code: "guest-trap".into(),
        message: "private runtime context".into(),
        retryable: false,
        detail_items: vec![proto::ErrorDetail {
            kind: "admission.currentness".into(),
            fields: [("reason".into(), "admission-authority-busy".into())].into(),
        }],
    };
    let status = Status::with_details(Code::Internal, "private", error.encode_to_vec().into());
    let failure = Failure::from_status(&status);
    assert_eq!(failure.category, Category::PlatformError);
    assert!(!failure.outcome_known);
    assert!(failure.request_dispatched);
    assert_eq!(failure.error["code"], "guest-trap");
    assert_eq!(failure.error["retryable"], false);
    assert_eq!(
        failure.error["details"],
        json!([
            {"kind":"admission.currentness", "fields":{"reason":"admission-authority-busy"}}
        ])
    );
    assert!(!failure.error.to_string().contains("private"));
}

#[test]
fn status_text_is_never_a_diagnostic_and_ambiguity_is_explicit() {
    for code in [
        Code::Unavailable,
        Code::DeadlineExceeded,
        Code::Cancelled,
        Code::Internal,
        Code::Unknown,
    ] {
        let failure =
            Failure::from_status(&Status::new(code, "secret-token /private/path backtrace"));
        assert_eq!(failure.category, Category::TransportError);
        assert!(!failure.outcome_known);
        assert!(!failure.error.to_string().contains("secret-token"));
    }
    let failure = Failure::from_status(&Status::not_found("private foreign ID"));
    assert_eq!(failure.category, Category::NotFound);
    assert!(failure.outcome_known);
}

#[test]
fn typed_committed_receipt_survives_without_private_diagnostics() {
    let error = proto::PlatformError {
        code: "unavailable".into(),
        message: "private path".into(),
        retryable: false,
        detail_items: vec![proto::ErrorDetail {
            kind: "deployment-mutation".into(),
            fields: [
                ("committed", "true"),
                ("operation", "apply"),
                ("object_generation", "9007199254740993"),
                ("catalog_generation", "9007199254740994"),
                ("deployment_id", "private-id"),
            ]
            .into_iter()
            .map(|(k, v)| (k.into(), v.into()))
            .collect(),
        }],
    };
    let status = Status::with_details(Code::Unavailable, "private", error.encode_to_vec().into());
    let failure = Failure::from_status(&status);
    assert_eq!(failure.category, Category::PlatformError);
    assert!(failure.outcome_known);
    assert_eq!(
        failure.error["details"][0]["fields"]["object_generation"],
        "9007199254740993"
    );
    assert!(!failure.error.to_string().contains("private"));
}

#[test]
fn malformed_unknown_and_inconsistent_typed_errors_are_protocol_failures() {
    let mut error = proto::PlatformError {
        code: "future-secret".into(),
        message: String::new(),
        retryable: false,
        detail_items: vec![],
    };
    for details in [vec![255], vec![0; 8193], error.encode_to_vec()] {
        let failure = Failure::from_status(&Status::with_details(
            Code::Internal,
            "private",
            details.into(),
        ));
        assert_eq!(failure.category, Category::TransportError);
        assert!(!failure.error.to_string().contains("future-secret"));
    }
    error.code = "not-found".into();
    assert_eq!(
        Failure::from_status(&Status::with_details(
            Code::Internal,
            "private",
            error.encode_to_vec().into()
        ))
        .category,
        Category::TransportError
    );
}

#[test]
fn bare_client_limit_codes_are_ambiguous_but_typed_limits_are_platform_failures() {
    for code in [Code::ResourceExhausted, Code::OutOfRange, Code::DataLoss] {
        let failure = Failure::from_status(&Status::new(code, "private decoding diagnostic"));
        assert_eq!(failure.category, Category::TransportError, "{code:?}");
        assert!(!failure.outcome_known, "{code:?}");
        assert!(!failure.error.to_string().contains("private"));
    }
    let error = proto::PlatformError {
        code: "resource-exhausted".to_owned(),
        message: "private bounded platform diagnostic".to_owned(),
        retryable: false,
        detail_items: Vec::new(),
    };
    let failure = Failure::from_status(&Status::with_details(
        Code::ResourceExhausted,
        "private",
        error.encode_to_vec().into(),
    ));
    assert_eq!(failure.category, Category::PlatformError);
    assert!(failure.outcome_known);
    assert_eq!(failure.error["code"], "resource-exhausted");
    assert!(!failure.error.to_string().contains("private"));
}

#[test]
fn definitive_bare_application_rejections_remain_known_without_remote_text() {
    for code in [
        Code::InvalidArgument,
        Code::PermissionDenied,
        Code::Unauthenticated,
        Code::AlreadyExists,
        Code::FailedPrecondition,
        Code::Aborted,
        Code::Unimplemented,
    ] {
        let failure = Failure::from_status(&Status::new(code, "private remote diagnostic"));
        assert_eq!(failure.category, Category::PlatformError, "{code:?}");
        assert!(failure.outcome_known, "{code:?}");
        assert!(!failure.error.to_string().contains("private"));
    }
}

#[test]
fn malformed_commit_details_cannot_turn_an_ambiguous_failure_into_known_commit() {
    for (key, value) in [
        ("committed", "false"),
        ("operation", "unknown-private-operation"),
        ("object_generation", "0"),
        ("object_generation", "18446744073709551616"),
        ("catalog_generation", "01"),
    ] {
        let mut fields = [
            ("committed", "true"),
            ("operation", "apply"),
            ("object_generation", "1"),
            ("catalog_generation", "2"),
        ]
        .into_iter()
        .map(|(key, value)| (key.to_owned(), value.to_owned()))
        .collect::<std::collections::HashMap<_, _>>();
        fields.insert(key.to_owned(), value.to_owned());
        let error = proto::PlatformError {
            code: "unavailable".to_owned(),
            message: String::new(),
            retryable: false,
            detail_items: vec![proto::ErrorDetail {
                kind: "deployment-mutation".to_owned(),
                fields,
            }],
        };
        let failure = Failure::from_status(&Status::with_details(
            Code::Unavailable,
            "private",
            error.encode_to_vec().into(),
        ));
        assert_eq!(failure.category, Category::PlatformError);
        assert!(!failure.outcome_known, "{key}={value}");
        assert_eq!(failure.error["details"], json!([]));
    }
}

#[test]
fn fixed_trap_kinds_survive_public_invocation_without_private_text() {
    for kind in latent_core::error::GuestTrapKind::ALL {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private engine context secret-token".into(),
            retryable: false,
            details: vec![ErrorDetail {
                kind: "activation.guest-trap-kind".into(),
                fields: [
                    ("kind".into(), kind.wire_name().into()),
                    ("request".into(), "private request bytes".into()),
                    ("credential".into(), "private secret-token".into()),
                    ("backtrace".into(), "private engine frame".into()),
                ]
                .into(),
            }],
        };
        let data = json!({"terminalState":"guest_trap", "consumption":{
            "cpuFuel":"17", "peakMemoryBytes":"23", "wallTimeMicros":"29"}});
        let outcome = crate::output::Outcome::platform_failure(data.clone(), &error);
        assert_eq!(outcome.exit_code(), 4);
        assert_eq!(
            outcome.document("invoke"),
            json!({"schemaVersion":"latent.cli.result.v1", "command":"invoke",
                "category":"platform-failure", "data":data,
                "error":{"code":"guest-trap", "message":"The platform reported a failure.",
                    "retryable":false, "details":[{"kind":"activation.guest-trap-kind",
                        "fields":{"kind":kind.wire_name()}}]},
                "requestDispatched":false, "outcomeKnown":true})
        );
        assert!(!outcome.document("invoke").to_string().contains("private"));
    }
}

#[test]
fn trap_kind_cannot_expand_transport_certainty_or_detail_bounds() {
    let detail = proto::ErrorDetail {
        kind: "activation.guest-trap-kind".into(),
        fields: [("kind".into(), "unreachable-code".into())].into(),
    };
    let error = proto::PlatformError {
        code: "guest-trap".into(),
        message: "private engine diagnostic".into(),
        retryable: false,
        detail_items: vec![detail],
    };
    let status = Status::with_details(Code::Internal, "private", error.encode_to_vec().into());
    let failure = Failure::from_status(&status);
    assert_eq!(failure.category, Category::PlatformError);
    assert!(!failure.outcome_known);
    assert!(failure.request_dispatched);
    assert_eq!(failure.error["code"], "guest-trap");
    assert_eq!(failure.error["retryable"], false);
    assert_eq!(failure.error["details"].as_array().unwrap().len(), 1);
    let public = platform_value(&PlatformError {
        code: PlatformErrorCode::GuestTrap,
        message: "private engine diagnostic".into(),
        retryable: false,
        details: vec![
            ErrorDetail {
                kind: "activation.guest-trap-kind".into(),
                fields: [("kind".into(), "unreachable-code".into())].into(),
            };
            17
        ],
    });
    assert_eq!(public["details"].as_array().unwrap().len(), 16);
    for detail in public["details"].as_array().unwrap() {
        assert_eq!(
            detail,
            &json!({"kind":"activation.guest-trap-kind", "fields":{"kind":"unreachable-code"}})
        );
    }
    assert!(!failure.error.to_string().contains("private"));
}

#[test]
fn unknown_or_unbounded_trap_kinds_are_dropped_by_public_projection() {
    for value in [
        "future-trap".to_owned(),
        "runtime-error ".to_owned(),
        "unreachable-code secret-token".to_owned(),
        "unreachable-code\n".to_owned(),
        "private-secret-token".repeat(128),
    ] {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private engine diagnostic".into(),
            retryable: false,
            details: vec![ErrorDetail {
                kind: "activation.guest-trap-kind".into(),
                fields: [("kind".into(), value)].into(),
            }],
        };
        let public = platform_value(&error);
        assert_eq!(public["details"], json!([]));
        assert_eq!(public["code"], "guest-trap");
        assert_eq!(public["retryable"], false);
        assert!(!public.to_string().contains("private"));
        assert!(!public.to_string().contains("secret-token"));
    }
}

#[test]
fn fixed_backend_dispositions_keep_only_code_and_original_invocation_failure() {
    for code in [
        "guest-trap",
        "guest-runtime-error",
        "runtime-lifecycle-unproven",
        "budget-accounting-failed",
        "result-limit-exceeded",
        "invalid-component-result",
    ] {
        let error = PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private-engine-context".into(),
            retryable: false,
            details: vec![ErrorDetail {
                kind: "activation.guest-trap".into(),
                fields: [
                    ("code".into(), code.into()),
                    ("cell_id".into(), "private-cell".into()),
                    ("message".into(), "private-engine-context".into()),
                    ("credential".into(), "private-fixture-text".into()),
                ]
                .into(),
            }],
        };
        let data = json!({"terminalState":"guest_trap", "consumption":{
            "cpuFuel":"17", "peakMemoryBytes":"23", "outboundRequests":1}});
        let outcome = crate::output::Outcome::platform_failure(data.clone(), &error);
        assert_eq!(outcome.exit_code(), 4);
        let document = outcome.document("invoke");
        assert_eq!(document["data"], data);
        assert_eq!(document["error"]["code"], "guest-trap");
        assert_eq!(document["error"]["retryable"], false);
        assert_eq!(
            document["error"]["details"],
            json!([{"kind":"activation.guest-trap", "fields":{"code":code}}])
        );
        assert!(!document.to_string().contains("private"));
    }
}

#[test]
fn foreign_backend_disposition_does_not_expand_transport_certainty_or_envelope_bounds() {
    let mut error = proto::PlatformError {
        code: "guest-trap".into(),
        message: "private-engine-context".into(),
        retryable: false,
        detail_items: vec![proto::ErrorDetail {
            kind: "activation.guest-trap".into(),
            fields: [
                ("code".into(), "runtime-lifecycle-unproven".into()),
                ("cell_id".into(), "private-cell".into()),
            ]
            .into(),
        }],
    };
    let status = Status::with_details(Code::Internal, "private", error.encode_to_vec().into());
    let failure = Failure::from_status(&status);
    assert_eq!(failure.category, Category::PlatformError);
    assert!(!failure.outcome_known);
    assert!(failure.request_dispatched);
    assert_eq!(failure.error["code"], "guest-trap");
    assert_eq!(failure.error["retryable"], false);
    assert_eq!(
        failure.error["details"],
        json!([{"kind":"activation.guest-trap", "fields":{"code":"runtime-lifecycle-unproven"}}])
    );
    assert!(!failure.error.to_string().contains("private"));
    error.message = "private".repeat(1171);
    assert!(error.encoded_len() > 8192);
    let status = Status::with_details(Code::Internal, "private", error.encode_to_vec().into());
    let failure = Failure::from_status(&status);
    assert_eq!(failure.error["code"], "invalid-error-response");
    assert!(!failure.error.to_string().contains("private"));
    let detail = ErrorDetail {
        kind: "activation.guest-trap".into(),
        fields: [("code".into(), "guest-trap".into())].into(),
    };
    let public = platform_value(&PlatformError {
        code: PlatformErrorCode::GuestTrap,
        message: "private".into(),
        retryable: false,
        details: vec![detail; 17],
    });
    assert_eq!(public["details"].as_array().unwrap().len(), 16);
    for detail in public["details"].as_array().unwrap() {
        assert_eq!(
            detail,
            &json!({"kind":"activation.guest-trap", "fields":{"code":"guest-trap"}})
        );
    }
}

#[test]
fn unknown_or_unbounded_backend_dispositions_stay_private() {
    for value in [
        "future-failure".to_owned(),
        "GuestTrap".to_owned(),
        " guest-trap".to_owned(),
        "guest-trap ".to_owned(),
        "guest-trap\n".to_owned(),
        "guest-trap private-fixture-text".to_owned(),
        "guest-tr\u{0430}p".to_owned(),
        "private".repeat(1024),
    ] {
        let public = platform_value(&PlatformError {
            code: PlatformErrorCode::GuestTrap,
            message: "private-engine-context".into(),
            retryable: false,
            details: vec![ErrorDetail {
                kind: "activation.guest-trap".into(),
                fields: [
                    ("code".into(), value),
                    ("cell_id".into(), "private-cell".into()),
                ]
                .into(),
            }],
        });
        assert_eq!(public["details"], json!([]));
        assert_eq!(public["code"], "guest-trap");
        assert_eq!(public["retryable"], false);
        assert!(!public.to_string().contains("private"));
    }
}

#[test]
fn preparation_failure_retains_the_binding_diagnostic_and_drops_unknown_fields() {
    use latent_core::diagnostic::{ActivationDiagnostic, DiagnosticReason, DiagnosticStage};

    let mut diagnostic =
        ActivationDiagnostic::new(DiagnosticStage::Binding, DiagnosticReason::ProviderAbsent);
    diagnostic.profile_digest = Some([0x42; 32]);
    let valid = diagnostic.detail();
    let mut invalid = valid.clone();
    invalid
        .fields
        .insert("secret".into(), "/private/provider".into());
    let response = proto::PlatformError {
        code: "incompatible-contract".into(),
        message: "private runtime text".into(),
        retryable: false,
        detail_items: [invalid, valid.clone()]
            .into_iter()
            .map(|detail| proto::ErrorDetail {
                kind: detail.kind,
                fields: detail.fields.into_iter().collect(),
            })
            .collect(),
    };
    let status = Status::with_details(
        Code::FailedPrecondition,
        "private",
        response.encode_to_vec().into(),
    );
    let failure = Failure::from_status(&status);
    assert_eq!(
        failure.error["details"],
        json!([{"kind":valid.kind, "fields":valid.fields}])
    );
    assert!(failure.request_dispatched);
    assert!(failure.outcome_known);
}
