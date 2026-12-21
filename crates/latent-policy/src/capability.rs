//! Bounded capability policy language and tenant-scoped authorization ownership.
//!
//! Descriptive manifests and explanations are not execution permission. The
//! configured policy owner must issue and recheck a sealed admission decision.

mod binding;
mod control;
mod language;
mod narrowing;
mod resource_request;
mod resources;
mod store;
#[cfg(test)]
mod tests;

pub use binding::ProviderBinding;
pub use control::{PolicyControlHandle, PolicyWorkPermit};
pub use language::{CapabilityPolicy, PrincipalClass};
pub use narrowing::GrantRestriction;
pub use resource_request::ResourceRequest;
pub use resources::{
    CapabilityCeiling, HttpOrigin, RecoveryScopeKind, ResourceConstraint, ResourceTarget,
    StateResourceScope, StreamEndpoint, StreamTransport,
};
pub use store::{
    CallRestrictions, CapabilityPolicyRevision, EvaluationInput, Explanation, OwnedPolicyDecision,
    PolicySnapshot, PolicySnapshotState, SealedPolicyDecision,
};
pub use store::{
    MutationRequest, OperationReceipt, PolicyControlGeneration, PolicyPage, PolicyPageRequest,
    PolicyRead, PolicyReadLease, PolicyStore, PolicyStoreLimits, RecordKind, RecordView,
};

use latent_core::{PlatformError, PlatformErrorCode};

pub const LANGUAGE: &str = "lsf-capability-policy-v1";
pub const PROVIDER_BINDING_LANGUAGE: &str = "lsf-provider-binding-v1";
pub const MAX_DOCUMENT_BYTES: usize = 64 * 1024;
pub const MAX_RULES: usize = 64;
pub const MAX_SET_ENTRIES: usize = 16;

fn invalid() -> PlatformError {
    error(
        PlatformErrorCode::InvalidArgument,
        "capability-policy-invalid",
    )
}
fn error(code: PlatformErrorCode, message: &'static str) -> PlatformError {
    PlatformError {
        code,
        message: message.into(),
        retryable: false,
        details: Vec::new(),
    }
}
fn capacity() -> PlatformError {
    error(
        PlatformErrorCode::ResourceExhausted,
        "capability-policy-capacity",
    )
}
fn unavailable() -> PlatformError {
    error(
        PlatformErrorCode::Unavailable,
        "capability-policy-unavailable",
    )
}
fn denied() -> PlatformError {
    error(
        PlatformErrorCode::PermissionDenied,
        "capability-policy-denied",
    )
}

fn preflight(bytes: &[u8]) -> Result<(), PlatformError> {
    crate::supply_chain::json::preflight(bytes, MAX_DOCUMENT_BYTES).map_err(|_| invalid())
}

fn identifier(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 256
        && value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || b"-_.:/@".contains(&byte))
}

#[cfg(test)]
#[test]
fn bounded_unique_rejects_late_repeats_and_extra_values() {
    let mut ids: Vec<_> = (0..MAX_SET_ENTRIES).collect();
    assert!(unique(&ids, |_| true));
    assert!(!unique(&ids, |v| *v != 3));
    ids.reverse();
    assert!(unique(&ids, |_| true));
    ids.push(MAX_SET_ENTRIES);
    assert!(!unique(&ids, |_| true));
    ids.pop();
    ids[MAX_SET_ENTRIES - 1] = ids[0];
    assert!(!unique(&ids, |_| true));
}

fn unique<T: Ord>(values: &[T], validate: impl Fn(&T) -> bool) -> bool {
    // At most sixteen entries, usually one to four. Check the borrowed
    // slice directly on every admission without building temporary trees.
    const _: () = assert!(MAX_SET_ENTRIES <= 16);
    values.len() <= MAX_SET_ENTRIES
        && values.iter().all(validate)
        && values
            .iter()
            .enumerate()
            .all(|(i, value)| !values[..i].contains(value))
}

fn publication(value: &str) -> bool {
    latent_core::PublicationId::is_canonical(value)
}

// Runtime and Phase 4 policies are explicit opt-ins. Their exact contracts and
// typed scopes do not extend the default stateless linker or guest authority.
fn supported_contract(value: &str) -> bool {
    latent_core::PHASE3_HOST_ABI_CURRENT
        .interface(value)
        .is_some()
        || value == latent_core::activation_runtime::CAPABILITY
        || value == "latent:runtime-native/threads@0.1.0"
        || value == "latent:http/phase-timing@0.4.0"
        || matches!(
            value,
            "latent:state/key-value@0.2.0" | "latent:intents/staging@0.1.0"
        )
}

fn operation(contract: &str, name: &str) -> bool {
    let operations: &[&str] = match contract {
        "latent:context/context@0.1.0" => &[
            "activation-id",
            "root-activation-id",
            "parent-activation-id",
            "principal",
            "trace",
            "deadline-unix-millis",
            "remaining-budget",
            "metadata",
        ],
        "latent:log/log@0.1.0" => &["write"],
        "latent:clock/monotonic@0.1.0" => &["now-nanos"],
        "latent:clock/wall@0.1.0" => &["now-unix-millis"],
        "latent:runtime/activation@0.1.0" => &[
            "register",
            "park",
            "wake",
            "settle",
            "close",
            "observe",
            "wait-for",
            "wait-until",
            "timer-start",
            "timer-next",
            "timer-stop",
        ],
        "latent:runtime-native/threads@0.1.0" => &["start"],
        "latent:random/random@0.1.0" => &["bytes", "u64-value"],
        "latent:blob/blob@0.2.0" => &[
            "create",
            "open",
            "write",
            "read",
            "seal",
            "close",
            "chunk-bytes",
        ],
        "latent:blob/blob@0.1.0" => &["create", "open", "write", "read", "seal", "close"],
        "latent:secrets/reader@0.1.0" => &["read"],
        "latent:events/publisher@0.2.0" => &["publish"],
        "latent:http/client@0.2.0" => &["send"],
        "latent:network/streams@0.1.0" => &[
            "connect",
            "resolve-ipv4",
            "read",
            "write",
            "ready",
            "chunk-bytes",
            "inspect",
            "shutdown",
            "close",
        ],
        "latent:http/streaming@0.3.0" | "latent:http/phase-timing@0.4.0" => &[
            "open",
            "write",
            "finish",
            "read",
            "chunk-bytes",
            "trailers",
            "abort-upload",
            "abort-body",
        ],
        "latent:telemetry/custom@0.1.0" => &["emit-metric"],
        "latent:service/invoke@0.1.0" => &["call"],
        "latent:state/key-value@0.2.0" => return state_operation(name),
        "latent:intents/staging@0.1.0" => &["stage"],
        _ => return false,
    };
    operations.contains(&name)
}

// Match by length and literal instead of walking the entire state vocabulary
// for every imported operation and restriction in a live policy evaluation.
fn state_operation(name: &str) -> bool {
    matches!(
        name,
        "acquire-command"
            | "acquire-query"
            | "info"
            | "query-info"
            | "get"
            | "get-query"
            | "scan"
            | "scan-query"
            | "describe-page"
            | "page-next"
            | "put"
            | "delete"
            // Host domain operations use the same current policy intersection;
            // these labels do not add guest WIT functions or constructors.
            | "commit"
            | "read-result"
            | "read-delegated-result"
            | "inspect-effect"
            | "cancel-command"
            | "namespace-create"
            | "namespace-inspect"
            | "namespace-list"
            | "namespace-quiesce"
            | "namespace-retire"
            | "namespace-destroy"
            | "namespace-recreate"
            | "namespace-snapshot"
            | "namespace-inspect-restore"
            | "namespace-restore"
            | "namespace-schema-migrate"
            | "namespace-review-recovery"
            | "namespace-enroll-inbox-source"
            | "namespace-resume"
            | "effect-plan"
            | "effect-reconcile"
            | "effect-redrive"
            | "effect-terminate"
            | "state-checkpoint"
            | "purge-expired-payload"
            | "reclaim-retired-payload"
    )
}
