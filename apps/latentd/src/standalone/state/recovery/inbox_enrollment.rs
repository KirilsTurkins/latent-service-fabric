//! Protected trigger enrollment, inspection, and settlement review.

use super::{
    authority::{Authority, NativeProfile},
    operation::{inspect_checkpoint_with_payloads, RecoveryOwners},
    request::{Action, InboxAbort, NativeRecoveryRequest},
    selection::{capture_current, RecoverySource},
};
use crate::{
    config::{state::StateSettings, NodeSettings},
    standalone::{effects::ProtectedEffectClock, state::StateBootstrap},
};
use latent_capabilities::namespace::{CallerScope, RecoverySelection};
use latent_commit::atomic::{
    inspect_inbox_delivery_status, AtomicError, CommandTime, InboxDeliveryInspection,
    InboxDeliveryStatus, InboxPoisonDecision, InboxPoisonRequest, InboxPoisonReview,
    InboxRetention, Outcome, PreparedInboxPoisonReview,
};
use latent_control_store::DeploymentStore;
use latent_core::{
    native_capacity::{NativeBufferClass, NativeReservation},
    DeploymentId, InvocationPrincipal, PlatformError, PlatformErrorCode, StateNamespaceId,
};
use latent_effects::dispatch_store::DispatchCatalog;
use latent_manifest::TransactionOperationMode;
use latent_state::{
    embedded::{ReadView, StoreError},
    inbox_scope::{InboxScope, PreparedInboxScope},
    protected_store::{ProtectedCheckpoint, ProtectedStoreError, ProtectedStoreOwner},
    recovery::namespace_resume::NamespaceRecoveryView,
    store_identity::ExternalCheckpoint,
    store_io::StoreIoKind,
};
use std::sync::Arc;

struct ApprovedSource {
    scope: InboxScope,
    source: Arc<RecoverySource>,
    trigger_recovery_scope: String,
    authority: Authority,
    purpose: &'static str,
}

impl ApprovedSource {
    fn check(&self) -> Result<(), StoreError> {
        self.authority.with_current_dependencies(
            self.purpose,
            std::slice::from_ref(self.source.publication()),
            || super::super::validation::live(&self.source.original),
        )
    }

    fn observe(&self, view: &ReadView) -> Result<(Vec<u8>, bool), StoreError> {
        self.check()?;
        let current = NamespaceRecoveryView::capture(
            view,
            &self.source.target().tenant,
            &StateNamespaceId(self.scope.namespace.clone()),
        )?;
        if current.namespace.version.incarnation != self.scope.incarnation
            || current.namespace.state_schema != self.source.asset.get().declaration().state_schema
        {
            return Err(StoreError::Conflict);
        }
        let plan = PreparedInboxScope::prepare(view, &self.scope)?;
        Ok((current.view_token()?, plan.existing()))
    }
}

#[expect(
    clippy::too_many_arguments,
    clippy::too_many_lines,
    reason = "The before and after inventory checks retain their original offline owners through enrollment"
)]
pub(super) async fn run(
    settings: &NodeSettings,
    state: &StateSettings,
    principal: &InvocationPrincipal,
    request: &NativeRecoveryRequest,
    owners: &RecoveryOwners<'_>,
    store: &ProtectedStoreOwner,
    bootstrap: &StateBootstrap,
    original: &Arc<NativeReservation>,
) -> Result<serde_json::Value, PlatformError> {
    if !request.decoder_sources.is_empty() {
        return Err(super::denied());
    }
    super::operation::require_installed_marker(store, state, original).await?;
    let payloads = bootstrap
        .local_payload_selection
        .as_deref()
        .and_then(super::super::store::LocalPayloadSelection::inventory_payloads);
    let (checkpoint, floor) =
        inspect_checkpoint_with_payloads(store, state, original, payloads.as_ref()).await?;
    let clock = ProtectedEffectClock::admit(
        Arc::clone(&owners.clock),
        Arc::clone(&owners.supply_chain),
        Some(&floor),
    )?;
    let (approved, binding) = select(
        settings,
        state,
        principal,
        request,
        owners,
        store,
        bootstrap,
        original,
        Arc::clone(&clock),
    )
    .await?;
    let approved = Arc::new(approved);
    let scope_digest = approved.scope.input_binding().map_err(store_error)?;
    match &request.request {
        Action::EnrollInboxSource {
            expected_scope,
            expected_view,
            expected_checkpoint_generation,
            ..
        } => {
            if expected_scope != &scope_digest
                || floor.generation() != *expected_checkpoint_generation
            {
                return Err(store_error(StoreError::Conflict));
            }
            let before = Arc::clone(&approved);
            let after = Arc::clone(&approved);
            let identity = state.store_identity.clone();
            let after_identity = identity.clone();
            let quotas = super::super::validation::quotas(state);
            let after_quotas = quotas.clone();
            let before_payloads = payloads.clone();
            let expected_view = expected_view.clone();
            let job = store
                .enroll_inbox_source(
                    checkpoint,
                    floor,
                    approved.scope.clone(),
                    Arc::clone(original),
                    crate::config::state::STARTUP_VALIDATOR_BYTES,
                    DispatchCatalog::checkpoint,
                    move |view| {
                        let (current, existing) = before.observe(view)?;
                        if existing || current != expected_view {
                            return Err(StoreError::Conflict);
                        }
                        super::super::validation::validate_offline_inventory(
                            view,
                            &identity,
                            &quotas,
                            &before.source.original,
                            before_payloads.as_ref(),
                        )
                    },
                    move |view, initial| {
                        super::super::validation::validate_offline_inventory_addition(
                            view,
                            &after_identity,
                            &after_quotas,
                            &after.source.original,
                            &after.scope,
                            initial,
                            payloads.as_ref(),
                        )
                    },
                    move || approved.check(),
                )
                .map_err(protected_error)?;
            let (checkpoint, enrolled) = job.await.map_err(|_| uncertain())?;
            checkpoint.retire().await;
            let enrolled = enrolled.map_err(protected_error)?;
            Ok(serde_json::json!({
                "action": "enroll-inbox-source",
                "binding": binding,
                "inputBinding": scope_digest,
                "checkpointGeneration": enrolled.generation(),
                "enrolled": true,
            }))
        }
        Action::ReviewInboxPoison {
            operation_id,
            expected_scope,
            expected_view,
            expected_checkpoint_generation,
            expected_abort,
            ..
        } => {
            let result = if expected_scope != &scope_digest
                || floor.generation() != *expected_checkpoint_generation
            {
                Err(poison_error(AtomicError::Conflict))
            } else {
                review_poison(
                    store,
                    original,
                    Arc::clone(&approved),
                    clock,
                    expected_abort,
                    expected_view,
                    *expected_checkpoint_generation,
                    operation_id,
                    &principal.subject,
                )
                .await
            };
            checkpoint.retire().await;
            let review = result?;
            Ok(serde_json::json!({
                "action": "review-inbox-poison",
                "operationId": operation_id,
                "binding": binding,
                "inputBinding": scope_digest,
                "checkpointGeneration": floor.generation(),
                "selectedDelivery": {
                    "streamSequence": expected_abort.stream_sequence.to_string(),
                    "history": "reviewed-poison",
                    "poisonReview": review_report(review),
                },
            }))
        }
        action => {
            Box::pin(inspect_source(
                settings,
                action,
                owners,
                store,
                bootstrap,
                original,
                checkpoint,
                &floor,
                approved,
                binding,
                scope_digest,
            ))
            .await
        }
    }
}

#[expect(
    clippy::too_many_arguments,
    reason = "The original custody and the exact reviewed request remain separate"
)]
async fn review_poison(
    store: &ProtectedStoreOwner,
    original: &Arc<NativeReservation>,
    approved: Arc<ApprovedSource>,
    clock: Arc<ProtectedEffectClock>,
    abort: &InboxAbort,
    expected_view: &[u8],
    checkpoint_generation: u64,
    operation_id: &str,
    reviewer: &str,
) -> Result<InboxPoisonReview, PlatformError> {
    const WORK_BYTES: u64 = 512 * 1024;
    let permit = original
        .reserve_buffer(NativeBufferClass::Work, WORK_BYTES)
        .map_err(|_| super::capacity())?;
    let selector = abort.selector()?;
    let sequence = abort.stream_sequence;
    let expected_view = expected_view.to_vec();
    let operation_id = operation_id.to_owned();
    let reviewer = reviewer.to_owned();
    let keeper = Arc::clone(original);
    let job = store
        .with_store_retaining(
            StoreIoKind::RecoveryWrite,
            WORK_BYTES,
            keeper,
            move |engine| {
                let _permit = permit;
                let view = engine.snapshot()?;
                let (_, enrolled) = approved.observe(&view)?;
                if !enrolled {
                    return Err(StoreError::Conflict);
                }
                let sample = clock.sample().map_err(|_| StoreError::Unavailable)?;
                let plan = PreparedInboxPoisonReview::prepare(
                    &view,
                    &InboxPoisonRequest {
                        scope: &approved.scope,
                        operation: &approved.source.target().function.0,
                        recovery_scope: &approved.trigger_recovery_scope,
                        sequence,
                        expected_abort: selector,
                        expected_view: &expected_view,
                        checkpoint_generation,
                        review_operation_id: &operation_id,
                        reviewer: &reviewer,
                    },
                    CommandTime {
                        unix_millis: sample.unix_millis(),
                        continuity_proven: true,
                    },
                    |record| {
                        approved.check()?;
                        if record.is_some_and(|record| {
                            let source = record.source();
                            source.input_format != super::catalog::VALUES
                                || source.result_format != super::catalog::VALUES
                                || !approved.source.recognizes_command_source(source)
                        }) {
                            return Err(AtomicError::UnsupportedFormat);
                        }
                        Ok(())
                    },
                );
                drop(view);
                let result = plan.and_then(|decision| match decision {
                    InboxPoisonDecision::AlreadyReviewed(review) => {
                        approved.check()?;
                        Ok(review)
                    }
                    InboxPoisonDecision::Prepared(plan) => plan.publish(engine, || {
                        approved.check()?;
                        let sample = clock.sample().map_err(|_| AtomicError::Unavailable)?;
                        Ok(CommandTime {
                            unix_millis: sample.unix_millis(),
                            continuity_proven: true,
                        })
                    }),
                });
                match result {
                    Err(AtomicError::Corrupt) => Err(StoreError::Corrupt),
                    result => Ok(result),
                }
            },
        )
        .map_err(protected_error)?;
    job.await
        .map_err(|_| uncertain())?
        .map_err(protected_error)?
        .map_err(poison_error)
}

fn poison_error(error: AtomicError) -> PlatformError {
    match error {
        AtomicError::Conflict => crate::standalone::error(
            PlatformErrorCode::StateConflict,
            "inbox-poison-review-precondition",
        ),
        AtomicError::Invalid => crate::standalone::error(
            PlatformErrorCode::InvalidArgument,
            "inbox-invalid-input-proof-required",
        ),
        AtomicError::Expired => crate::standalone::error(
            PlatformErrorCode::StateConflict,
            "inbox-poison-review-expired",
        ),
        AtomicError::Limit => super::capacity(),
        AtomicError::RecoveryRequired => uncertain(),
        AtomicError::Unavailable | AtomicError::Corrupt | AtomicError::UnsupportedFormat => {
            super::super::unavailable()
        }
        _ => super::denied(),
    }
}

#[expect(
    clippy::too_many_arguments,
    reason = "Carry the original offline owners"
)]
async fn inspect_source(
    settings: &NodeSettings,
    action: &Action,
    owners: &RecoveryOwners<'_>,
    store: &ProtectedStoreOwner,
    bootstrap: &StateBootstrap,
    original: &Arc<NativeReservation>,
    checkpoint: ProtectedCheckpoint,
    floor: &ExternalCheckpoint,
    approved: Arc<ApprovedSource>,
    binding: String,
    scope_digest: String,
) -> Result<serde_json::Value, PlatformError> {
    let (action_name, selected_sequence) = match action {
        Action::InspectInboxBroker {
            stream_sequence, ..
        } => ("inspect-inbox-broker", *stream_sequence),
        Action::InspectInboxDelivery {
            stream_sequence, ..
        } => ("inspect-inbox-delivery", Some(*stream_sequence)),
        Action::InspectInboxSource { .. } => ("inspect-inbox-source", None),
        _ => return Err(super::denied()),
    };
    let broker = if matches!(action, Action::InspectInboxBroker { .. }) {
        approved.check().map_err(store_error)?;
        let provider = owners.providers.ok_or_else(super::denied)?;
        let installation = settings
            .transactional_triggers
            .as_ref()
            .ok_or_else(super::denied)?;
        Some(
            provider
                .inspect_incoming(
                    installation,
                    &approved.scope.tenant,
                    &binding,
                    bootstrap.deadline,
                )
                .await?,
        )
    } else {
        None
    };
    let sequence = selected_sequence.or_else(|| {
        broker
            .as_ref()
            .map(latent_nats::triggers::BrokerInputProgress::delivered_stream_sequence)
    });
    let observed = Arc::clone(&approved);
    let keeper = Arc::clone(original);
    let job = store
        .with_store_retaining(
            StoreIoKind::RecoveryRead,
            512 * 1024,
            keeper,
            move |engine| {
                let view = engine.snapshot()?;
                let (token, existing) = observed.observe(&view)?;
                let history = sequence
                    .map(|sequence| delivery_history(&view, &observed, existing, sequence))
                    .transpose()?;
                Ok((token, existing, history))
            },
        )
        .map_err(protected_error)?;
    let result = job.await;
    checkpoint.retire().await;
    let (view, existing, history) = result
        .map_err(|_| super::super::unavailable())?
        .map_err(protected_error)?;
    approved.check().map_err(store_error)?;
    let mut report = serde_json::json!({
        "action": action_name,
        "binding": binding,
        "inputBinding": scope_digest,
        "checkpointGeneration": floor.generation(),
        "view": view,
        "enrolled": existing,
    });
    if let Some(history) = history {
        report_delivery(&mut report, selected_sequence, history);
    }
    if let Some(broker) = broker {
        if let Some(sequence) = selected_sequence {
            report["selectedDelivery"]["streamPosition"] = broker.stream_position(sequence).into();
        }
        report["brokerProgress"] = serde_json::to_value(broker).map_err(|_| super::denied())?;
    }
    Ok(report)
}

fn report_delivery(
    report: &mut serde_json::Value,
    selected_sequence: Option<u64>,
    history: DeliveryHistory,
) {
    let DeliveryHistory {
        disposition,
        abort,
        review,
        retention,
    } = history;
    if let Some(sequence) = selected_sequence {
        let mut selected = serde_json::json!({
            "streamSequence": sequence.to_string(),
            "history": disposition,
        });
        if let Some(abort) = abort {
            selected["abort"] = abort;
        }
        if let Some(review) = review {
            selected["poisonReview"] = review_report(review);
        }
        if let Some(retention) = retention {
            selected["retention"] = retention_report(retention);
        }
        report["selectedDelivery"] = selected;
    } else {
        report["latestDeliveryHistory"] = disposition.into();
        if let Some(retention) = retention {
            report["latestDeliveryRetention"] = retention_report(retention);
        }
        if let Some(abort) = abort {
            report["latestDeliveryAbort"] = abort;
        }
        if let Some(review) = review {
            report["latestDeliveryPoisonReview"] = review_report(review);
        }
    }
}

fn review_report(review: InboxPoisonReview) -> serde_json::Value {
    serde_json::json!({
        "operationDigest": review.operation().hex(),
        "reviewedAtUnixMillis": review.reviewed_at().to_string(),
    })
}

fn retention_report(retention: InboxRetention) -> serde_json::Value {
    serde_json::json!({
        "attemptGeneration": retention.attempt_generation.to_string(),
        "resultExpiresAtUnixMillis": retention.result_expires.to_string(),
        "identityExpiresAtUnixMillis": retention.identity_expires.to_string(),
        "effectCount": retention.effect_count.to_string(),
    })
}

struct DeliveryHistory {
    disposition: &'static str,
    abort: Option<serde_json::Value>,
    review: Option<InboxPoisonReview>,
    retention: Option<InboxRetention>,
}

impl DeliveryHistory {
    fn absent(disposition: &'static str) -> Self {
        Self {
            disposition,
            abort: None,
            review: None,
            retention: None,
        }
    }
}

fn delivery_history(
    view: &ReadView,
    approved: &ApprovedSource,
    enrolled: bool,
    sequence: u64,
) -> Result<DeliveryHistory, StoreError> {
    if !enrolled {
        return Ok(DeliveryHistory::absent("not-enrolled"));
    }
    if sequence == 0 {
        return Ok(DeliveryHistory::absent("not-yet-delivered"));
    }
    let observed = inspect_inbox_delivery_status(
        view,
        &approved.scope,
        &approved.source.target().function.0,
        &approved.trigger_recovery_scope,
        sequence,
    )?;
    let InboxDeliveryInspection {
        retention,
        outcome,
        abort,
        poison_review,
    } = match observed {
        Some(InboxDeliveryStatus::Retained(delivery)) => delivery,
        Some(InboxDeliveryStatus::Expired) => {
            return Ok(DeliveryHistory::absent("retention-expired"))
        }
        None => return Ok(DeliveryHistory::absent("unconfirmed")),
    };
    let disposition = match outcome {
        Outcome::Committed => "retained-commit",
        Outcome::Rejected => "retained-rejection",
        Outcome::Pending => "retained-pending",
        Outcome::Aborted if poison_review.is_some() => "reviewed-poison",
        Outcome::Aborted => "retained-technical-abort",
    };
    let abort = abort.map(|abort| {
        serde_json::json!({
            "streamSequence": sequence.to_string(),
            "commandId": abort.command.hex(),
            "attemptGeneration": abort.attempt_generation.to_string(),
            "transactionId": abort.transaction.hex(),
            "ownerFence": abort.owner_fence.hex(),
        })
    });
    Ok(DeliveryHistory {
        disposition,
        abort,
        review: poison_review,
        retention: Some(retention),
    })
}

#[expect(
    clippy::too_many_arguments,
    clippy::too_many_lines,
    reason = "Use the original offline policy and artifact owners"
)]
async fn select(
    settings: &NodeSettings,
    state: &StateSettings,
    principal: &InvocationPrincipal,
    request: &NativeRecoveryRequest,
    owners: &RecoveryOwners<'_>,
    store: &ProtectedStoreOwner,
    bootstrap: &StateBootstrap,
    original: &Arc<NativeReservation>,
    clock: Arc<ProtectedEffectClock>,
) -> Result<(ApprovedSource, String), PlatformError> {
    let installation = settings
        .transactional_triggers
        .as_ref()
        .ok_or_else(super::denied)?;
    let binding_id = request.request.inbox_binding().ok_or_else(super::denied)?;
    let tenant = principal.tenant.as_ref().ok_or_else(super::denied)?;
    let binding = installation
        .configuration
        .bindings
        .iter()
        .find(|binding| binding.id == binding_id && binding.tenant == tenant.0)
        .ok_or_else(super::denied)?;
    let scope = binding
        .inbox_scope(&installation.installation.id)
        .map_err(|_| super::denied())?;
    let input = state
        .operations
        .iter()
        .find(|operation| {
            operation.publication.as_str() == request.publication
                && operation.tenant == *tenant
                && operation.contract == binding.contract
                && operation.function == binding.function
                && operation.route == binding.route
                && operation.incarnation == scope.incarnation
                && operation.entity == scope.entity
        })
        .cloned()
        .ok_or_else(super::denied)?;
    let deployment = tokio::time::timeout_at(
        bootstrap.deadline.into(),
        owners
            .deployments
            .get_versioned(&input.tenant, &DeploymentId(input.deployment.clone())),
    )
    .await
    .map_err(|_| super::denied())??
    .ok_or_else(super::denied)?;
    let repository = Arc::clone(owners.artifacts);
    let configuration = state.clone();
    let native = bootstrap.native.clone();
    let signed_owner = Arc::clone(original);
    let keeper = Arc::clone(original);
    let selection = store
        .with_store_retaining(
            StoreIoKind::RecoveryRead,
            8 * 1024 * 1024,
            keeper,
            move |_| {
                Ok(capture_current(
                    &repository,
                    &configuration,
                    input,
                    &deployment.manifest,
                    native,
                    signed_owner,
                ))
            },
        )
        .map_err(protected_error)?;
    let source = selection
        .await
        .map_err(|_| super::super::unavailable())?
        .map_err(protected_error)??;
    if source.target().service.0 != binding.service
        || source.namespace() != scope.namespace
        || !source
            .asset
            .get()
            .declaration()
            .operations
            .iter()
            .any(|operation| {
                operation.operation == binding.function
                    && operation.mode == TransactionOperationMode::StrictCommand
            })
    {
        return Err(super::denied());
    }
    let (profile, digest) = state
        .store
        .inspection_profile()
        .map_err(|_| super::denied())?;
    let digest = format!("sha256:{:x}", latent_core::digest::HexDigest(digest));
    let authority = Authority::retain_source(
        Arc::clone(owners.policy),
        &source,
        principal,
        &request.request,
        clock,
        original.original_deadline(),
        &NativeProfile {
            profile,
            digest: &digest,
            epoch: state.configuration_epoch,
        },
    )?;
    Ok((
        ApprovedSource {
            scope,
            source,
            trigger_recovery_scope: CallerScope::derive(
                &binding.principal(),
                &RecoverySelection::OriginalCaller,
            )?
            .scope,
            authority,
            purpose: request.request.purposes()[0],
        },
        binding.id.clone(),
    ))
}

fn protected_error(error: ProtectedStoreError) -> PlatformError {
    match error {
        ProtectedStoreError::CommitUncertain => uncertain(),
        ProtectedStoreError::Store(error) => store_error(error),
        _ => super::super::unavailable(),
    }
}

fn store_error(error: StoreError) -> PlatformError {
    match error {
        StoreError::CommitUncertain => uncertain(),
        StoreError::Conflict => crate::standalone::error(
            PlatformErrorCode::StateConflict,
            "inbox-source-enrollment-precondition",
        ),
        StoreError::Capacity => super::capacity(),
        _ => super::denied(),
    }
}

fn uncertain() -> PlatformError {
    crate::standalone::error(
        PlatformErrorCode::Unavailable,
        "inbox-source-enrollment-recovery-required",
    )
}

#[cfg(test)]
mod tests {
    use super::{report_delivery, DeliveryHistory, InboxRetention};

    #[test]
    fn retained_delivery_horizons_stay_exact_and_are_never_synthesized_for_unknown_history() {
        for sequence in [None, Some(41)] {
            let mut observed = serde_json::json!({});
            report_delivery(
                &mut observed,
                sequence,
                DeliveryHistory {
                    disposition: "retained-rejection",
                    abort: None,
                    review: None,
                    retention: Some(InboxRetention {
                        attempt_generation: 2,
                        result_expires: 9_007_199_254_740_993,
                        identity_expires: u64::MAX,
                        effect_count: 0,
                    }),
                },
            );
            let pointer = if sequence.is_some() {
                "/selectedDelivery/retention"
            } else {
                "/latestDeliveryRetention"
            };
            assert_eq!(
                observed.pointer(pointer).unwrap(),
                &serde_json::json!({
                    "attemptGeneration": "2",
                    "resultExpiresAtUnixMillis": "9007199254740993",
                    "identityExpiresAtUnixMillis": "18446744073709551615",
                    "effectCount": "0",
                })
            );
            for kind in ["not-enrolled", "unconfirmed", "retention-expired"] {
                let mut absent = serde_json::json!({});
                report_delivery(&mut absent, sequence, DeliveryHistory::absent(kind));
                assert!(absent.pointer(pointer).is_none());
            }
        }
    }
}
