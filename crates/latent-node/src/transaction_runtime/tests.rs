//! Real protected-engine/policy tests. These are native host-owner tests;
//! the six authored Wasmtime components have a separate execution campaign.
mod cancellation;
mod cancellation_abort;
mod capacity;
pub(super) mod fixture;
mod history;
mod response;
mod staging;
mod technical_abort;

use super::*;
use crate::TransactionActivationAdmission;
use fixture::*;
use latent_activation::{ActivationOutcome, ActivationSuccess};
use latent_commit::atomic::Outcome;
use latent_core::{BudgetConsumption, DeclaredError, Metadata};
use latent_executor::transaction::{Mode, StateFailure, TransactionHost};
use latent_state::embedded::Family;

#[derive(Default)]
struct TestIngress(std::sync::atomic::AtomicBool);

impl TestIngress {
    fn allow(&self, allowed: bool) {
        self.0.store(allowed, std::sync::atomic::Ordering::Release);
    }
}

impl TransactionIngressFence for TestIngress {
    fn with_current(
        &self,
        action: &mut dyn FnMut() -> Result<(), latent_core::PlatformError>,
    ) -> Result<(), latent_core::PlatformError> {
        if self.0.load(std::sync::atomic::Ordering::Acquire) {
            action()
        } else {
            Err(super::authorization::denied())
        }
    }
}

#[tokio::test]
async fn withdrawn_ingress_after_staging_cannot_commit_the_state_or_result() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.invocation(false, "withdrawn-ingress");
    let ingress = Arc::new(TestIngress::default());
    ingress.allow(true);
    let admission = Arc::new(
        Arc::try_unwrap(admission)
            .ok()
            .unwrap()
            .with_ingress_fence(ingress.clone()),
    );
    let host = admission.admit(&envelope, &budget).await.unwrap();
    host.acquire(Mode::Command).unwrap();
    host.put(b"counter".to_vec(), value(b"staged"))
        .await
        .unwrap();
    host.finish_guest_access();
    ingress.allow(false);
    let _ = budget.finalize_at(None, std::time::Instant::now());
    admission
        .complete(
            success(b"result"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    assert_eq!(fixture.rows(Family::State).await, 0);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    assert!(!matches!(
        admission.take_completion().unwrap(),
        Some(TransactionCompletionResult::Command(
            CommandCompletionDisposition::Durable { .. }
        ))
    ));
    drop((host, admission, budget, envelope));
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn trusted_inbox_admission_commits_the_original_input_and_recovers_duplicate() {
    trusted_inbox_commit_and_replay(None).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn trusted_inbox_entity_lane_commits_and_replays_original_without_new_owner() {
    trusted_inbox_commit_and_replay(Some("hot")).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn scoped_inbox_requires_existing_source_before_guest_and_replays_after_commit() {
    use latent_commit::atomic::{Identity, InboxIdentity};
    use latent_state::{
        inbox_scope::{InboxScope, PreparedInboxScope},
        store_io::StoreIoKind,
    };
    use sha2::{Digest, Sha256};
    let fixture = Fixture::with_scoped_trigger().await;
    let scope = InboxScope {
        tenant: "a".into(),
        namespace: "orders".into(),
        incarnation: 1,
        entity: None,
        processing_scope: "primary".into(),
        provider: "input".into(),
        stream: "orders".into(),
        stream_created: "2026-01-01T00:00:00Z".into(),
    };
    let identity = InboxIdentity {
        provider: scope.provider.clone(),
        binding: scope.input_binding().unwrap(),
        message: "42".into(),
        payload_digest: Identity::parse_hex(&format!(
            "{:x}",
            latent_core::digest::HexDigest(Sha256::digest(b"same"))
        ))
        .unwrap(),
    };
    let key = identity.command_key().unwrap();
    let (missing, mut envelope, budget) = fixture.invocation(false, &key);
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let missing = Arc::new(
        Arc::try_unwrap(missing)
            .ok()
            .unwrap()
            .with_trusted_inbox(identity.clone())
            .unwrap()
            .with_trusted_inbox_scope(scope.clone())
            .unwrap(),
    );
    assert!(missing.admit(&envelope, &budget).await.is_err());
    assert_eq!(fixture.rows(Family::Command).await, 0);
    drop((missing, envelope, budget));
    let approved = scope.clone();
    fixture
        .protected_store()
        .with_store(StoreIoKind::Write, 8192, move |store| {
            let view = store.snapshot()?;
            let plan = PreparedInboxScope::prepare(&view, &approved)?;
            drop(view);
            store
                .apply_fenced(plan.into_batch(), || Ok::<_, ()>(()))
                .map_err(|_| latent_state::embedded::StoreError::Unavailable)
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap();
    let (first, mut envelope, budget) = fixture.invocation(false, &key);
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let first = Arc::new(
        Arc::try_unwrap(first)
            .ok()
            .unwrap()
            .with_trusted_inbox(identity.clone())
            .unwrap()
            .with_trusted_inbox_scope(scope.clone())
            .unwrap(),
    );
    let guest = first.admit(&envelope, &budget).await.unwrap();
    guest.acquire(Mode::Command).unwrap();
    guest.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    first
        .complete(
            success(b"original"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    assert!(matches!(
        first.take_owned_completion().unwrap().unwrap().result,
        TransactionCompletionResult::Command(CommandCompletionDisposition::Durable { .. })
    ));
    assert_eq!(fixture.rows(Family::Inbox).await, 1);
    drop((guest, first, envelope, budget));
    let (replay, mut envelope, budget) = fixture.invocation(false, &key);
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let replay = Arc::new(
        Arc::try_unwrap(replay)
            .ok()
            .unwrap()
            .with_trusted_inbox(identity)
            .unwrap()
            .with_trusted_inbox_scope(scope)
            .unwrap(),
    );
    assert_eq!(
        replay.admit(&envelope, &budget).await.err().unwrap().code,
        latent_core::PlatformErrorCode::AlreadyExists
    );
    let _ = budget.finalize_at(None, std::time::Instant::now());
    replay
        .complete(
            success(b"not executed"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    assert!(matches!(
        replay.take_owned_completion().unwrap().unwrap().result,
        TransactionCompletionResult::Existing { .. }
    ));
    assert_eq!(fixture.rows(Family::Inbox).await, 1);
}

async fn trusted_inbox_commit_and_replay(entity: Option<&str>) {
    use latent_commit::atomic::{Identity, InboxIdentity};
    use sha2::{Digest, Sha256};

    let fixture = Fixture::with_trigger().await;
    let identity = InboxIdentity {
        provider: "input".into(),
        binding: "scope".into(),
        message: "42".into(),
        payload_digest: Identity::parse_hex(&format!(
            "{:x}",
            latent_core::digest::HexDigest(Sha256::digest(b"same"))
        ))
        .unwrap(),
    };
    let key = identity.command_key().unwrap();
    let (first, mut envelope, budget) = match entity {
        Some(entity) => fixture.entity_invocation(&key, entity),
        None => fixture.invocation(false, &key),
    };
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let first = Arc::new(
        Arc::try_unwrap(first)
            .ok()
            .unwrap()
            .with_trusted_inbox(identity.clone())
            .unwrap(),
    );
    let guest = first.admit(&envelope, &budget).await.unwrap();
    if let Some(entity) = entity {
        let (duplicate, mut duplicate_envelope, duplicate_budget) =
            fixture.entity_invocation(&key, entity);
        duplicate_envelope.principal.kind = latent_core::PrincipalKind::Trigger;
        let duplicate = Arc::new(
            Arc::try_unwrap(duplicate)
                .ok()
                .unwrap()
                .with_trusted_inbox(identity.clone())
                .unwrap(),
        );
        let result = tokio::time::timeout(
            std::time::Duration::from_secs(5),
            duplicate.admit(&duplicate_envelope, &duplicate_budget),
        )
        .await
        .unwrap();
        assert!(
            matches!(result, Err(error) if error.code == latent_core::PlatformErrorCode::AlreadyExists)
        );
        let Some(TransactionAdmissionResult::Existing { command, .. }) =
            duplicate.take_result().unwrap()
        else {
            panic!("active input duplicate did not retain the original command");
        };
        assert_eq!(command.outcome(), Outcome::Pending);
        assert_eq!(fixture.owners.lanes.snapshot().active, 1);
        assert_eq!(fixture.owners.lanes.snapshot().queued, 0);
    }
    guest.acquire(Mode::Command).unwrap();
    guest.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    first
        .complete(
            success(b"original"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    let original = first.take_owned_completion().unwrap().unwrap();
    let TransactionCompletionResult::Command(CommandCompletionDisposition::Durable {
        command, ..
    }) = &original.result
    else {
        panic!("input command did not commit");
    };
    assert_eq!(command.inbox_identity(), Some(&identity));
    assert_eq!(fixture.rows(Family::Inbox).await, 1);
    drop((guest, original, first, envelope, budget));

    let (replay, mut envelope, budget) = match entity {
        Some(entity) => fixture.entity_invocation(&key, entity),
        None => fixture.invocation(false, &key),
    };
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let replay = Arc::new(
        Arc::try_unwrap(replay)
            .ok()
            .unwrap()
            .with_trusted_inbox(identity.clone())
            .unwrap(),
    );
    assert_eq!(
        replay.admit(&envelope, &budget).await.err().unwrap().code,
        latent_core::PlatformErrorCode::AlreadyExists
    );
    let _ = budget.finalize_at(None, std::time::Instant::now());
    replay
        .complete(
            success(b"not executed"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    assert!(matches!(
        replay.take_owned_completion().unwrap().unwrap().result,
        TransactionCompletionResult::Existing { .. }
    ));
    assert_eq!(fixture.rows(Family::Inbox).await, 1);
    drop((replay, envelope, budget));

    let mut changed = identity;
    changed.payload_digest = Identity::parse_hex(&format!(
        "{:x}",
        latent_core::digest::HexDigest(Sha256::digest(b"different"))
    ))
    .unwrap();
    assert_eq!(changed.command_key().unwrap(), key);
    let (conflict, mut envelope, budget) = match entity {
        Some(entity) => fixture.entity_invocation(&key, entity),
        None => fixture.invocation(false, &key),
    };
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    envelope.input = b"different".to_vec();
    let conflict = Arc::new(
        Arc::try_unwrap(conflict)
            .ok()
            .unwrap()
            .with_trusted_inbox(changed)
            .unwrap(),
    );
    assert_eq!(
        conflict.admit(&envelope, &budget).await.err().unwrap().code,
        latent_core::PlatformErrorCode::StateConflict
    );
    assert!(conflict.take_result().unwrap().is_none());
    assert_eq!(fixture.rows(Family::Inbox).await, 1);
    drop((conflict, envelope, budget));
    assert_eq!(fixture.owners.lanes.snapshot().keys, 0);
    fixture.shutdown().await;
}

#[tokio::test]
async fn rejected_inbox_replays_original_disposition_after_other_state_changes() {
    use latent_commit::atomic::{Identity, InboxIdentity};
    use sha2::{Digest, Sha256};

    let fixture = Fixture::with_trigger().await;
    let identity = InboxIdentity {
        provider: "input".into(),
        binding: "scope".into(),
        message: "rejected".into(),
        payload_digest: Identity::parse_hex(&format!(
            "{:x}",
            latent_core::digest::HexDigest(Sha256::digest(b"same"))
        ))
        .unwrap(),
    };
    let (rejected, mut envelope, budget) =
        fixture.invocation(false, &identity.command_key().unwrap());
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let rejected = Arc::new(
        Arc::try_unwrap(rejected)
            .ok()
            .unwrap()
            .with_trusted_inbox(identity.clone())
            .unwrap(),
    );
    let guest = rejected.admit(&envelope, &budget).await.unwrap();
    guest.acquire(Mode::Command).unwrap();
    guest
        .put(b"counter".to_vec(), value(b"discarded"))
        .await
        .unwrap();
    guest.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    rejected
        .complete(
            ActivationOutcome::DeclaredError {
                error: DeclaredError {
                    code: "rejected".into(),
                    message: "business rejection".into(),
                    payload: b"reason".to_vec().into(),
                    media_type: "application/octet-stream".into(),
                    metadata: Metadata::new(),
                },
                consumption: BudgetConsumption::default(),
            },
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    let original = rejected.take_owned_completion().unwrap().unwrap();
    assert!(matches!(
        original.result,
        TransactionCompletionResult::Command(CommandCompletionDisposition::Durable {
            ref command, ..
        }) if command.outcome() == Outcome::Rejected && command.inbox_identity() == Some(&identity)
    ));
    assert_eq!(fixture.rows(Family::Inbox).await, 1);
    assert_eq!(fixture.rows(Family::State).await, 0);
    drop((guest, original, rejected, envelope, budget));

    let mut other = identity.clone();
    other.message = "later".into();
    let (later, mut envelope, budget) = fixture.invocation(false, &other.command_key().unwrap());
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let later = Arc::new(
        Arc::try_unwrap(later)
            .ok()
            .unwrap()
            .with_trusted_inbox(other)
            .unwrap(),
    );
    let guest = later.admit(&envelope, &budget).await.unwrap();
    guest.acquire(Mode::Command).unwrap();
    guest
        .put(b"counter".to_vec(), value(b"changed"))
        .await
        .unwrap();
    guest.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    later
        .complete(
            success(b"changed"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    drop((
        guest,
        later.take_owned_completion().unwrap(),
        later,
        envelope,
        budget,
    ));
    assert_eq!(fixture.rows(Family::State).await, 1);

    let (replay, mut envelope, budget) =
        fixture.invocation(false, &identity.command_key().unwrap());
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    let replay = Arc::new(
        Arc::try_unwrap(replay)
            .ok()
            .unwrap()
            .with_trusted_inbox(identity)
            .unwrap(),
    );
    assert_eq!(
        replay.admit(&envelope, &budget).await.err().unwrap().code,
        latent_core::PlatformErrorCode::AlreadyExists
    );
    let _ = budget.finalize_at(None, std::time::Instant::now());
    replay
        .complete(
            success(b"not executed"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    assert!(
        matches!(replay.take_owned_completion().unwrap().unwrap().result,
        TransactionCompletionResult::Existing { ref command, .. } if command.outcome() == Outcome::Rejected)
    );
    assert_eq!(fixture.rows(Family::State).await, 1);
    assert_eq!(fixture.rows(Family::Inbox).await, 2);
    assert_eq!(fixture.rows(Family::Command).await, 2);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    drop((replay, envelope, budget));
    fixture.shutdown().await;
}

#[tokio::test]
async fn trusted_inbox_refuses_wrong_principal_payload_and_query_mode_before_storage() {
    use latent_commit::atomic::{Identity, InboxIdentity};
    use sha2::{Digest, Sha256};

    let fixture = Fixture::with_trigger().await;
    let identity = InboxIdentity {
        provider: "input".into(),
        binding: "scope".into(),
        message: "42".into(),
        payload_digest: Identity::parse_hex(&format!(
            "{:x}",
            latent_core::digest::HexDigest(Sha256::digest(b"same"))
        ))
        .unwrap(),
    };
    let (ordinary, envelope, budget) = fixture.invocation(false, &identity.command_key().unwrap());
    let ordinary = Arc::try_unwrap(ordinary)
        .ok()
        .unwrap()
        .with_trusted_inbox(identity.clone())
        .unwrap();
    assert_eq!(
        ordinary.admit(&envelope, &budget).await.err().unwrap().code,
        latent_core::PlatformErrorCode::PermissionDenied
    );
    drop((ordinary, envelope, budget));

    let (changed, mut envelope, budget) =
        fixture.invocation(false, &identity.command_key().unwrap());
    envelope.principal.kind = latent_core::PrincipalKind::Trigger;
    envelope.input = b"different".to_vec();
    let changed = Arc::try_unwrap(changed)
        .ok()
        .unwrap()
        .with_trusted_inbox(identity.clone())
        .unwrap();
    assert_eq!(
        changed.admit(&envelope, &budget).await.err().unwrap().code,
        latent_core::PlatformErrorCode::PermissionDenied
    );
    drop((changed, envelope, budget));

    let (wrong_key, envelope, budget) = fixture.invocation(false, "different-command-key");
    assert!(Arc::try_unwrap(wrong_key)
        .ok()
        .unwrap()
        .with_trusted_inbox(identity.clone())
        .is_err());
    drop((envelope, budget));

    let (query, envelope, budget) = fixture.invocation(true, "ignored");
    assert!(Arc::try_unwrap(query)
        .ok()
        .unwrap()
        .with_trusted_inbox(identity)
        .is_err());
    drop((envelope, budget));
    assert_eq!(fixture.rows(Family::Command).await, 0);
    assert_eq!(fixture.rows(Family::Inbox).await, 0);
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn entity_admission_waits_for_commit_before_opening_the_next_snapshot() {
    let fixture = Fixture::new().await;
    let (first, first_envelope, first_budget) = fixture.entity_invocation("first", "hot");
    first.admit(&first_envelope, &first_budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } = first.take_result().unwrap().unwrap()
    else {
        panic!("first command host absent");
    };
    host.acquire(Mode::Command).unwrap();
    host.put(b"counter".to_vec(), value(b"committed"))
        .await
        .unwrap();

    let (second, second_envelope, second_budget) = fixture.entity_invocation("second", "hot");
    let queued_admission = Arc::clone(&second);
    let queued_envelope = second_envelope.clone();
    let queued_budget = second_budget.clone();
    let waiting = tokio::spawn(async move {
        queued_admission
            .admit(&queued_envelope, &queued_budget)
            .await
    });
    tokio::time::timeout(std::time::Duration::from_secs(5), async {
        while fixture.owners.lanes.snapshot().queued < 1 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    assert!(!waiting.is_finished());

    host.finish_guest_access();
    let _ = first_budget.finalize_at(None, std::time::Instant::now());
    let completion = CommandCompletion::new(
        claim,
        host,
        fixture.effects.clone(),
        fixture.time.clone(),
        fixture.commit_control(&first_envelope, &first_budget),
    )
    .unwrap();
    let first_result = Box::pin(completion.finish(success(b"ok"))).await;
    match &first_result {
        CommandCompletionDisposition::Durable {
            cleanup_failure: None,
            ..
        } => {}
        CommandCompletionDisposition::Durable {
            cleanup_failure, ..
        } => {
            waiting.abort();
            panic!("first command cleanup failed: {cleanup_failure:?}");
        }
        CommandCompletionDisposition::Retired { reason, .. } => {
            waiting.abort();
            panic!("first command retired: {reason:?}");
        }
        CommandCompletionDisposition::RecoveryRequired {
            cleanup_failure, ..
        } => {
            waiting.abort();
            panic!("first command needs recovery: {cleanup_failure:?}");
        }
    }

    tokio::time::timeout(std::time::Duration::from_secs(5), waiting)
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    let TransactionAdmissionResult::Command { claim, host } =
        second.take_result().unwrap().unwrap()
    else {
        panic!("second command host absent");
    };
    host.acquire(Mode::Command).unwrap();
    assert_eq!(
        host.read(b"counter".to_vec())
            .await
            .unwrap()
            .unwrap()
            .value
            .bytes,
        b"committed"
    );
    let retirement = claim.retirement();
    host.finish_guest_access();
    host.retire().await.unwrap();
    drop(claim);
    assert!(retirement.proven_noncommit().is_ok());
    host.retire_command_role().unwrap();
    drop((first, second, host));
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn cancellation_during_an_admission_read_keeps_the_original_stop_cause() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.entity_invocation("cancel-read", "hot");
    let control = fixture.admission_control(&envelope, &budget);
    let unchanged = control
        .wait(async { Err::<(), _>(super::authorization::denied()) })
        .await;
    let stopped = control
        .wait(async {
            // The token was polled before this read. A concurrent cancellation
            // invalidates its authority before the same poll can return.
            fixture.cancel_original(&envelope);
            Err::<(), _>(super::authorization::denied())
        })
        .await;
    drop(admission);
    assert_eq!(fixture.rows(Family::Command).await, 0);
    fixture.shutdown().await;
    assert_eq!(
        unchanged.unwrap_err().code,
        latent_core::PlatformErrorCode::PermissionDenied
    );
    assert_eq!(
        stopped.unwrap_err().code,
        latent_core::PlatformErrorCode::Cancelled
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn cancelling_queued_entity_admission_removes_its_reservation_before_claim() {
    let fixture = Fixture::new().await;
    let (first, first_envelope, first_budget) = fixture.entity_invocation("first-cancel", "hot");
    first.admit(&first_envelope, &first_budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } = first.take_result().unwrap().unwrap()
    else {
        panic!("first command host absent");
    };
    let (second, envelope, budget) = fixture.entity_invocation("second-cancel", "hot");
    let control = fixture.admission_control(&envelope, &budget);
    let queued_admission = Arc::clone(&second);
    let queued_envelope = envelope.clone();
    let queued_budget = budget.clone();
    let waiting = tokio::spawn(async move {
        queued_admission
            .admit_controlled(&queued_envelope, &queued_budget, control)
            .await
    });
    tokio::time::timeout(std::time::Duration::from_secs(5), async {
        while fixture.owners.lanes.snapshot().queued < 1 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    fixture.cancel_original(&envelope);
    let outcome = tokio::time::timeout(std::time::Duration::from_secs(5), waiting)
        .await
        .unwrap()
        .unwrap();
    assert!(
        matches!(outcome, Err(error) if error.code == latent_core::PlatformErrorCode::Cancelled)
    );
    assert_eq!(fixture.owners.lanes.snapshot().queued, 0);
    assert_eq!(fixture.owners.lanes.snapshot().active, 1);
    assert_eq!(fixture.rows(Family::Command).await, 1);
    let retirement = claim.retirement();
    host.finish_guest_access();
    host.retire().await.unwrap();
    drop(claim);
    assert!(retirement.proven_noncommit().is_ok());
    host.retire_command_role().unwrap();
    drop((first, second, host));
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn active_entity_duplicate_uses_the_durable_in_progress_path_without_waiting() {
    let fixture = Fixture::new().await;
    let (first, envelope, budget) = fixture.entity_invocation("duplicate", "hot");
    first.admit(&envelope, &budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } = first.take_result().unwrap().unwrap()
    else {
        panic!("first command host absent");
    };
    host.acquire(Mode::Command).unwrap();
    let (duplicate, duplicate_envelope, duplicate_budget) =
        fixture.entity_invocation("duplicate", "hot");
    let result = tokio::time::timeout(
        std::time::Duration::from_secs(5),
        duplicate.admit(&duplicate_envelope, &duplicate_budget),
    )
    .await
    .unwrap();
    assert!(
        matches!(result, Err(error) if error.code == latent_core::PlatformErrorCode::AlreadyExists)
    );
    let Some(TransactionAdmissionResult::Existing { command, .. }) =
        duplicate.take_result().unwrap()
    else {
        panic!("duplicate did not retain the existing durable command");
    };
    assert_eq!(command.outcome(), Outcome::Pending);
    assert_eq!(fixture.owners.lanes.snapshot().active, 1);
    assert_eq!(fixture.owners.lanes.snapshot().queued, 0);
    let (conflicting, mut conflict_envelope, conflict_budget) =
        fixture.entity_invocation("duplicate", "hot");
    conflict_envelope.input = b"different".to_vec();
    let conflict = conflicting
        .admit(&conflict_envelope, &conflict_budget)
        .await;
    assert!(
        matches!(conflict, Err(error) if error.code == latent_core::PlatformErrorCode::StateConflict)
    );
    assert!(conflicting.take_result().unwrap().is_none());
    assert_eq!(fixture.owners.lanes.snapshot().queued, 0);
    host.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    let completion = CommandCompletion::new(
        claim,
        host,
        fixture.effects.clone(),
        fixture.time.clone(),
        fixture.commit_control(&envelope, &budget),
    )
    .unwrap();
    assert!(matches!(
        Box::pin(completion.finish(success(b"ok"))).await,
        CommandCompletionDisposition::Durable {
            cleanup_failure: None,
            ..
        }
    ));
    assert_eq!(fixture.rows(Family::Command).await, 1);
    assert_eq!(fixture.owners.lanes.snapshot().active, 0);
    drop((first, duplicate, conflicting));
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn duplicates_queued_before_the_first_claim_replay_when_that_claim_is_published() {
    use latent_core::native_capacity::NativeBufferClass;
    use latent_state::entity_lanes::EntityScope;

    let mut limits = latent_core::native_capacity::NativeCapacityLimits::default();
    limits.ordinary.bytes = 512 * 1024 * 1024;
    let fixture = Fixture::with_native_limits(limits).await;
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
    let reservation = fixture.owners.reserve_ingress(0, deadline).unwrap();
    let permit = reservation
        .reserve_buffer(NativeBufferClass::Request, 16 * 1024)
        .unwrap();
    let scope = EntityScope::new(
        latent_core::TenantId("a".into()),
        latent_core::StateNamespaceId("orders".into()),
        1,
        latent_core::EntityKey("hot".into()),
    )
    .unwrap();
    let holder = fixture
        .owners
        .lanes
        .acquire(
            scope,
            b"test-holder".to_vec(),
            0,
            deadline,
            Arc::new(|| true),
            permit,
        )
        .await
        .unwrap();
    drop(reservation);
    let (one, one_envelope, one_budget) = fixture.entity_invocation("simultaneous", "hot");
    let (two, two_envelope, two_budget) = fixture.entity_invocation("simultaneous", "hot");
    let one_owner = Arc::clone(&one);
    let two_owner = Arc::clone(&two);
    let first = tokio::spawn(async move { one_owner.admit(&one_envelope, &one_budget).await });
    tokio::time::timeout(std::time::Duration::from_secs(5), async {
        while fixture.owners.lanes.snapshot().queued < 1 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    let second = tokio::spawn(async move { two_owner.admit(&two_envelope, &two_budget).await });
    tokio::time::timeout(std::time::Duration::from_secs(5), async {
        while fixture.owners.lanes.duplicate_waiter_count().unwrap() != 1 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    assert_eq!(fixture.owners.lanes.snapshot().queued, 1);
    drop(holder);
    let (first, second) = tokio::time::timeout(std::time::Duration::from_secs(5), async {
        tokio::join!(first, second)
    })
    .await
    .unwrap();
    let first = first.unwrap();
    let second = second.unwrap();
    let (winner, replay) = match (&first, &second) {
        (Ok(_), Err(error)) if error.code == latent_core::PlatformErrorCode::AlreadyExists => {
            (&one, &two)
        }
        (Err(error), Ok(_)) if error.code == latent_core::PlatformErrorCode::AlreadyExists => {
            (&two, &one)
        }
        _ => panic!("simultaneous duplicates did not resolve to one owner and one replay"),
    };
    let Some(TransactionAdmissionResult::Existing { command, .. }) = replay.take_result().unwrap()
    else {
        panic!("duplicate did not retain the existing command");
    };
    assert_eq!(command.outcome(), Outcome::Pending);
    let Some(TransactionAdmissionResult::Command { claim, host }) = winner.take_result().unwrap()
    else {
        panic!("winning command host absent");
    };
    assert_eq!(fixture.rows(Family::Command).await, 1);
    assert_eq!(fixture.owners.lanes.snapshot().queued, 0);
    let retirement = claim.retirement();
    host.finish_guest_access();
    host.retire().await.unwrap();
    drop(claim);
    assert!(retirement.proven_noncommit().is_ok());
    host.retire_command_role().unwrap();
    drop((first, second, host, one, two));
    fixture.shutdown().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn cold_entity_admission_progresses_while_the_hot_entity_waits() {
    let wait_limit = std::time::Duration::from_secs(5);
    let fixture = tokio::time::timeout(wait_limit, Fixture::new())
        .await
        .expect("entity fixture did not start");
    let (hot, hot_envelope, hot_budget) = fixture.entity_invocation("hot-one", "hot");
    tokio::time::timeout(wait_limit, hot.admit(&hot_envelope, &hot_budget))
        .await
        .expect("the original hot command did not enter its lane")
        .unwrap();
    let TransactionAdmissionResult::Command {
        claim: hot_claim,
        host: hot_host,
    } = hot.take_result().unwrap().unwrap()
    else {
        panic!("hot command host absent");
    };
    let (waiting_admission, waiting_envelope, waiting_budget) =
        fixture.entity_invocation("hot-two", "hot");
    let control = fixture.admission_control(&waiting_envelope, &waiting_budget);
    let waiting_owner = Arc::clone(&waiting_admission);
    let queued_envelope = waiting_envelope.clone();
    let waiting = tokio::spawn(async move {
        waiting_owner
            .admit_controlled(&queued_envelope, &waiting_budget, control)
            .await
    });
    tokio::time::timeout(wait_limit, async {
        while fixture.owners.lanes.snapshot().queued < 1 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .expect("the next hot command did not reach the queue");
    let (overflow, overflow_envelope, overflow_budget) =
        fixture.entity_invocation("hot-overflow", "hot");
    let rejected = tokio::time::timeout(
        wait_limit,
        overflow.admit(&overflow_envelope, &overflow_budget),
    )
    .await
    .expect("the full hot queue did not refuse another command");
    assert!(matches!(rejected, Err(error)
        if error.code == latent_core::PlatformErrorCode::ResourceExhausted
            && error.message == "entity-queue-backpressure"));
    let (cold, cold_envelope, cold_budget) = fixture.entity_invocation("cold-one", "cold");
    tokio::time::timeout(wait_limit, cold.admit(&cold_envelope, &cold_budget))
        .await
        .expect("the cold command did not progress while hot work was queued")
        .unwrap();
    assert!(!waiting.is_finished());
    assert_eq!(fixture.owners.lanes.snapshot().active, 2);
    assert!(
        fixture.owners.lanes.snapshot().retained_bytes()
            >= 3 * super::capacity::minimum_ingress_bytes()
    );
    let TransactionAdmissionResult::Command {
        claim: cold_claim,
        host: cold_host,
    } = cold.take_result().unwrap().unwrap()
    else {
        panic!("cold command host absent");
    };
    fixture.cancel_original(&waiting_envelope);
    let cancelled = tokio::time::timeout(wait_limit, waiting)
        .await
        .expect("the cancelled hot command did not leave the queue")
        .unwrap();
    let cancellation = cancelled.err();
    for (claim, host) in [(hot_claim, hot_host), (cold_claim, cold_host)] {
        let retirement = claim.retirement();
        host.finish_guest_access();
        tokio::time::timeout(wait_limit, host.retire())
            .await
            .expect("the original command host did not retire")
            .unwrap();
        drop(claim);
        assert!(retirement.proven_noncommit().is_ok());
        host.retire_command_role().unwrap();
    }
    assert_eq!(fixture.owners.lanes.snapshot().keys, 0);
    drop((hot, cold, waiting_admission, overflow));
    fixture.shutdown().await;
    assert_eq!(
        cancellation.as_ref().map(|error| error.code),
        Some(latent_core::PlatformErrorCode::Cancelled),
        "unexpected queued admission result: {cancellation:?}"
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn policy_revoked_while_entity_is_queued_refuses_claim_and_guest_host() {
    let fixture = Fixture::new().await;
    let (first, first_envelope, first_budget) = fixture.entity_invocation("revoke-first", "hot");
    first.admit(&first_envelope, &first_budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } = first.take_result().unwrap().unwrap()
    else {
        panic!("first command host absent");
    };
    let (second, envelope, budget) = fixture.entity_invocation("revoke-second", "hot");
    let queued = Arc::clone(&second);
    let waiting = tokio::spawn(async move { queued.admit(&envelope, &budget).await });
    tokio::time::timeout(std::time::Duration::from_secs(5), async {
        while fixture.owners.lanes.snapshot().queued < 1 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    fixture.revoke();
    let retirement = claim.retirement();
    host.finish_guest_access();
    host.retire().await.unwrap();
    drop(claim);
    assert!(retirement.proven_noncommit().is_ok());
    host.retire_command_role().unwrap();
    assert!(
        tokio::time::timeout(std::time::Duration::from_secs(5), waiting)
            .await
            .unwrap()
            .unwrap()
            .is_err()
    );
    assert_eq!(fixture.rows(Family::Command).await, 1);
    assert!(second.take_result().unwrap().is_none());
    assert_eq!(fixture.owners.lanes.snapshot().keys, 0);
    drop((first, second, host));
    fixture.shutdown().await;
}

#[tokio::test]
async fn native_admission_persists_pending_before_host_and_success_commits_once() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.invocation(false, "one");
    let host = admission.admit(&envelope, &budget).await.unwrap();
    assert!(host.budget().is_same_instance(&budget));
    assert_eq!(fixture.rows(Family::Command).await, 1);
    let TransactionAdmissionResult::Command { claim, host } =
        admission.take_result().unwrap().unwrap()
    else {
        panic!("command host absent");
    };
    let key = claim.record().key().clone();
    assert_eq!(claim.record().outcome(), Outcome::Pending);
    host.acquire(Mode::Command).unwrap();
    assert!(host.read(b"counter".to_vec()).await.unwrap().is_none());
    host.put(b"counter".to_vec(), value(b"one")).await.unwrap();
    let (duplicate, duplicate_envelope, duplicate_budget) = fixture.invocation(false, "one");
    assert!(duplicate
        .admit(&duplicate_envelope, &duplicate_budget)
        .await
        .is_err());
    assert!(matches!(
        duplicate.take_result().unwrap(),
        Some(TransactionAdmissionResult::Existing { .. })
    ));
    assert_eq!(fixture.rows(Family::Command).await, 1);
    host.finish_guest_access(); // exact native test owns no guest references
    let _ = budget.finalize_at(None, std::time::Instant::now());
    assert!(budget.reserve_host_memory(1).is_err());
    let completion = CommandCompletion::new(
        claim,
        host,
        fixture.effects.clone(),
        fixture.time.clone(),
        fixture.commit_control(&envelope, &budget),
    )
    .unwrap();
    let result = completion.finish(success(b"result")).await;
    let CommandCompletionDisposition::Durable {
        command,
        result,
        cleanup_failure,
        retained,
        ..
    } = result
    else {
        panic!("native commit was not durable");
    };
    assert_eq!(command.outcome(), Outcome::Committed);
    assert_eq!(result.value().unwrap().bytes, b"result");
    assert!(cleanup_failure.is_none());
    let (record, body) = fixture.inspect(key).await;
    assert_eq!(record, command);
    assert_eq!(body.unwrap(), *result);
    assert_eq!(fixture.rows(Family::State).await, 1);
    drop(retained);
    fixture.shutdown().await;
}

#[tokio::test]
async fn native_declared_rejection_discards_state_and_preserves_exact_result() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.invocation(false, "rejected");
    admission.admit(&envelope, &budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } =
        admission.take_result().unwrap().unwrap()
    else {
        panic!("command host absent");
    };
    host.acquire(Mode::Command).unwrap();
    host.put(b"counter".to_vec(), value(b"discarded"))
        .await
        .unwrap();
    host.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    let result = CommandCompletion::new(
        claim,
        host,
        fixture.effects.clone(),
        fixture.time.clone(),
        fixture.commit_control(&envelope, &budget),
    )
    .unwrap()
    .finish(ActivationOutcome::DeclaredError {
        error: DeclaredError {
            code: "rejected".into(),
            message: "business rejection".into(),
            payload: (b"reason".to_vec()).into(),
            media_type: "application/octet-stream".into(),
            metadata: Metadata::new(),
        },
        consumption: BudgetConsumption::default(),
    })
    .await;
    let CommandCompletionDisposition::Durable {
        command,
        result,
        cleanup_failure,
        ..
    } = result
    else {
        panic!("rejection was not durable");
    };
    assert_eq!(command.outcome(), Outcome::Rejected);
    assert_eq!(result.value().unwrap().bytes, b"reason");
    assert!(cleanup_failure.is_none());
    assert_eq!(fixture.rows(Family::State).await, 0);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    fixture.shutdown().await;
}

#[tokio::test]
async fn native_fresh_query_is_read_only_and_creates_no_command_journal() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.invocation(true, "query");
    let host = admission.admit(&envelope, &budget).await.unwrap();
    host.acquire(Mode::Query).unwrap();
    assert!(host.read(b"missing".to_vec()).await.unwrap().is_none());
    assert_eq!(
        host.put(b"counter".to_vec(), value(b"denied")).await,
        Err(StateFailure::WrongMode)
    );
    assert_eq!(
        host.view_identity().unwrap().version.len(),
        latent_state::session::version::VIEW_TOKEN_BYTES
    );
    let TransactionAdmissionResult::Query { host } = admission.take_result().unwrap().unwrap()
    else {
        panic!("query host absent");
    };
    assert_eq!(host.retire().await, Err(StateFailure::HandleClosed));
    host.finish_guest_access();
    host.retire().await.unwrap();
    host.retire().await.unwrap();
    for family in [
        Family::Command,
        Family::Attempt,
        Family::Result,
        Family::Outbox,
    ] {
        assert_eq!(fixture.rows(family).await, 0);
    }
    fixture.shutdown().await;
}

#[tokio::test]
async fn native_policy_revocation_denies_access_without_false_physical_retirement() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.invocation(false, "revoked");
    admission.admit(&envelope, &budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } =
        admission.take_result().unwrap().unwrap()
    else {
        panic!("command host absent");
    };
    host.acquire(Mode::Command).unwrap();
    let retirement = claim.retirement();
    fixture.revoke();
    assert_eq!(
        host.read(b"counter".to_vec()).await,
        Err(StateFailure::PermissionDenied)
    );
    assert_eq!(host.retire().await, Err(StateFailure::HandleClosed));
    assert!(retirement.proven_noncommit().is_err());
    host.finish_guest_access();
    host.retire().await.unwrap();
    drop(claim);
    assert!(retirement.proven_noncommit().is_ok());
    host.retire_command_role().unwrap();
    assert_eq!(fixture.rows(Family::State).await, 0);
    fixture.shutdown().await;
}

#[tokio::test]
async fn native_incompatible_selected_source_rejects_before_durable_admission() {
    let fixture = Fixture::new().await;
    let (admission, mut envelope, budget) = fixture.invocation(false, "bad-source");
    envelope.resolved_revision.as_mut().unwrap().release.0 = format!("sha256:{}", "f".repeat(64));
    assert!(admission.admit(&envelope, &budget).await.is_err());
    assert!(admission.take_result().unwrap().is_none());
    assert_eq!(fixture.rows(Family::Command).await, 0);
    assert_eq!(fixture.rows(Family::Result).await, 0);
    fixture.shutdown().await;
}

fn success(bytes: &[u8]) -> ActivationOutcome {
    ActivationOutcome::Succeeded(ActivationSuccess {
        output: (bytes.to_vec()).into(),
        output_media_type: "application/octet-stream".into(),
        consumption: BudgetConsumption::default(),
        committed_state_version: None,
        effect_ids: Vec::new(),
        metadata: Metadata::new(),
    })
}

#[tokio::test]
async fn native_original_cancellation_before_commit_preserves_pending_without_business_rows() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.invocation(false, "cancel-before-commit");
    admission.admit(&envelope, &budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } =
        admission.take_result().unwrap().unwrap()
    else {
        panic!("command absent")
    };
    let key = claim.record().key().clone();
    host.acquire(Mode::Command).unwrap();
    host.put(b"counter".to_vec(), value(b"never committed"))
        .await
        .unwrap();
    host.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    fixture.cancel_original(&envelope);
    let completion = CommandCompletion::new(
        claim,
        host,
        fixture.effects.clone(),
        fixture.time.clone(),
        fixture.commit_control(&envelope, &budget),
    )
    .unwrap();
    let result = completion.finish(success(b"discarded")).await;
    assert!(matches!(
        result,
        CommandCompletionDisposition::Retired { .. }
    ));
    let (command, body) = fixture.inspect(key).await;
    assert_eq!(command.outcome(), Outcome::Pending);
    assert!(body.is_none());
    assert_eq!(fixture.rows(Family::State).await, 0);
    assert_eq!(fixture.rows(Family::Outbox).await, 0);
    drop(result);
    fixture.shutdown().await;
}

#[tokio::test]
async fn native_manager_completion_hook_commits_once_and_retains_affine_result() {
    let fixture = Fixture::new().await;
    let (admission, envelope, budget) = fixture.invocation(false, "original-hook");
    let host = admission.admit(&envelope, &budget).await.unwrap();
    host.acquire(Mode::Command).unwrap();
    host.put(b"counter".to_vec(), value(b"hook committed"))
        .await
        .unwrap();
    host.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    let observed = admission
        .complete(
            success(b"owned result"),
            fixture.commit_control(&envelope, &budget),
        )
        .await;
    let ActivationOutcome::Succeeded(observed) = observed else {
        panic!("commit failed")
    };
    assert!(observed.output.is_empty());
    assert!(admission.take_result().unwrap().is_none());
    let Some(TransactionCompletionResult::Command(CommandCompletionDisposition::Durable {
        command,
        result,
        retained,
        cleanup_failure,
        ..
    })) = admission.take_completion().unwrap()
    else {
        panic!("durable result absent")
    };
    assert_eq!(command.outcome(), Outcome::Committed);
    assert_eq!(result.value().unwrap().bytes, b"owned result");
    assert!(cleanup_failure.is_none());
    assert!(admission.take_completion().unwrap().is_none());
    assert!(budget.reserve_host_memory(1).is_err());
    drop((result, retained));
    fixture.shutdown().await;
}
