#![allow(clippy::too_many_lines)]

use crate::management::*;
use latent_rpc::{control::v1 as control, invocation::v1 as invocation};
use prost::Message;
use std::collections::BTreeMap;

#[test]
fn shared_vectors_roundtrip_through_actual_protobuf() {
    {
        let value = ActivationDiagnostic {
            schema_version: 1_u32,
            stage: DiagnosticStage(7),
            reason: DiagnosticReason(27),
            configured_bound: Some(0_u64),
            calculated_requirement: Some(9_u64),
            outstanding_owners: Some(RuntimeOwnerCounts {
                tasks: 2_u32,
                executors: 1_u32,
                queued_work: 1_u32,
                waits: 2_u32,
                timers: 1_u32,
                results: 1_u32,
                native: 1_u32,
            }),
            ..Default::default()
        };
        let encoded = control::ActivationDiagnostic::from(value.clone()).encode_to_vec();
        let decoded = control::ActivationDiagnostic::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ActivationDiagnostic::from(decoded),
            value,
            "diagnostic-original-outstanding-runtime-owners"
        );
    }
    {
        let value = ActivationDiagnostic {
            schema_version: 1_u32,
            stage: DiagnosticStage(3),
            reason: DiagnosticReason(1),
            ..Default::default()
        };
        let encoded = control::ActivationDiagnostic::from(value.clone()).encode_to_vec();
        let decoded = control::ActivationDiagnostic::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ActivationDiagnostic::from(decoded),
            value,
            "diagnostic-absent-profile-and-bound"
        );
    }
    {
        let value = ActivationDiagnostic {
            schema_version: 1_u32,
            stage: DiagnosticStage(2_147_483_647),
            reason: DiagnosticReason(-1),
            profile: Some(DiagnosticProfile(999)),
            profile_digest: Some(
                "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(),
            ),
            configured_bound: Some(0_u64),
            calculated_requirement: Some(18_446_744_073_709_551_615_u64),
            fixed_bytes: Some(9_223_372_036_854_775_808_u64),
            lifting_fuel: Some(0_u64),
            lift_multiplier: Some(18_446_744_073_709_551_615_u64),
            ..Default::default()
        };
        let encoded = control::ActivationDiagnostic::from(value.clone()).encode_to_vec();
        let decoded = control::ActivationDiagnostic::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ActivationDiagnostic::from(decoded),
            value,
            "diagnostic-unknown-enums-and-present-zero"
        );
    }
    {
        let value = InspectActivationTreeRequest {
            activation_id: "activation-a".into(),
            ..Default::default()
        };
        let encoded = control::InspectActivationTreeRequest::from(value.clone()).encode_to_vec();
        let decoded = control::InspectActivationTreeRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectActivationTreeRequest::from(decoded),
            value,
            "activation-tree-default-page"
        );
    }
    {
        let value = InspectActivationTreeRequest {
            activation_id: String::new(),
            page: Some(PageRequest {
                page_size: 128_u32,
                ..Default::default()
            }),
            service: Some("examples/java-http-adapter".into()),
            from_unix_millis: Some(18_446_744_073_709_551_615_u64),
        };
        let encoded = control::InspectActivationTreeRequest::from(value.clone()).encode_to_vec();
        let decoded = control::InspectActivationTreeRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectActivationTreeRequest::from(decoded),
            value,
            "activation-roots-service-time-selector"
        );
    }
    {
        let value = InspectActivationTreeResponse {
            schema_version: 1_u32,
            nodes: vec![ActivationTreeNode {
                activation_id: "host-generated-root".into(),
                root_activation_id: "host-generated-root".into(),
                phase: "running".into(),
                last_updated_unix_millis: 0_u64,
                principal_kind: "trigger".into(),
                diagnostic_is_terminal: false,
                target_service: "examples/java-http-adapter".into(),
                received_at_unix_millis: 18_446_744_073_709_551_615_u64,
                ..Default::default()
            }],
            page: Some(PageResponse {
                ..Default::default()
            }),
            history_available: true,
            cursor_expired: false,
            retained_history_only: true,
        };
        let encoded = control::InspectActivationTreeResponse::from(value.clone()).encode_to_vec();
        let decoded = control::InspectActivationTreeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectActivationTreeResponse::from(decoded),
            value,
            "activation-root-real-ingress-identity"
        );
    }
    {
        let value = InspectActivationTreeResponse {
            schema_version: 1_u32,
            nodes: vec![],
            page: Some(PageResponse {
                ..Default::default()
            }),
            history_available: false,
            cursor_expired: true,
            retained_history_only: true,
        };
        let encoded = control::InspectActivationTreeResponse::from(value.clone()).encode_to_vec();
        let decoded = control::InspectActivationTreeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectActivationTreeResponse::from(decoded),
            value,
            "activation-tree-expired-is-not-absence-proof"
        );
    }
    {
        let value = InspectActivationTreeResponse {
            schema_version: 1_u32,
            nodes: vec![ActivationTreeNode {
                activation_id: "child-a".into(),
                parent_activation_id: Some("root-a".into()),
                root_activation_id: "root-a".into(),
                phase: "received".into(),
                terminal_state: Some("resource_exhausted".into()),
                last_updated_unix_millis: 18_446_744_073_709_551_615_u64,
                diagnostic: Some(ActivationDiagnostic {
                    schema_version: 1_u32,
                    stage: DiagnosticStage(3),
                    reason: DiagnosticReason(1),
                    profile: Some(DiagnosticProfile(1)),
                    configured_bound: Some(16_777_216_u64),
                    calculated_requirement: Some(67_108_864_u64),
                    ..Default::default()
                }),
                principal_kind: "service".into(),
                caller_service: Some("adapter".into()),
                diagnostic_is_terminal: true,
                target_service: String::new(),
                received_at_unix_millis: 0_u64,
                ..Default::default()
            }],
            page: Some(PageResponse {
                next_page_token: Some("opaque-scoped-cursor".into()),
            }),
            history_available: true,
            cursor_expired: false,
            retained_history_only: true,
        };
        let encoded = control::InspectActivationTreeResponse::from(value.clone()).encode_to_vec();
        let decoded = control::InspectActivationTreeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectActivationTreeResponse::from(decoded),
            value,
            "activation-tree-failed-preparation-before-guest"
        );
    }
    {
        let value = InvokeRequest {
            target: Some(InvocationTarget {
                tenant: "tenant-a".into(),
                service: "echo".into(),
                contract: "example:echo/api@1.0.0".into(),
                function: "echo".into(),
                ..Default::default()
            }),
            payload: vec![0, 1, 2, 255],
            media_type: "application/octet-stream".into(),
            priority: 0_u32,
            budget: Some(ResourceBudget {
                cpu_fuel: 18_446_744_073_709_551_615_u64,
                memory_bytes: 9_223_372_036_854_775_808_u64,
                child_calls: 0_u32,
                outbound_requests: 0_u32,
                state_read_bytes: 0_u64,
                state_write_bytes: 0_u64,
                blob_read_bytes: 0_u64,
                blob_write_bytes: 0_u64,
                log_bytes: 0_u64,
                effect_count: 0_u32,
                ..Default::default()
            }),
            metadata: BTreeMap::from([("trace".into(), "redacted".into())]),
            ..Default::default()
        };
        let encoded = invocation::InvokeRequest::from(value.clone()).encode_to_vec();
        let decoded = invocation::InvokeRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InvokeRequest::from(decoded),
            value,
            "invoke-absent-identity-and-deadlines"
        );
    }
    {
        let value = InvokeRequest {
            activation_id: Some(String::new()),
            parent_activation_id: Some("parent-a".into()),
            root_activation_id: Some(String::new()),
            target: Some(InvocationTarget {
                tenant: String::new(),
                service: String::new(),
                contract: String::new(),
                function: String::new(),
                route: Some(String::new()),
            }),
            payload: vec![],
            media_type: String::new(),
            deadline_unix_millis: Some(0_u64),
            priority: 0_u32,
            idempotency_key: Some(String::new()),
            budget: Some(ResourceBudget {
                cpu_fuel: 0_u64,
                memory_bytes: 0_u64,
                child_calls: 0_u32,
                outbound_requests: 0_u32,
                state_read_bytes: 0_u64,
                state_write_bytes: 0_u64,
                blob_read_bytes: 0_u64,
                blob_write_bytes: 0_u64,
                log_bytes: 0_u64,
                effect_count: 0_u32,
                wall_time_limit_millis: Some(0_u64),
            }),
            metadata: BTreeMap::from([]),
        };
        let encoded = invocation::InvokeRequest::from(value.clone()).encode_to_vec();
        let decoded = invocation::InvokeRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InvokeRequest::from(decoded),
            value,
            "invoke-present-invalid-and-zero-not-absence"
        );
    }
    {
        let value = InvokeRequest {
            activation_id: Some("activation-a".into()),
            parent_activation_id: Some("parent-a".into()),
            root_activation_id: Some("root-a".into()),
            payload: vec![],
            media_type: String::new(),
            deadline_unix_millis: Some(18_446_744_073_709_551_615_u64),
            priority: 4_294_967_295_u32,
            idempotency_key: Some("not-an-authority-or-retry-key".into()),
            metadata: BTreeMap::from([]),
            ..Default::default()
        };
        let encoded = invocation::InvokeRequest::from(value.clone()).encode_to_vec();
        let decoded = invocation::InvokeRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InvokeRequest::from(decoded),
            value,
            "invoke-known-identity-full-width-deadline-and-priority"
        );
    }
    {
        let value = ResourceBudget {
            cpu_fuel: 18_446_744_073_709_551_615_u64,
            memory_bytes: 18_446_744_073_709_551_615_u64,
            child_calls: 4_294_967_295_u32,
            outbound_requests: 4_294_967_295_u32,
            state_read_bytes: 18_446_744_073_709_551_615_u64,
            state_write_bytes: 18_446_744_073_709_551_615_u64,
            blob_read_bytes: 18_446_744_073_709_551_615_u64,
            blob_write_bytes: 18_446_744_073_709_551_615_u64,
            log_bytes: 18_446_744_073_709_551_615_u64,
            effect_count: 4_294_967_295_u32,
            wall_time_limit_millis: Some(18_446_744_073_709_551_615_u64),
        };
        let encoded = control::ResourceBudget::from(value.clone()).encode_to_vec();
        let decoded = control::ResourceBudget::decode(encoded.as_slice()).unwrap();
        assert_eq!(ResourceBudget::from(decoded), value, "full-resource-budget");
    }
    {
        let value = InvokeResponse{activation_id: "activation-a".into(), revision_id: "revision-a".into(), release_digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(), route_generation: 18_446_744_073_709_551_615_u64, success: Some(Success{payload: vec![0, 1, 2, 255], media_type: "application/octet-stream".into(), committed_state_version: Some(String::new()), effect_ids: vec!["effect-a".into(), "effect-b".into()], metadata: BTreeMap::from([("result".into(), "redacted".into())])}), consumption: Some(BudgetConsumption{cpu_fuel: 18_446_744_073_709_551_615_u64, peak_memory_bytes: 0_u64, wall_time_micros: 9_007_199_254_740_993_u64, child_calls: 0_u32, outbound_requests: 0_u32, state_read_bytes: 0_u64, state_write_bytes: 0_u64, blob_read_bytes: 0_u64, blob_write_bytes: 0_u64, log_bytes: 0_u64, effect_count: 0_u32}), publication_id: Some("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111".into()), ..Default::default()};
        let encoded = invocation::InvokeResponse::try_from(value.clone())
            .unwrap()
            .encode_to_vec();
        let decoded = invocation::InvokeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InvokeResponse::from(decoded),
            value,
            "invoke-success-retains-publication-and-component"
        );
    }
    {
        let value = InvokeResponse{activation_id: "activation-a".into(), revision_id: "revision-a".into(), release_digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(), route_generation: 9_223_372_036_854_775_808_u64, declared_error: Some(DeclaredError{code: "uncertain".into(), message: "provider outcome unknown".into(), payload: vec![0, 1, 2, 255], media_type: "application/octet-stream".into(), metadata: BTreeMap::from([("contract".into(), "latent:http/streaming@0.3.0".into())])}), consumption: Some(BudgetConsumption{cpu_fuel: 0_u64, peak_memory_bytes: 0_u64, wall_time_micros: 0_u64, child_calls: 0_u32, outbound_requests: 0_u32, state_read_bytes: 0_u64, state_write_bytes: 0_u64, blob_read_bytes: 0_u64, blob_write_bytes: 18_446_744_073_709_551_615_u64, log_bytes: 0_u64, effect_count: 0_u32}), publication_id: Some("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111".into()), ..Default::default()};
        let encoded = invocation::InvokeResponse::try_from(value.clone())
            .unwrap()
            .encode_to_vec();
        let decoded = invocation::InvokeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InvokeResponse::from(decoded),
            value,
            "typed-declared-provider-uncertainty-retains-receipt"
        );
    }
    {
        let value = InvokeResponse {
            activation_id: "activation-a".into(),
            revision_id: String::new(),
            release_digest: String::new(),
            route_generation: 0_u64,
            platform_failure: Some(PlatformError {
                code: "permission-denied".into(),
                message: "capability-provider-failed".into(),
                retryable: false,
                detail_items: vec![
                    ErrorDetail {
                        kind: "capability-observation".into(),
                        fields: BTreeMap::from([
                            ("capability".into(), "latent:http/streaming@0.3.0".into()),
                            ("state".into(), "policy-revoked".into()),
                        ]),
                    },
                    ErrorDetail {
                        kind: "future-detail".into(),
                        fields: BTreeMap::from([("bounded".into(), "preserved".into())]),
                    },
                ],
            }),
            consumption: Some(BudgetConsumption {
                cpu_fuel: 0_u64,
                peak_memory_bytes: 0_u64,
                wall_time_micros: 0_u64,
                child_calls: 0_u32,
                outbound_requests: 0_u32,
                state_read_bytes: 0_u64,
                state_write_bytes: 0_u64,
                blob_read_bytes: 0_u64,
                blob_write_bytes: 0_u64,
                log_bytes: 18_446_744_073_709_551_615_u64,
                effect_count: 0_u32,
            }),
            ..Default::default()
        };
        let encoded = invocation::InvokeResponse::try_from(value.clone())
            .unwrap()
            .encode_to_vec();
        let decoded = invocation::InvokeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InvokeResponse::from(decoded),
            value,
            "typed-platform-capability-failure-retains-detail-items"
        );
    }
    {
        let value = InvokeResponse {
            activation_id: "activation-a".into(),
            revision_id: String::new(),
            release_digest: String::new(),
            route_generation: 0_u64,
            success: Some(Success {
                payload: vec![],
                media_type: String::new(),
                effect_ids: vec![],
                metadata: BTreeMap::from([]),
                ..Default::default()
            }),
            publication_id: Some(String::new()),
            ..Default::default()
        };
        let encoded = invocation::InvokeResponse::try_from(value.clone())
            .unwrap()
            .encode_to_vec();
        let decoded = invocation::InvokeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InvokeResponse::from(decoded),
            value,
            "present-invalid-publication-not-legacy"
        );
    }
    {
        let value = InvokeResponse {
            activation_id: "activation-a".into(),
            revision_id: String::new(),
            release_digest: String::new(),
            route_generation: 0_u64,
            success: Some(Success {
                payload: vec![],
                media_type: String::new(),
                effect_ids: vec![],
                metadata: BTreeMap::from([]),
                ..Default::default()
            }),
            platform_failure: Some(PlatformError {
                code: "internal".into(),
                message: String::new(),
                retryable: false,
                detail_items: vec![],
            }),
            ..Default::default()
        };
        assert!(
            invocation::InvokeResponse::try_from(value).is_err(),
            "contradictory-outcome-retained-for-rejection"
        );
    }
    {
        let value = CancelRequest {
            activation_id: "activation-a".into(),
            reason: "caller-requested".into(),
        };
        let encoded = invocation::CancelRequest::from(value.clone()).encode_to_vec();
        let decoded = invocation::CancelRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            CancelRequest::from(decoded),
            value,
            "cancel-request-known-id"
        );
    }
    {
        let value = CancelResponse {
            disposition: CancelDisposition(1),
            ..Default::default()
        };
        let encoded = invocation::CancelResponse::from(value.clone()).encode_to_vec();
        let decoded = invocation::CancelResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            CancelResponse::from(decoded),
            value,
            "cancel-accepted-not-cleanup"
        );
    }
    {
        let value = CancelResponse {
            disposition: CancelDisposition(2),
            terminal_state: Some("completed".into()),
        };
        let encoded = invocation::CancelResponse::from(value.clone()).encode_to_vec();
        let decoded = invocation::CancelResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            CancelResponse::from(decoded),
            value,
            "cancel-already-terminal"
        );
    }
    {
        let value = CancelResponse {
            disposition: CancelDisposition(3),
            ..Default::default()
        };
        let encoded = invocation::CancelResponse::from(value.clone()).encode_to_vec();
        let decoded = invocation::CancelResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            CancelResponse::from(decoded),
            value,
            "cancel-not-found-not-nonexecution"
        );
    }
    {
        let value = CancelResponse {
            disposition: CancelDisposition(0),
            terminal_state: Some(String::new()),
        };
        let encoded = invocation::CancelResponse::from(value.clone()).encode_to_vec();
        let decoded = invocation::CancelResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            CancelResponse::from(decoded),
            value,
            "cancel-unspecified-not-accepted"
        );
    }
    {
        let value = CancelResponse {
            disposition: CancelDisposition(91),
            terminal_state: Some("future-terminal-state".into()),
        };
        let encoded = invocation::CancelResponse::from(value.clone()).encode_to_vec();
        let decoded = invocation::CancelResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(CancelResponse::from(decoded), value, "cancel-unknown-enum");
    }
    {
        let value = CancelResponse {
            disposition: CancelDisposition(-2_147_483_648),
            ..Default::default()
        };
        let encoded = invocation::CancelResponse::from(value.clone()).encode_to_vec();
        let decoded = invocation::CancelResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(CancelResponse::from(decoded), value, "cancel-negative-enum");
    }
    {
        let value = GetActivationRequest {
            activation_id: "activation-a".into(),
        };
        let encoded = invocation::GetActivationRequest::from(value.clone()).encode_to_vec();
        let decoded = invocation::GetActivationRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            GetActivationRequest::from(decoded),
            value,
            "get-activation-recovery"
        );
    }
    {
        let value = ActivationStatus {
            activation_id: "activation-a".into(),
            phase: "running".into(),
            last_updated_unix_millis: 18_446_744_073_709_551_615_u64,
            metadata: BTreeMap::from([]),
            ..Default::default()
        };
        let encoded = invocation::ActivationStatus::try_from(value.clone())
            .unwrap()
            .encode_to_vec();
        let decoded = invocation::ActivationStatus::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ActivationStatus::from(decoded),
            value,
            "activation-running-absent-terminal"
        );
    }
    {
        let value = ActivationStatus {
            activation_id: "activation-a".into(),
            phase: "terminal".into(),
            terminal_state: Some("failed".into()),
            last_updated_unix_millis: 0_u64,
            metadata: BTreeMap::from([]),
            platform_failure: Some(PlatformError {
                code: "resource-exhausted".into(),
                message: "capability-capacity".into(),
                retryable: false,
                detail_items: vec![ErrorDetail {
                    kind: "budget".into(),
                    fields: BTreeMap::from([("resource".into(), "buffer-bytes".into())]),
                }],
            }),
            final_consumption: Some(BudgetConsumption {
                cpu_fuel: 0_u64,
                peak_memory_bytes: 18_446_744_073_709_551_615_u64,
                wall_time_micros: 0_u64,
                child_calls: 0_u32,
                outbound_requests: 0_u32,
                state_read_bytes: 0_u64,
                state_write_bytes: 0_u64,
                blob_read_bytes: 0_u64,
                blob_write_bytes: 0_u64,
                log_bytes: 0_u64,
                effect_count: 0_u32,
            }),
            terminal_at_unix_millis: Some(0_u64),
            ..Default::default()
        };
        let encoded = invocation::ActivationStatus::try_from(value.clone())
            .unwrap()
            .encode_to_vec();
        let decoded = invocation::ActivationStatus::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ActivationStatus::from(decoded),
            value,
            "activation-terminal-typed-failure"
        );
    }
    {
        let value = ActivationStatus {
            activation_id: "activation-a".into(),
            phase: "terminal".into(),
            terminal_state: Some("completed".into()),
            last_updated_unix_millis: 0_u64,
            metadata: BTreeMap::from([]),
            succeeded: Some(ActivationSuccessSummary {
                committed_state_version: Some("state-a".into()),
                effect_ids: vec!["effect-a".into()],
                metadata: BTreeMap::from([("retained".into(), "true".into())]),
            }),
            final_consumption: Some(BudgetConsumption {
                cpu_fuel: 0_u64,
                peak_memory_bytes: 0_u64,
                wall_time_micros: 0_u64,
                child_calls: 0_u32,
                outbound_requests: 0_u32,
                state_read_bytes: 0_u64,
                state_write_bytes: 0_u64,
                blob_read_bytes: 0_u64,
                blob_write_bytes: 0_u64,
                log_bytes: 0_u64,
                effect_count: 4_294_967_295_u32,
            }),
            terminal_at_unix_millis: Some(18_446_744_073_709_551_615_u64),
            ..Default::default()
        };
        let encoded = invocation::ActivationStatus::try_from(value.clone())
            .unwrap()
            .encode_to_vec();
        let decoded = invocation::ActivationStatus::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ActivationStatus::from(decoded),
            value,
            "activation-terminal-success-summary"
        );
    }
    {
        let value = GetPolicyResponse {
            ..Default::default()
        };
        let encoded = control::GetPolicyResponse::from(value.clone()).encode_to_vec();
        let decoded = control::GetPolicyResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(GetPolicyResponse::from(decoded), value, "policy-absence");
    }
    {
        let value = GetPolicyRequest {
            id: "policy-a".into(),
            record_kind: CapabilityPolicyRecordKind(1),
        };
        let encoded = control::GetPolicyRequest::from(value.clone()).encode_to_vec();
        let decoded = control::GetPolicyRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(GetPolicyRequest::from(decoded), value, "policy-record-kind");
    }
    {
        let value = GetPolicyRequest {
            id: "binding-a".into(),
            record_kind: CapabilityPolicyRecordKind(2),
        };
        let encoded = control::GetPolicyRequest::from(value.clone()).encode_to_vec();
        let decoded = control::GetPolicyRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            GetPolicyRequest::from(decoded),
            value,
            "provider-binding-record-kind"
        );
    }
    {
        let value = Policy {
            id: "future-record".into(),
            metadata: Some(ObjectMetadata {
                name: "future-record".into(),
                tenant: Some(String::new()),
                namespace: Some(String::new()),
                labels: BTreeMap::from([("sampled".into(), "true".into())]),
                annotations: BTreeMap::from([("descriptive".into(), "not-authority".into())]),
            }),
            document: String::new(),
            generation: 18_446_744_073_709_551_615_u64,
            language: String::new(),
            record_kind: CapabilityPolicyRecordKind(2_147_483_647),
            content_digest: String::new(),
            revoked: true,
        };
        let encoded = control::Policy::from(value.clone()).encode_to_vec();
        let decoded = control::Policy::decode(encoded.as_slice()).unwrap();
        assert_eq!(Policy::from(decoded), value, "unknown-policy-kind");
    }
    {
        let value = ApplyPolicyRequest {
            operation_id: "operation-a".into(),
            ..Default::default()
        };
        let encoded = control::ApplyPolicyRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ApplyPolicyRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ApplyPolicyRequest::from(decoded),
            value,
            "apply-missing-generation"
        );
    }
    {
        let value = ApplyPolicyRequest {
            expected_generation: Some(0_u64),
            operation_id: String::new(),
            ..Default::default()
        };
        let encoded = control::ApplyPolicyRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ApplyPolicyRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ApplyPolicyRequest::from(decoded),
            value,
            "apply-present-empty-operation"
        );
    }
    {
        let value = ApplyPolicyRequest{policy: Some(Policy{id: "policy-a".into(), metadata: Some(ObjectMetadata{name: "policy-a".into(), tenant: Some("tenant-a".into()), labels: BTreeMap::from([]), annotations: BTreeMap::from([]), ..Default::default()}), document: "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"rules\":[{\"id\":\"deny\",\"effect\":\"deny\",\"principals\":[{\"kind\":\"user\",\"subject\":\"fixture-user\"}],\"services\":[\"echo\"],\"publications\":[\"publication:sha256:1111111111111111111111111111111111111111111111111111111111111111\"],\"capability\":\"latent:secrets/reader@0.1.0\",\"operations\":[\"read\"],\"resources\":{\"kind\":\"secrets\",\"references\":[\"fixture-selector\"]},\"ceiling\":{\"operations\":0,\"inputBytes\":0,\"outputBytes\":0,\"wallTimeMillis\":0}}]}".into(), generation: 0_u64, language: "lsf-capability-policy-v1".into(), record_kind: CapabilityPolicyRecordKind(1), content_digest: String::new(), revoked: false}), expected_generation: Some(0_u64), operation_id: "operation-a".into()};
        let encoded = control::ApplyPolicyRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ApplyPolicyRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ApplyPolicyRequest::from(decoded),
            value,
            "apply-create-policy-zero-generation"
        );
    }
    {
        let value = ApplyPolicyRequest{policy: Some(Policy{id: "binding-a".into(), metadata: Some(ObjectMetadata{name: "binding-a".into(), tenant: Some("tenant-a".into()), labels: BTreeMap::from([]), annotations: BTreeMap::from([]), ..Default::default()}), document: "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"capability\":\"latent:secrets/reader@0.1.0\",\"providerProfile\":\"local-secrets-v1\",\"configurationDigest\":\"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\",\"configurationEpoch\":18446744073709551615,\"restriction\":{\"operations\":[],\"ceiling\":{\"operations\":0,\"inputBytes\":18446744073709551615,\"outputBytes\":0,\"wallTimeMillis\":0}}}".into(), generation: 0_u64, language: "lsf-provider-binding-v1".into(), record_kind: CapabilityPolicyRecordKind(2), content_digest: String::new(), revoked: false}), expected_generation: Some(18_446_744_073_709_551_615_u64), operation_id: "operation-binding".into()};
        let encoded = control::ApplyPolicyRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ApplyPolicyRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ApplyPolicyRequest::from(decoded),
            value,
            "apply-binding-max-precondition-and-opaque-limit-document"
        );
    }
    {
        let value = ListPoliciesRequest {
            record_kind: CapabilityPolicyRecordKind(1),
            ..Default::default()
        };
        let encoded = control::ListPoliciesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListPoliciesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListPoliciesRequest::from(decoded),
            value,
            "policy-page-absent"
        );
    }
    {
        let value = ListPoliciesRequest {
            record_kind: CapabilityPolicyRecordKind(2),
            page: Some(PageRequest {
                page_size: 0_u32,
                ..Default::default()
            }),
        };
        let encoded = control::ListPoliciesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListPoliciesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListPoliciesRequest::from(decoded),
            value,
            "policy-page-zero-invalid"
        );
    }
    {
        let value = ListPoliciesRequest {
            record_kind: CapabilityPolicyRecordKind(1),
            page: Some(PageRequest {
                page_size: 1_u32,
                page_token: Some(String::new()),
            }),
        };
        let encoded = control::ListPoliciesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListPoliciesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListPoliciesRequest::from(decoded),
            value,
            "policy-page-empty-token-invalid"
        );
    }
    {
        let value = ListPoliciesResponse {
            policies: vec![Policy {
                id: "policy-a".into(),
                document: String::new(),
                generation: 18_446_744_073_709_551_615_u64,
                language: String::new(),
                record_kind: CapabilityPolicyRecordKind(1),
                content_digest:
                    "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(),
                revoked: true,
                ..Default::default()
            }],
            catalog_generation: 18_446_744_073_709_551_615_u64,
            page: Some(PageResponse {
                next_page_token: Some("opaque-policy-cursor".into()),
            }),
        };
        let encoded = control::ListPoliciesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListPoliciesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListPoliciesResponse::from(decoded),
            value,
            "policy-page-first"
        );
    }
    {
        let value = ListPoliciesResponse {
            policies: vec![],
            catalog_generation: 18_446_744_073_709_551_615_u64,
            page: Some(PageResponse {
                ..Default::default()
            }),
        };
        let encoded = control::ListPoliciesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListPoliciesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListPoliciesResponse::from(decoded),
            value,
            "policy-page-last"
        );
    }
    {
        let value = ListPoliciesRequest {
            record_kind: CapabilityPolicyRecordKind(1),
            page: Some(PageRequest {
                page_size: 1_u32,
                page_token: Some("opaque-policy-cursor".into()),
            }),
        };
        let encoded = control::ListPoliciesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListPoliciesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListPoliciesRequest::from(decoded),
            value,
            "policy-next-page-request"
        );
    }
    {
        let value = ApplyPolicyResponse {
            policy: Some(Policy {
                id: "policy-a".into(),
                document: String::new(),
                generation: 18_446_744_073_709_551_615_u64,
                language: String::new(),
                record_kind: CapabilityPolicyRecordKind(1),
                content_digest:
                    "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(),
                revoked: false,
                ..Default::default()
            }),
            receipt: Some(CapabilityPolicyOperation {
                operation_id: "operation-a".into(),
                tenant: "tenant-a".into(),
                id: "policy-a".into(),
                record_kind: CapabilityPolicyRecordKind(1),
                generation: 18_446_744_073_709_551_615_u64,
                content_digest:
                    "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(),
                revoked: false,
            }),
        };
        let encoded = control::ApplyPolicyResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ApplyPolicyResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ApplyPolicyResponse::from(decoded),
            value,
            "apply-retains-original-receipt"
        );
    }
    {
        let value = GetPolicyOperationRequest {
            operation_id: "operation-a".into(),
        };
        let encoded = control::GetPolicyOperationRequest::from(value.clone()).encode_to_vec();
        let decoded = control::GetPolicyOperationRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            GetPolicyOperationRequest::from(decoded),
            value,
            "get-policy-operation-known-id"
        );
    }
    {
        let value = GetPolicyOperationResponse {
            ..Default::default()
        };
        let encoded = control::GetPolicyOperationResponse::from(value.clone()).encode_to_vec();
        let decoded = control::GetPolicyOperationResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            GetPolicyOperationResponse::from(decoded),
            value,
            "operation-recovery-not-retained-is-unknown"
        );
    }
    {
        let value = GetPolicyOperationResponse {
            receipt: Some(CapabilityPolicyOperation {
                operation_id: "operation-a".into(),
                tenant: "tenant-a".into(),
                id: "policy-a".into(),
                record_kind: CapabilityPolicyRecordKind(1),
                generation: 18_446_744_073_709_551_615_u64,
                content_digest:
                    "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(),
                revoked: false,
            }),
        };
        let encoded = control::GetPolicyOperationResponse::from(value.clone()).encode_to_vec();
        let decoded = control::GetPolicyOperationResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            GetPolicyOperationResponse::from(decoded),
            value,
            "operation-recovery-original-receipt"
        );
    }
    {
        let value = ListCapabilitiesRequest {
            deployment_id: "deployment-a".into(),
            include_node_usage: false,
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesRequest::from(decoded),
            value,
            "capabilities-absent-page-default"
        );
    }
    {
        let value = ListCapabilitiesRequest {
            page: Some(PageRequest {
                page_size: 0_u32,
                ..Default::default()
            }),
            deployment_id: "deployment-a".into(),
            include_node_usage: false,
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesRequest::from(decoded),
            value,
            "capabilities-zero-page-default"
        );
    }
    {
        let value = ListCapabilitiesRequest {
            contract_prefix: Some(String::new()),
            provider: Some(String::new()),
            page: Some(PageRequest {
                page_size: 128_u32,
                ..Default::default()
            }),
            deployment_id: "deployment-a".into(),
            include_node_usage: true,
        };
        let encoded = control::ListCapabilitiesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesRequest::from(decoded),
            value,
            "capabilities-present-empty-filters"
        );
    }
    {
        let value = ListCapabilitiesRequest {
            page: Some(PageRequest {
                page_size: 1_u32,
                ..Default::default()
            }),
            deployment_id: String::new(),
            include_node_usage: false,
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesRequest::from(decoded),
            value,
            "capabilities-explicit-deployment-required"
        );
    }
    {
        let value = ListCapabilitiesRequest {
            page: Some(PageRequest {
                page_size: 4_294_967_295_u32,
                ..Default::default()
            }),
            deployment_id: "deployment-a".into(),
            include_node_usage: false,
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesRequest::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesRequest::from(decoded),
            value,
            "capabilities-page-too-large"
        );
    }
    {
        let value = ListCapabilitiesResponse{capabilities: vec![CapabilityDescriptor{id: "latent:secrets/reader@0.1.0".into(), contract: "latent:secrets/reader@0.1.0".into(), provider: "local-secrets-v1".into(), operations: vec!["read".into()], attributes: BTreeMap::from([]), inspection: Some(CapabilityBindingInspection{definition_digest: Some(String::new()), provider_binding: Some(CapabilityInspectionPolicy{id: "binding-a".into(), revision: 18_446_744_073_709_551_615_u64, digest: "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb".into()}), policies: vec![CapabilityInspectionPolicy{id: "policy-a".into(), revision: 9_223_372_036_854_775_808_u64, digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into()}], provider_profile: "local-secrets-v1".into(), provider_configuration_digest: "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb".into(), provider_configuration_epoch: 18_446_744_073_709_551_615_u64, state: "provider-configuration-changed".into()})}, CapabilityDescriptor{id: "future-capability".into(), contract: "future-contract".into(), provider: "future-provider".into(), operations: vec![], attributes: BTreeMap::from([("descriptive".into(), "not-authority".into())]), ..Default::default()}], page: Some(PageResponse{next_page_token: Some("opaque-capability-cursor".into())}), revision: Some(CapabilityInspectionRevision{deployment_id: "deployment-a".into(), revision_id: "revision-a".into(), component_digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(), publication_id: Some("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111".into()), route_generation: 18_446_744_073_709_551_615_u64, catalog_transaction: 9_223_372_036_854_775_808_u64}), tenant_usage: Some(CapabilityResourceUsage{scope: "tenant".into(), counters: BTreeMap::from([("sessions".into(), 18_446_744_073_709_551_615_u64), ("calls".into(), 0_u64)]), unavailable: vec!["fixture-owner-unavailable".into()], ..Default::default()}), state: "sampled".into(), ..Default::default()};
        let encoded = control::ListCapabilitiesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesResponse::from(decoded),
            value,
            "redacted-capability-provider-inspection"
        );
    }
    {
        let value = ListCapabilitiesResponse {
            capabilities: vec![],
            node_usage: Some(CapabilityResourceUsage {
                scope: "node".into(),
                counters: BTreeMap::from([]),
                unavailable: vec![
                    "provider-pools-no-retained-owner".into(),
                    "audit-owner-not-configured".into(),
                ],
                ..Default::default()
            }),
            state: "binding-plan-unavailable".into(),
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesResponse::from(decoded),
            value,
            "missing-provider-plan-not-zero-usage"
        );
    }
    {
        let value = ListCapabilitiesResponse {
            capabilities: vec![],
            node_usage: Some(CapabilityResourceUsage {
                scope: "node".into(),
                counters: BTreeMap::from([
                    ("stream_owners".into(), 0_u64),
                    ("stream_connections".into(), 0_u64),
                ]),
                unavailable: vec![],
                stream_quarantined_connections: Some(0_u64),
                ..Default::default()
            }),
            state: "binding-plan-unavailable".into(),
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesResponse::from(decoded),
            value,
            "observed-stream-quarantine-zero"
        );
    }
    {
        let value = ListCapabilitiesResponse {
            capabilities: vec![],
            node_usage: Some(CapabilityResourceUsage {
                scope: "node".into(),
                counters: BTreeMap::from([
                    ("stream_owners".into(), 3_u64),
                    ("stream_connections".into(), 2_u64),
                ]),
                unavailable: vec![],
                stream_quarantined_connections: Some(1_u64),
                ..Default::default()
            }),
            state: "binding-plan-unavailable".into(),
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesResponse::from(decoded),
            value,
            "observed-stream-quarantine-retained"
        );
    }
    {
        let value = ListCapabilitiesResponse {
            capabilities: vec![],
            node_usage: Some(CapabilityResourceUsage {
                scope: "node".into(),
                counters: BTreeMap::from([
                    ("stream_connections".into(), 1_u64),
                    ("stream_pending_operations".into(), 1_u64),
                ]),
                unavailable: vec![],
                stream_waiting_reads: Some(1_u64),
                ..Default::default()
            }),
            state: "binding-plan-unavailable".into(),
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesResponse::from(decoded),
            value,
            "observed-stream-waiting-read"
        );
    }
    {
        let value = ListCapabilitiesResponse {
            capabilities: vec![],
            node_usage: Some(CapabilityResourceUsage {
                scope: "node".into(),
                counters: BTreeMap::from([
                    ("stream_configuration_epoch".into(), 1_u64),
                    ("stream_stopped".into(), 0_u64),
                ]),
                unavailable: vec![],
                stream_available_connection_slots: Some(0_u64),
                ..Default::default()
            }),
            state: "binding-plan-unavailable".into(),
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesResponse::from(decoded),
            value,
            "observed-stream-full"
        );
    }
    {
        let value = ListCapabilitiesResponse {
            capabilities: vec![],
            node_usage: Some(CapabilityResourceUsage {
                scope: "node".into(),
                counters: BTreeMap::from([
                    ("stream_configuration_epoch".into(), 2_u64),
                    ("stream_stopped".into(), 0_u64),
                    ("stream_retired_generations".into(), 1_u64),
                ]),
                unavailable: vec![],
                stream_available_connection_slots: Some(3_u64),
                ..Default::default()
            }),
            state: "binding-plan-unavailable".into(),
            ..Default::default()
        };
        let encoded = control::ListCapabilitiesResponse::from(value.clone()).encode_to_vec();
        let decoded = control::ListCapabilitiesResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            ListCapabilitiesResponse::from(decoded),
            value,
            "observed-stream-available"
        );
    }
    {
        let value = CapabilityInspectionCeiling {
            operations: 0_u32,
            input_bytes: 18_446_744_073_709_551_615_u64,
            output_bytes: 0_u64,
            wall_time_millis: 18_446_744_073_709_551_615_u64,
        };
        let encoded = control::CapabilityInspectionCeiling::from(value.clone()).encode_to_vec();
        let decoded = control::CapabilityInspectionCeiling::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            CapabilityInspectionCeiling::from(decoded),
            value,
            "typed-ceiling-zero-and-max-not-grant"
        );
    }
    {
        let value = AuditAck {
            status: AuditAckStatus(1),
            ..Default::default()
        };
        let encoded = control::AuditAck::from(value.clone()).encode_to_vec();
        let decoded = control::AuditAck::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            AuditAck::from(decoded),
            value,
            "audit-durable-attempt-absent"
        );
    }
    {
        let value = AuditAck {
            status: AuditAckStatus(3),
            attempt_sequence: Some(0_u64),
        };
        let encoded = control::AuditAck::from(value.clone()).encode_to_vec();
        let decoded = control::AuditAck::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            AuditAck::from(decoded),
            value,
            "audit-unavailable-attempt-zero"
        );
    }
    {
        let value = AuditAck {
            status: AuditAckStatus(4),
            ..Default::default()
        };
        let encoded = control::AuditAck::from(value.clone()).encode_to_vec();
        let decoded = control::AuditAck::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            AuditAck::from(decoded),
            value,
            "audit-disabled-distinct-from-absence"
        );
    }
    {
        let value = PublicationRef {
            id: String::new(),
            tenant: "tenant-a".into(),
        };
        let encoded = control::PublicationRef::from(value.clone()).encode_to_vec();
        let decoded = control::PublicationRef::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            PublicationRef::from(decoded),
            value,
            "publication-reference-invalid-id"
        );
    }
    {
        let value = PublicationRef{id: "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111".into(), tenant: "tenant-b".into()};
        let encoded = control::PublicationRef::from(value.clone()).encode_to_vec();
        let decoded = control::PublicationRef::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            PublicationRef::from(decoded),
            value,
            "publication-reference-tenant-scope"
        );
    }
    {
        let value = InspectHttpTargetRequest{service: "service-a".into(), contract: "latent:web/application@0.1.0".into(), function: "handle".into(), route: Some("web".into()), revision_id: Some("revision-a".into()), publication: Some(PublicationRef{id: "publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb".into(), tenant: "tenant-a".into()}), routing_key: Some("reviewed-key".into()), include_preparation: true, maximum_wait_millis: 30_000_u64};
        let encoded = control::InspectHttpTargetRequest::from(value.clone()).encode_to_vec();
        let decoded = control::InspectHttpTargetRequest::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectHttpTargetRequest::from(decoded),
            value,
            "target-inspection-exact-bounded-publication-selector"
        );
    }
    {
        let value = InspectHttpTargetResponse{schema_version: 1_u32, tenant: "tenant-a".into(), service: "service-a".into(), contract: "latent:web/application@0.1.0".into(), function: "handle".into(), route: "web".into(), state: TargetObservationState(1), catalog_transaction: 18_446_744_073_709_551_615_u64, route_generation: 18_446_744_073_709_551_615_u64, binding_generation: 18_446_744_073_709_551_615_u64, policy_store_generation: Some(0_u64), candidates: vec![TargetCandidate{deployment_id: "deployment-a".into(), deployment_generation: 18_446_744_073_709_551_615_u64, revision_id: "revision-a".into(), component_digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(), publication: Some(PublicationRef{id: "publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb".into(), tenant: "tenant-a".into()}), requested_publication: Some(PublicationRef{id: "publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb".into(), tenant: "tenant-a".into()}), package_digest: Some("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into()), publication_generation: Some(18_446_744_073_709_551_615_u64), routing_weight: 100_u32, export_compatible: true, http_compatible: true, eligible: true, reasons: vec![TargetReason(1)], dependencies: vec![TargetDependency{capability: "latent:runtime/clocks@0.1.0".into(), state: "configured-current".into(), policy_identity_digest: "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee".into(), provider_configuration_epoch: 18_446_744_073_709_551_615_u64, binding: Some(TargetDependencyRevision{id: "binding-a".into(), digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(), revision: 18_446_744_073_709_551_615_u64}), policies: vec![TargetDependencyRevision{id: "policy-a".into(), digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(), revision: 0_u64}], provider_profile: "host-runtime-v1".into(), configuration_digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into()}], preparation: Some(TargetPreparation{state: TargetPreparationState(1), profile: Some(DiagnosticProfile(2)), engine_version: Some("wasmtime-42".into()), engine_configuration_digest: Some("blake3:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc".into()), target_triple: Some("x86_64-unknown-linux-gnu".into()), cpu_feature_set: Some("baseline".into()), sealed_metadata_fingerprint: Some("dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd".into()), import_count: Some(2_u64), function_count: Some(1_u64), hostcall_fuel: Some(18_446_744_073_709_551_615_u64), maximum_lifted_bytes: Some(67_108_864_u64), maximum_type_nodes: Some(65_536_u64), declared_budget: Some(ResourceBudget{cpu_fuel: 18_446_744_073_709_551_615_u64, memory_bytes: 18_446_744_073_709_551_615_u64, child_calls: 4_294_967_295_u32, outbound_requests: 0_u32, state_read_bytes: 18_446_744_073_709_551_615_u64, state_write_bytes: 0_u64, blob_read_bytes: 0_u64, blob_write_bytes: 0_u64, log_bytes: 0_u64, effect_count: 0_u32, wall_time_limit_millis: Some(0_u64)}), imports: vec!["latent:runtime/clocks@0.1.0".into()], exports: vec![PreparedTargetExport{contract: "latent:web/application@0.1.0".into(), function: "handle".into()}], type_imports: vec!["examples:java-http-domain/types@1.0.0".into()], ..Default::default()}), publication_kind: Some("capsule".into()), http_bindings: vec![InspectedHttpBinding{id: "trigger-a".into(), generation: 18_446_744_073_709_551_615_u64, selected_deployment_generation: 18_446_744_073_709_551_615_u64, state: "configured-current".into()}]}], selected_revision_id: Some("revision-a".into()), live_grants_checked: false};
        let encoded = control::InspectHttpTargetResponse::from(value.clone()).encode_to_vec();
        let decoded = control::InspectHttpTargetResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectHttpTargetResponse::from(decoded),
            value,
            "target-inspection-ready-keeps-full-width-owner-identities"
        );
    }
    {
        let value = InspectHttpTargetResponse {
            schema_version: 1_u32,
            tenant: "tenant-a".into(),
            service: "service-a".into(),
            contract: "domain:application/api@1.0.0".into(),
            function: "get".into(),
            route: "domain".into(),
            state: TargetObservationState(777),
            catalog_transaction: 0_u64,
            route_generation: 0_u64,
            binding_generation: 0_u64,
            candidates: vec![TargetCandidate {
                deployment_id: "deployment-a".into(),
                deployment_generation: 0_u64,
                revision_id: "revision-a".into(),
                component_digest:
                    "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".into(),
                routing_weight: 0_u32,
                export_compatible: false,
                http_compatible: false,
                eligible: false,
                reasons: vec![TargetReason(-2_147_483_648), TargetReason(778)],
                dependencies: vec![],
                preparation: Some(TargetPreparation {
                    state: TargetPreparationState(779),
                    diagnostic: Some(ActivationDiagnostic {
                        schema_version: 1_u32,
                        stage: DiagnosticStage(780),
                        reason: DiagnosticReason(781),
                        configured_bound: Some(0_u64),
                        calculated_requirement: Some(18_446_744_073_709_551_615_u64),
                        ..Default::default()
                    }),
                    imports: vec![],
                    exports: vec![],
                    type_imports: vec![],
                    ..Default::default()
                }),
                http_bindings: vec![],
                ..Default::default()
            }],
            live_grants_checked: false,
            ..Default::default()
        };
        let encoded = control::InspectHttpTargetResponse::from(value.clone()).encode_to_vec();
        let decoded = control::InspectHttpTargetResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectHttpTargetResponse::from(decoded),
            value,
            "target-inspection-future-states-remain-descriptive"
        );
    }
    {
        let value = InspectActivationTreeResponse{schema_version: 1_u32, nodes: vec![ActivationTreeNode{activation_id: "original-command".into(), root_activation_id: "original-command".into(), phase: "running".into(), last_updated_unix_millis: 0_u64, principal_kind: "user".into(), granted_budget: Some(ResourceBudget{cpu_fuel: 0_u64, memory_bytes: 0_u64, child_calls: 0_u32, outbound_requests: 0_u32, state_read_bytes: 0_u64, state_write_bytes: 18_446_744_073_709_551_615_u64, blob_read_bytes: 0_u64, blob_write_bytes: 0_u64, log_bytes: 0_u64, effect_count: 2_u32, ..Default::default()}), diagnostic_is_terminal: false, target_service: "examples/aggregate".into(), received_at_unix_millis: 1_000_u64, transaction_staging: Some(TransactionStagingWitness{schema_version: 1_u32, activation_serial: 18_446_744_073_709_551_615_u64, command_id: "1111111111111111111111111111111111111111111111111111111111111111".into(), attempt_id: "2222222222222222222222222222222222222222222222222222222222222222".into(), transaction_id: "3333333333333333333333333333333333333333333333333333333333333333".into(), publication_id: "publication:sha256:4444444444444444444444444444444444444444444444444444444444444444".into(), staged_mutations: 2_u32, captured_intents: 2_u32, state_write_bytes: 18_446_744_073_709_551_615_u64, observed_at_unix_millis: 18_446_744_073_709_551_615_u64}), ..Default::default()}], page: Some(PageResponse{..Default::default()}), history_available: true, cursor_expired: false, retained_history_only: true};
        let encoded = control::InspectActivationTreeResponse::from(value.clone()).encode_to_vec();
        let decoded = control::InspectActivationTreeResponse::decode(encoded.as_slice()).unwrap();
        assert_eq!(
            InspectActivationTreeResponse::from(decoded),
            value,
            "activation-tree-original-captured-intent-witness"
        );
    }
    println!("shared protobuf model vectors: 68");
}
