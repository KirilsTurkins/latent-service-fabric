use super::*;
use crate::broker::{
    http::HTTP_CAPABILITY,
    network::{STREAM_CAPABILITY, STREAM_PROFILE},
    streaming_http::{PHASE_TIMING_CAPABILITY, STREAMING_HTTP_CAPABILITY},
};
use latent_policy::capability::RecordKind;
use serde_json::json;
use std::time::Instant;

fn network_plan(
    fixture: &Fixture,
    capability: &str,
    profile: &str,
    operation: &str,
) -> (ProviderRegistration, Arc<CompiledCapabilityPlan>) {
    let digest = format!("sha256:{}", "3".repeat(64));
    let registration = fixture
        .broker
        .register_provider(ProviderConfiguration {
            capability,
            profile,
            configuration_digest: &digest,
            configuration_epoch: 1,
            restriction_json: br#"{"operations":[]}"#,
            minimum_call_charges: &[],
        })
        .unwrap();
    let resources = if capability == STREAM_CAPABILITY {
        json!({"kind":"stream","endpoints":[{"host":"api.example","port":443,"transport":"tcp"}]})
    } else {
        json!({"kind":"http","origins":[{"scheme":"https","host":"api.example","port":443}],
            "methods":["GET"],"paths":["/ready"],"pathPrefixes":[]})
    };
    install_fixture_document(
        &fixture.policies,
        "network-rule",
        RecordKind::Policy,
        &json!({
            "formatVersion":1,"tenant":"a","rules":[{
                "id":"network","effect":"allow","principals":[{"kind":"user","subject":"alice"}],
                "services":["echo"],"publications":[fixture.publication.publication().as_str()],
                "capability":capability,"operations":[operation],"resources":resources,
                "ceiling":{"operations":1,"inputBytes":128,"outputBytes":256,"wallTimeMillis":5000}
            }]
        }),
    );
    install_fixture_document(
        &fixture.policies,
        "network-binding",
        RecordKind::ProviderBinding,
        &json!({
            "formatVersion":1,"tenant":"a","capability":capability,"providerProfile":profile,
            "configurationDigest":digest,"configurationEpoch":1,"restriction":{"operations":[]}
        }),
    );
    let plan = fixture
        .broker
        .compile_invocation_plan(
            &fixture.revision,
            Some(&latent_core::DeploymentId("echo-deployment".into())),
            &[CapabilityBindingSpec {
                definition_digest: Some(&latent_artifacts::package::artifact_blob_digest(
                    b"network binding",
                )),
                provider: &registration.reference(),
                imported_operations: &[operation.into()],
                policy_ids: &["network-rule".into()],
                provider_binding_id: "network-binding",
                deployment_restriction_json: br#"{"operations":[]}"#,
            }],
            &fixture.publication,
            &[],
            &[],
            &[],
            None,
            Instant::now() + Duration::from_secs(10),
        )
        .unwrap();
    (registration, plan)
}

#[test]
fn only_stateless_sessions_admit_immediate_network_provider_plans() {
    for (capability, profile, operation) in [
        (STREAM_CAPABILITY, STREAM_PROFILE, "connect"),
        (HTTP_CAPABILITY, "bounded-http-v1", "send"),
        (
            STREAMING_HTTP_CAPABILITY,
            "bounded-streaming-http-identity-v1",
            "open",
        ),
        (
            PHASE_TIMING_CAPABILITY,
            "bounded-streaming-http-phase-timing-v1",
            "open",
        ),
    ] {
        let fixture = Fixture::new(CapabilityBrokerLimits::default());
        let (_provider, plan) = network_plan(&fixture, capability, profile, operation);
        let (mut stateless, control) = fixture.request("network");
        stateless.imports = vec![scoped_import(capability)];
        let ordinary = fixture
            .broker
            .open_session(plan.clone(), &stateless, &control, &fixture.publication)
            .unwrap();
        ordinary.close();
        drop(ordinary);

        let (mut strict, owner) = selected(&fixture);
        strict.imports[0] = scoped_import(capability);
        let before = owner.original.budget.host_memory_bytes();
        for imports in [strict.imports.clone(), vec![scoped_import(capability)]] {
            strict.imports = imports;
            let result =
                fixture
                    .broker
                    .open_session(plan.clone(), &strict, &owner, &fixture.publication);
            assert!(
                matches!(result, Err(error) if error.code == latent_core::PlatformErrorCode::PermissionDenied),
                "{capability}"
            );
            assert_eq!(owner.original.budget.host_memory_bytes(), before);
            assert_eq!(owner.original.budget.outstanding_reservations(), 0);
        }
    }
}
