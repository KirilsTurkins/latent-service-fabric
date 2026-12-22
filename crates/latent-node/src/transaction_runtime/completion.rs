//! Once-only completion driven by the node owner after real activation cleanup.
//! The RPC waiter never owns this future. Keep it in a bounded node work slot.
use super::{CommandTimeSource, StateTransactionHost};
use crate::TransactionCommitControl;
use latent_activation::ActivationOutcome;
use latent_commit::atomic::{
    AdmittedCommand, AtomicError, AttemptRetirement, CommandRecord, CompleteEnvelope,
    DurableResult, PreparedDisposition, RetiredAttempt,
};
use latent_core::measurement::{Sample, Stage};
use latent_core::{transaction_contract::Value, ActivationTerminalState, HostMemoryReservation};
use latent_effects::authority::{EffectAuthorityOwner, EffectTime};
use latent_executor::transaction::StateFailure;
use latent_state::{
    embedded::{AtomicBatch, EmbeddedStore},
    namespace::NamespaceError,
    store_io::StoreIoKind,
};
use std::sync::Arc;

/// A durable outcome can coexist with a cleanup diagnostic. A failure after
/// acceptance must never be reclassified as an abort or trigger another guest.
pub enum CommandCompletionDisposition {
    Durable {
        command: CommandRecord,
        result: Box<DurableResult>,
        retained: Arc<HostMemoryReservation>,
        retained_native: Option<Arc<super::TransactionRetention>>,
        cleanup_failure: Option<StateFailure>,
    },
    /// This affine proof is issued only after every actual guest/native owner
    /// retires and the complete envelope is known not to have been accepted.
    Retired {
        command: CommandRecord,
        proof: Box<RetiredAttempt>,
        reason: AtomicError,
        retained: Arc<HostMemoryReservation>,
        retained_native: Option<Arc<super::TransactionRetention>>,
    },
    RecoveryRequired {
        command: CommandRecord,
        retained_native: Option<Arc<super::TransactionRetention>>,
        cleanup_failure: Option<StateFailure>,
    },
}

pub struct CommandCompletion {
    claim: AdmittedCommand,
    host: Arc<StateTransactionHost>,
    effects: EffectAuthorityOwner,
    time: Arc<dyn CommandTimeSource>,
    control: TransactionCommitControl,
}
impl CommandCompletion {
    pub fn new(
        claim: AdmittedCommand,
        host: Arc<StateTransactionHost>,
        effects: EffectAuthorityOwner,
        time: Arc<dyn CommandTimeSource>,
        control: TransactionCommitControl,
    ) -> Result<Self, AtomicError> {
        let command = host.command.as_ref().ok_or(AtomicError::PermissionDenied)?;
        let role = host
            .authorization
            .role
            .as_ref()
            .ok_or(AtomicError::PermissionDenied)?;
        if command.command_id != claim.record().id().hex()
            || command.attempt_id != claim.record().attempt().to_string()
            || host.authority().publication() != claim.record().source().publication
            || role.epoch() != claim.record().owner_epoch()
            || !control.matches(&host.activation, &host.authorization.budget)
        {
            return Err(AtomicError::PermissionDenied);
        }
        Ok(Self {
            claim,
            host,
            effects,
            time,
            control,
        })
    }

    /// `outcome` must come from the exact manager handle whose host this owner
    /// installed. Store destruction is checked again before any native handoff.
    pub async fn finish(self, outcome: ActivationOutcome) -> CommandCompletionDisposition {
        let identity = self.claim.record().clone();
        let retirement = self.claim.retirement();
        // TransactionRetention prepaid its response/work envelope before guest
        // execution. Preserve Value's original length-only VALUE_BYTES business
        // contract before allocating a compact destination. The original source
        // capacity stays charged by ResultPayload through the physical copy;
        // destination capacity belongs to the already prepaid response/work set.
        let too_large = match &outcome {
            ActivationOutcome::Succeeded(success) => {
                success.output.len() > latent_core::transaction_contract::VALUE_BYTES
            }
            ActivationOutcome::DeclaredError { error, .. } => {
                error.payload.len() > latent_core::transaction_contract::VALUE_BYTES
            }
            ActivationOutcome::Failed { .. } => false,
        };
        if too_large {
            drop(outcome);
            drop(self.claim);
            return retired(&self.host, identity, retirement, AtomicError::Limit).await;
        }
        let prepared = match outcome {
            ActivationOutcome::Succeeded(success) => {
                let value = Value {
                    bytes: success.output.as_ref().to_vec(),
                    media_type: success.output_media_type,
                    metadata: success.metadata.into_iter().collect(),
                };
                self.prepare_success(value).await
            }
            ActivationOutcome::DeclaredError { error, .. } => {
                let value = Value {
                    bytes: error.payload.as_ref().to_vec(),
                    media_type: error.media_type,
                    metadata: error.metadata.into_iter().collect(),
                };
                self.prepare_rejection(error.code, value).await
            }
            ActivationOutcome::Failed { .. } => {
                drop(self.claim);
                return retired(&self.host, identity, retirement, AtomicError::Unavailable).await;
            }
        };
        match prepared {
            Ok((host, effects, time, control, envelope)) => {
                publish(host, effects, time, control, envelope, identity, retirement).await
            }
            Err((host, reason)) => retired(&host, identity, retirement, reason).await,
        }
    }

    async fn prepare_success(self, value: Value) -> Prepared {
        let handoff = match self.host.handoff().await {
            Ok(handoff) => handoff,
            Err(error) => {
                drop(self.claim);
                return Err((self.host, failure(error)));
            }
        };
        let claim = self.claim;
        #[cfg(target_os = "linux")]
        let (claim, local_payloads) = match handoff.local_payloads {
            Some(super::local_payloads::CompletedPayloads {
                original,
                retired,
                attachments,
            }) => {
                let mut claim = claim;
                if let Err(error) = claim.bind_retired_payload_session(original, &retired) {
                    handoff.view.retire().await;
                    drop(claim);
                    return Err((self.host, error));
                }
                (claim, Some((retired, attachments)))
            }
            None => (claim, None),
        };
        let effects = self.effects.clone();
        let time = self.time.sample();
        let result =
            self.host
                .store
                .with_view(handoff.view, self.host.retained_bytes, move |view| {
                    // Logical rejection remains nested; it cannot poison/quarantine the
                    // protected engine as though it were native corruption.
                    let _prepare = Sample::current().span(Stage::TxPrepareResult);
                    let result = CompleteEnvelope::success_captured(
                        view,
                        claim,
                        Some(handoff.plan),
                        handoff.intents,
                        value,
                        &effects,
                        time,
                    );
                    #[cfg(target_os = "linux")]
                    let result = result.and_then(|envelope| match local_payloads {
                        Some((retired, attachments)) => {
                            envelope.attach_retired_payloads(view, retired, attachments)
                        }
                        None => envelope.reconcile_replaced_state_payloads(view),
                    });
                    Ok(result)
                });
        match result {
            Ok(job) => match job.await {
                Ok((view, result)) => {
                    let retiring = Sample::current().span(Stage::TxRetire);
                    view.retire().await;
                    drop(retiring);
                    match result {
                        Ok(Ok(envelope)) => {
                            Ok((self.host, self.effects, self.time, self.control, envelope))
                        }
                        Ok(Err(error)) => Err((self.host, error)),
                        Err(_) => Err((self.host, AtomicError::RecoveryRequired)),
                    }
                }
                Err(_) => Err((self.host, AtomicError::RecoveryRequired)),
            },
            Err(_) => Err((self.host, AtomicError::RecoveryRequired)),
        }
    }

    async fn prepare_rejection(self, code: String, value: Value) -> Prepared {
        #[cfg(target_os = "linux")]
        let local_payloads = match self.host.take_rejected_result() {
            Ok(local_payloads) => local_payloads,
            Err(error) => {
                drop(self.claim);
                return Err((self.host, failure(error)));
            }
        };
        // Discard every staged business mutation/intent before preparing the
        // permitted result/inbox-only envelope. This observes native retirement.
        if let Err(error) = self.host.retire().await {
            drop(self.claim);
            return Err((self.host, failure(error)));
        }
        let claim = self.claim;
        #[cfg(target_os = "linux")]
        let (claim, local_payloads) = match local_payloads {
            Some(super::local_payloads::CompletedPayloads {
                original,
                retired,
                attachments,
            }) => {
                let mut claim = claim;
                if let Err(error) = claim.bind_retired_payload_session(original, &retired) {
                    return Err((self.host, error));
                }
                (claim, Some((retired, attachments)))
            }
            None => (claim, None),
        };
        let time = self.time.sample();
        let result = self.host.store.with_store_retaining(
            StoreIoKind::Read,
            self.host.retained_bytes,
            Arc::clone(&self.host) as Arc<dyn std::any::Any + Send + Sync>,
            move |store| {
                let view = store.snapshot()?;
                let _prepare = Sample::current().span(Stage::TxPrepareResult);
                let result = CompleteEnvelope::rejection(&view, claim, code, value, time);
                #[cfg(target_os = "linux")]
                let result = result.and_then(|envelope| match local_payloads {
                    Some((retired, attachments)) => {
                        envelope.attach_retired_payloads(&view, retired, attachments)
                    }
                    None => Ok(envelope),
                });
                Ok(result)
            },
        );
        match result {
            Ok(job) => match job.await {
                Ok(Ok(Ok(envelope))) => {
                    Ok((self.host, self.effects, self.time, self.control, envelope))
                }
                Ok(Ok(Err(error))) => Err((self.host, error)),
                _ => Err((self.host, AtomicError::RecoveryRequired)),
            },
            Err(_) => Err((self.host, AtomicError::RecoveryRequired)),
        }
    }
}
type Prepared = Result<
    (
        Arc<StateTransactionHost>,
        EffectAuthorityOwner,
        Arc<dyn CommandTimeSource>,
        TransactionCommitControl,
        CompleteEnvelope,
    ),
    (Arc<StateTransactionHost>, AtomicError),
>;

async fn publish(
    host: Arc<StateTransactionHost>,
    effects: EffectAuthorityOwner,
    time: Arc<dyn CommandTimeSource>,
    control: TransactionCommitControl,
    envelope: CompleteEnvelope,
    identity: CommandRecord,
    retirement: AttemptRetirement,
) -> CommandCompletionDisposition {
    let authorization = Arc::clone(&host.authorization);
    let publishing = Sample::current().span(Stage::TxPublish);
    let result = host.store.with_store_retaining(
        StoreIoKind::Write,
        host.retained_bytes,
        Arc::clone(&host) as Arc<dyn std::any::Any + Send + Sync>,
        move |store| {
            Ok(publish_fenced(
                store,
                &authorization,
                &effects,
                time.as_ref(),
                &control,
                envelope,
            ))
        },
    );
    let disposition = match result {
        Ok(job) => match job.await {
            Ok(Ok(result)) => result,
            _ => return recovery(&host, identity).await,
        },
        Err(_) => return recovery(&host, identity).await,
    };
    drop(publishing);
    match disposition {
        PreparedDisposition::Confirmed { command, result } => {
            let retiring = Sample::current().span(Stage::TxRetire);
            let mut cleanup_failure = host.retire().await.err();
            drop(retiring);
            if cleanup_failure.is_none() && host.retire_command_role().is_err() {
                cleanup_failure = Some(StateFailure::Unavailable);
            }
            CommandCompletionDisposition::Durable {
                command: *command,
                result,
                retained: Arc::clone(&host.memory),
                retained_native: host.authorization.retention.clone(),
                cleanup_failure,
            }
        }
        PreparedDisposition::KnownNotCommitted { command, reason } => {
            drop(command);
            retired(&host, identity, retirement, reason).await
        }
        PreparedDisposition::RecoveryRequired { identity } => recovery(&host, *identity).await,
    }
}

fn publish_fenced(
    store: &EmbeddedStore,
    authorization: &super::StateAuthorization,
    effects: &EffectAuthorityOwner,
    _time: &dyn CommandTimeSource,
    control: &TransactionCommitControl,
    envelope: CompleteEnvelope,
) -> PreparedDisposition {
    let proposed = match envelope.command().outcome() {
        latent_commit::atomic::Outcome::Committed => ActivationTerminalState::Completed,
        latent_commit::atomic::Outcome::Rejected => ActivationTerminalState::Rejected,
        _ => {
            return PreparedDisposition::RecoveryRequired {
                identity: Box::new(envelope.command().clone()),
            };
        }
    };
    // Copy only the already-owned namespace expectation, never the potentially
    // multi-megabyte batch. It is selected from the actual immutable envelope.
    let expected = authorization.namespace.expectation();
    let namespace_batch = AtomicBatch {
        expectations: envelope
            .batch()
            .expectations
            .iter()
            .filter(|row| row.key == expected.key && row.value == expected.value)
            .cloned()
            .collect(),
        mutations: Vec::new(),
    };
    let accept =
        |authorities: &[latent_effects::authority::DurableEffectAuthority],
         payload_policy: Option<&latent_capabilities::broker::RetainedBlobPolicy<'_, '_>>| {
            let role = authorization
                .role
                .as_ref()
                .ok_or(AtomicError::PermissionDenied)?;
            role.with_current(|sample| {
                authorization
                    .with_completion_decision(|decision| {
                        let acceptance = authorization.authority.prepare_commit_io(
                            authorization.policy(),
                            decision,
                            &authorization.namespace,
                            &namespace_batch,
                        )?;
                        acceptance
                            .accept_with_payload_policy(
                                payload_policy,
                                || {
                                    effects
                                        .commit_fence(
                                            authorities,
                                            EffectTime {
                                                unix_millis: sample.unix_millis,
                                                continuity_proven: sample.continuity_proven,
                                            },
                                        )
                                        .map_err(|_| NamespaceError::PermissionDenied)
                                },
                                || {
                                    let accept = || {
                                        control
                                            .accept(proposed)
                                            .then_some(())
                                            .ok_or_else(super::authorization::denied)
                                    };
                                    // Same global owner and original deadline. Keep
                                    // the short Native fence after Policy/Namespace/
                                    // Effects and through the original cancellation
                                    // CAS; never hold it across physical publication.
                                    authorization
                                        .with_ingress_current(|| {
                                            if let Some(retained) = &authorization.retention {
                                                retained
                                                    .with_current(accept)
                                                    .map_err(|_| super::authorization::denied())?
                                            } else {
                                                accept()
                                            }
                                        })
                                        .map_err(|_| NamespaceError::PermissionDenied)
                                },
                            )
                            .map_err(|_| super::authorization::denied())
                    })
                    .map_err(|_| AtomicError::PermissionDenied)
            })
        };
    #[cfg(target_os = "linux")]
    if envelope.has_retired_payloads() {
        return envelope.publish_with_retired_payloads(store, |authorities, policy| {
            accept(authorities, Some(policy))
        });
    }
    envelope.publish(store, |authorities| accept(authorities, None))
}

async fn retired(
    host: &StateTransactionHost,
    command: CommandRecord,
    retirement: AttemptRetirement,
    reason: AtomicError,
) -> CommandCompletionDisposition {
    let cleanup_failure = host.retire().await.err();
    if cleanup_failure.is_none() {
        if let Ok(proof) = retirement.proven_noncommit() {
            if host.retire_command_role().is_err() {
                return CommandCompletionDisposition::RecoveryRequired {
                    command,
                    retained_native: host.authorization.retention.clone(),
                    cleanup_failure: Some(StateFailure::Unavailable),
                };
            }
            return CommandCompletionDisposition::Retired {
                command,
                proof: Box::new(proof),
                reason,
                retained: Arc::clone(&host.memory),
                retained_native: host.authorization.retention.clone(),
            };
        }
    }
    CommandCompletionDisposition::RecoveryRequired {
        command,
        retained_native: host.authorization.retention.clone(),
        cleanup_failure,
    }
}
async fn recovery(
    host: &StateTransactionHost,
    command: CommandRecord,
) -> CommandCompletionDisposition {
    CommandCompletionDisposition::RecoveryRequired {
        command,
        retained_native: host.authorization.retention.clone(),
        cleanup_failure: host.retire().await.err(),
    }
}
fn failure(error: StateFailure) -> AtomicError {
    match error {
        StateFailure::PermissionDenied => AtomicError::PermissionDenied,
        StateFailure::Conflict => AtomicError::Conflict,
        _ => AtomicError::Unavailable,
    }
}
