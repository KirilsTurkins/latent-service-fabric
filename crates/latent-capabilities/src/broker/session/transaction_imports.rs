//! Scoped state imports are owned by the original transaction, not a provider plan.

use latent_core::transaction_contract::RESULT_PAYLOAD_RETENTION;
use latent_core::{ActivationBudget, BudgetProfile};
use latent_executor::{ExecutionCancellation, ExecutionRequest};

use super::CompiledCapabilityPlan;
use crate::broker::{
    blob::{BLOB_CAPABILITY, LOCAL_BLOB_PROFILE},
    http::HTTP_CAPABILITY,
    network::STREAM_CAPABILITY,
    streaming_http::{PHASE_TIMING_CAPABILITY, STREAMING_HTTP_CAPABILITY},
};
use crate::namespace::{INTENT_CONTRACT, STATE_CONTRACT};

pub(super) fn matches<D>(
    plan: &CompiledCapabilityPlan,
    request: &ExecutionRequest<D>,
    web_projection: bool,
    cancellation: &dyn ExecutionCancellation,
    budget: &ActivationBudget,
) -> bool {
    let host = cancellation.transaction_host();
    // A selected transaction may describe buffered HTTP for a typed denial.
    // None of the network interfaces may bind an immediate-effect provider.
    if host.is_some()
        && plan.bindings.iter().any(|binding| {
            matches!(
                binding.provider.capability.as_str(),
                HTTP_CAPABILITY
                    | STREAM_CAPABILITY
                    | STREAMING_HTTP_CAPABILITY
                    | PHASE_TIMING_CAPABILITY
            )
        })
    {
        return false;
    }
    if !request.imports.iter().any(|import| {
        matches!(
            import.contract.as_str(),
            STATE_CONTRACT | INTENT_CONTRACT | RESULT_PAYLOAD_RETENTION
        )
    }) {
        return super::imports_match(plan, request, web_projection);
    }
    let scoped = |name: &str| {
        matches!(
            name,
            STATE_CONTRACT | INTENT_CONTRACT | HTTP_CAPABILITY | RESULT_PAYLOAD_RETENTION
        )
    };
    let count = request
        .imports
        .iter()
        .filter(|import| scoped(&import.contract))
        .count();
    let Some(host) = host else {
        return false;
    };
    if web_projection
        || budget.profile() != BudgetProfile::Phase4
        || host.activation_id() != &request.activation.activation_id
        || !host.budget().is_same_instance(budget)
        || request.activation.parent_activation_id.is_some()
        || budget.granted().child_calls != 0
        || budget.granted().outbound_requests != 0
        || plan.bindings.iter().any(|binding| {
            binding.provider.capability == BLOB_CAPABILITY
                && (binding.provider.profile != LOCAL_BLOB_PROFILE
                    || binding.deployment.operations.as_slice() != ["open"]
                    || !binding
                        .operations
                        .iter()
                        .any(|operation| operation == "open"))
        })
        || plan.bindings.iter().any(|binding| {
            matches!(
                binding.provider.capability.as_str(),
                STATE_CONTRACT | INTENT_CONTRACT | RESULT_PAYLOAD_RETENTION
            )
        })
        || ![
            STATE_CONTRACT,
            INTENT_CONTRACT,
            HTTP_CAPABILITY,
            RESULT_PAYLOAD_RETENTION,
        ]
        .iter()
        .all(|contract| {
            let imports = request
                .imports
                .iter()
                .filter(|import| import.contract == *contract);
            imports.clone().count() <= 1
                && imports.into_iter().all(|import| {
                    import.capability.0 == *contract && !import.opaque_handle.is_empty()
                })
        })
        || !request
            .imports
            .iter()
            .any(|import| import.contract == STATE_CONTRACT)
        || (request
            .imports
            .iter()
            .any(|import| import.contract == RESULT_PAYLOAD_RETENTION)
            && !plan
                .bindings
                .iter()
                .any(|binding| binding.provider.capability == BLOB_CAPABILITY))
    {
        return false;
    }
    // Every ordinary import still matches one original sealed provider binding.
    // Descriptive transaction imports grant no state or staging call themselves.
    request.imports.len() == plan.bindings.len() + count
        && plan.bindings.iter().all(|binding| {
            request
                .imports
                .iter()
                .filter(|import| {
                    import.contract == binding.provider.capability
                        && import.capability.0 == binding.provider.capability
                })
                .count()
                == 1
        })
}
