use super::*;
use crate::activation_runner::failure_for_platform_error;
use crate::transaction_runtime::{TransactionAdmissionResult, TransactionCompletionResult};
use crate::TransactionCommitControl;
use latent_commit::atomic::{CommandRecord, DurableResult, Outcome};
use latent_core::{BudgetConsumption, DeclaredError};
use latent_executor::transaction::Intent;
use std::time::{Duration, Instant};

fn value(bytes: &[u8]) -> latent_core::transaction_contract::Value {
    latent_core::transaction_contract::Value {
        bytes: bytes.to_vec(),
        media_type: "application/octet-stream".into(),
        metadata: Vec::new(),
    }
}

fn oversized_outcome(
    rejected: bool,
    bytes: usize,
    consumption: BudgetConsumption,
) -> ActivationOutcome {
    let payload = vec![0; bytes];
    if rejected {
        ActivationOutcome::DeclaredError {
            error: DeclaredError {
                code: "business-rejection".into(),
                message: String::new(),
                payload: payload.into(),
                media_type: "application/octet-stream".into(),
                metadata: Default::default(),
            },
            consumption,
        }
    } else {
        ActivationOutcome::Succeeded(ActivationSuccess {
            output: payload.into(),
            output_media_type: "application/octet-stream".into(),
            metadata: Default::default(),
            consumption,
            committed_state_version: None,
            effect_ids: Vec::new(),
        })
    }
}

fn assert_original_abort(
    original: &CommandRecord,
    command: &CommandRecord,
    result: &DurableResult,
) {
    assert_eq!(command.id(), original.id());
    assert_eq!(command.attempt(), original.attempt());
    assert_eq!(command.fingerprint(), original.fingerprint());
    assert_eq!(command.transaction_id(), original.transaction_id());
    assert_eq!(command.key(), original.key());
    assert_eq!(command.source(), original.source());
    assert_eq!(command.owner_epoch(), original.owner_epoch());
    assert_eq!(command.outcome(), Outcome::Aborted);
    assert!(command.abort_proof().is_some());
    assert_eq!(result.outcome(), Outcome::Aborted);
    assert_eq!(
        result.code(),
        Some(PlatformErrorCode::ResourceExhausted.wire_code())
    );
    assert!(result.value().unwrap().bytes.is_empty());
}

async fn replay_without_execution(
    fixture: &Fixture,
    key: &str,
    command: &CommandRecord,
    result: &DurableResult,
) {
    let (duplicate, envelope, budget) = fixture.invocation(false, key);
    let refusal = duplicate.admit(&envelope, &budget).await.err().unwrap();
    assert_eq!(refusal.code, PlatformErrorCode::AlreadyExists);
    let finalized = budget.finalize_at(None, Instant::now());
    duplicate
        .complete(
            failure_for_platform_error(refusal, finalized.consumption().clone()),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    let response = duplicate.take_owned_completion().unwrap().unwrap();
    let TransactionCompletionResult::Existing {
        command: replayed,
        result: Ok(Some(replayed_result)),
        ..
    } = &response.result
    else {
        panic!("quota abort duplicate did not replay the retained result");
    };
    assert_eq!(replayed, command);
    assert_eq!(replayed_result.as_ref(), result);
    response.authority.with_current(&mut || {}).unwrap();
    drop((response, duplicate));
    assert!(fixture.native.snapshot().unwrap().physically_retired());
}

async fn quota_abort_replays(rejected: bool, bytes: usize) {
    let fixture = Fixture::with_staging().await;
    let key = "quota-abort-replay";
    let (admission, envelope, budget) = fixture.invocation(false, key);
    let guest = admission.admit(&envelope, &budget).await.unwrap();
    guest.acquire(Mode::Command).unwrap();
    guest
        .put(b"counter".to_vec(), value(b"must not commit"))
        .await
        .unwrap();
    guest
        .stage(Intent {
            binding: "approved-event".into(),
            operation: "event".into(),
            payload: value(b"must not dispatch"),
            expires_at_unix_millis: None,
        })
        .await
        .unwrap();
    let original = {
        let state = admission.state.lock().unwrap();
        match &*state {
            super::super::super::State::Ready(Some(TransactionAdmissionResult::Command {
                claim,
                ..
            })) => claim.record().clone(),
            _ => panic!("original command host absent"),
        }
    };
    guest.finish_guest_access();
    let finalized = budget.finalize_at(None, Instant::now());
    let consumption = finalized.consumption().clone();
    assert_eq!(consumption.effect_count, 1);
    let observed = admission
        .complete(
            oversized_outcome(rejected, bytes, consumption.clone()),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    assert_eq!(
        observed,
        failure_for_platform_error(
            super::super::super::error(
                PlatformErrorCode::ResourceExhausted,
                "transaction-resource-exhausted",
            ),
            consumption,
        )
    );
    let response = admission.take_owned_completion().unwrap().unwrap();
    let TransactionCompletionResult::Command(CommandCompletionDisposition::Durable {
        command,
        result,
        cleanup_failure,
        ..
    }) = &response.result
    else {
        panic!("proven result limit did not become a durable quota abort");
    };
    assert_original_abort(&original, command, result);
    assert!(cleanup_failure.is_none());
    response.authority.with_current(&mut || {}).unwrap();
    let (stored, retained) = fixture.inspect(command.key().clone()).await;
    assert_eq!(&stored, command);
    assert_eq!(retained.as_ref(), Some(result.as_ref()));
    let result = retained.unwrap();
    drop((response, guest, admission));
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    replay_without_execution(&fixture, key, &stored, &result).await;
    assert_eq!(fixture.rows(Family::State).await, 0);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn oversized_success_discards_staged_state_and_effect_and_replays_original_abort() {
    quota_abort_replays(false, latent_core::transaction_contract::VALUE_BYTES + 1).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn oversized_rejection_discards_staged_state_and_effect_and_replays_original_abort() {
    quota_abort_replays(true, latent_core::transaction_contract::VALUE_BYTES + 1).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn installed_success_result_limit_is_not_reported_as_recovery_uncertainty() {
    // Fixture's installed ResultPolicy limits the result to 4096 bytes, below
    // VALUE_BYTES. This exercises envelope preparation, not the early guard.
    quota_abort_replays(false, 4097).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn installed_rejection_result_limit_is_not_reported_as_business_rejection() {
    quota_abort_replays(true, 4097).await;
}

async fn retired_limit(fixture: &Fixture) -> (Original, TransactionCommitControl) {
    let (admission, envelope, budget) = fixture.invocation(false, "retired-quota-limit");
    let guest = admission.admit(&envelope, &budget).await.unwrap();
    guest.acquire(Mode::Command).unwrap();
    guest
        .put(b"counter".to_vec(), value(b"must not commit"))
        .await
        .unwrap();
    let TransactionAdmissionResult::Command { claim, host } =
        admission.take_result().unwrap().unwrap()
    else {
        panic!("original command host absent");
    };
    host.finish_guest_access();
    let finalized = budget.finalize_at(None, Instant::now());
    let control = fixture.commit_control(&envelope, &budget);
    let disposition = CommandCompletion::new(
        claim,
        host.clone(),
        fixture.effects.clone(),
        fixture.time.clone(),
        control.clone(),
    )
    .unwrap()
    .finish(oversized_outcome(
        false,
        latent_core::transaction_contract::VALUE_BYTES + 1,
        finalized.consumption().clone(),
    ))
    .await;
    assert!(matches!(
        &disposition,
        CommandCompletionDisposition::Retired {
            reason: AtomicError::Limit,
            ..
        }
    ));
    (
        Original {
            admission,
            host,
            guest,
            disposition,
        },
        control,
    )
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn exhausted_recovery_reserve_preserves_the_affine_limit_proof_for_a_later_write() {
    let mut limits = latent_core::native_capacity::NativeCapacityLimits::default();
    limits.ordinary.slots = 1;
    limits.recovery.slots = 1;
    let fixture = Fixture::with_native_limits(limits).await;
    let (
        Original {
            admission,
            host,
            guest,
            disposition,
        },
        control,
    ) = Box::pin(retired_limit(&fixture)).await;
    let CommandCompletionDisposition::Retired { command, .. } = &disposition else {
        panic!("original limit proof absent");
    };
    let original = command.clone();
    assert_eq!(fixture.native.snapshot().unwrap().ordinary.slots, 1);
    let held = fixture
        .native
        .reserve(
            NativeAdmissionClass::Recovery,
            NativeReservationRequest {
                request_bytes: REQUEST_BYTES,
                work_bytes: WORK_BYTES,
                response_bytes: RESPONSE_BYTES,
            },
            Instant::now() + Duration::from_secs(10),
        )
        .unwrap();
    let refused = admission
        .persist_terminal_abort(disposition, &host, None, &control, None, None)
        .await;
    let CommandCompletionDisposition::Retired {
        command,
        reason: AtomicError::Limit,
        ..
    } = &refused
    else {
        panic!("recovery reserve refusal lost or consumed the original limit proof");
    };
    assert_eq!(command, &original);
    assert_eq!(fixture.native.snapshot().unwrap().recovery.slots, 1);
    let (stored, result) = fixture.inspect(command.key().clone()).await;
    assert_eq!(stored, original);
    assert_eq!(stored.outcome(), Outcome::Pending);
    assert!(stored.abort_proof().is_none());
    assert!(result.is_none());
    drop(held);
    // Retry the same affine disposition, not a reconstructed proof or guest.
    let confirmed = admission
        .persist_terminal_abort(refused, &host, None, &control, None, None)
        .await;
    let CommandCompletionDisposition::Durable {
        command,
        result,
        cleanup_failure,
        ..
    } = &confirmed
    else {
        panic!("released recovery capacity did not persist the original quota abort");
    };
    assert_original_abort(&original, command, result);
    assert!(cleanup_failure.is_none());
    assert_eq!(fixture.rows(Family::State).await, 0);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    drop((confirmed, guest, host, admission));
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn revoked_authority_cannot_turn_a_proven_limit_into_a_durable_abort() {
    let fixture = Fixture::new().await;
    let (
        Original {
            admission,
            host,
            guest,
            disposition,
        },
        control,
    ) = Box::pin(retired_limit(&fixture)).await;
    let CommandCompletionDisposition::Retired { command, .. } = &disposition else {
        panic!("original limit proof absent");
    };
    let original = command.clone();
    let reserved_results = fixture.rows(Family::Result).await;
    fixture.revoke();
    let refused = admission
        .persist_terminal_abort(disposition, &host, None, &control, None, None)
        .await;
    let CommandCompletionDisposition::RecoveryRequired { command, .. } = &refused else {
        panic!("quota failure bypassed the fresh abort authority check");
    };
    assert_eq!(command, &original);
    assert_eq!(command.outcome(), Outcome::Pending);
    assert!(command.abort_proof().is_none());
    assert_eq!(fixture.rows(Family::Result).await, reserved_results);
    assert_eq!(fixture.rows(Family::State).await, 0);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    drop((refused, guest, host, admission));
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn unavailable_host_return_cannot_be_reclassified_as_a_durable_quota_abort() {
    let fixture = Fixture::new().await;
    let (
        Original {
            admission,
            host,
            guest,
            disposition,
        },
        control,
    ) = Box::pin(retired_limit(&fixture)).await;
    let CommandCompletionDisposition::Retired { command, .. } = &disposition else {
        panic!("original limit proof absent");
    };
    let original = command.clone();
    host.observe_host_result(latent_executor::HostResultDisposition::UnavailableAfterReturn);
    host.observe_host_result(latent_executor::HostResultDisposition::Observed);
    let refused = admission
        .persist_terminal_abort(disposition, &host, None, &control, None, None)
        .await;
    let CommandCompletionDisposition::Retired {
        command,
        reason: AtomicError::Limit,
        ..
    } = &refused
    else {
        panic!("unavailable host return manufactured a terminal quota abort");
    };
    assert_eq!(command, &original);
    let (stored, result) = fixture.inspect(command.key().clone()).await;
    assert_eq!(stored, original);
    assert_eq!(stored.outcome(), Outcome::Pending);
    assert!(stored.abort_proof().is_none());
    assert!(result.is_none());
    assert_eq!(fixture.rows(Family::State).await, 0);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    drop((refused, guest, host, admission));
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    fixture.shutdown().await;
}
