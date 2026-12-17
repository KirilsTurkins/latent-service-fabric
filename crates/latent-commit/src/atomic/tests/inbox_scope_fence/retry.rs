//! Explicit retry preserves source custody and the original physical abort fence.
use super::*;
use latent_state::embedded::ReadView;

fn settle(
    envelope: CompleteEnvelope,
    store: &EmbeddedStore,
    effects: &EffectAuthorityOwner,
    now: u64,
) -> CommandRecord {
    match envelope.publish(store, |authorities| {
        let fence = effects.commit_fence(
            authorities,
            EffectTime {
                unix_millis: now,
                continuity_proven: true,
            },
        )?;
        permission(CommandAccess::FinalDisposition, None)?;
        drop(fence);
        Ok(())
    }) {
        PreparedDisposition::Confirmed { command, .. } => *command,
        _ => panic!("expected a durable disposition"),
    }
}

fn aborted(
    store: &EmbeddedStore,
    effects: &EffectAuthorityOwner,
    scope: &InboxScope,
) -> CommandRecord {
    aborted_with_code(store, effects, scope, "transient")
}

fn aborted_with_code(
    store: &EmbeddedStore,
    effects: &EffectAuthorityOwner,
    scope: &InboxScope,
    code: &str,
) -> CommandRecord {
    let view = store.snapshot().unwrap();
    let AdmissionDecision::New(plan) =
        PreparedAdmission::prepare(&view, request(scope), time(100), permission).unwrap()
    else {
        panic!("first input was already admitted");
    };
    let plan = plan.fence_inbox_scope(&view, scope).unwrap();
    drop(view);
    let claim = plan.publish(store, || Ok(())).unwrap();
    let retirement = claim.retirement();
    let physical = claim.physical_work().unwrap();
    drop(claim);
    assert!(retirement.proven_noncommit().is_err());
    physical.retire();
    let proof = retirement.proven_noncommit().unwrap();
    let view = store.snapshot().unwrap();
    let envelope = CompleteEnvelope::technical_abort(&view, proof, code.into(), time(101)).unwrap();
    drop(view);
    let command = settle(envelope, store, effects, 101);
    assert_eq!(command.outcome(), Outcome::Aborted);
    assert!(command.abort_proof().is_some());
    let inbox = command.inbox_identity().unwrap();
    let key = inbox.row_key(command.key()).unwrap();
    assert!(store.snapshot().unwrap().get(&key).unwrap().is_none());
    command
}

fn review_view(view: &ReadView, scope: &InboxScope) -> Vec<u8> {
    use latent_core::StateNamespaceId;
    use latent_state::recovery::namespace_resume::NamespaceRecoveryView;
    NamespaceRecoveryView::capture(
        view,
        &latent_core::TenantId(scope.tenant.clone()),
        &StateNamespaceId(scope.namespace.clone()),
    )
    .unwrap()
    .view_token()
    .unwrap()
}

fn poison_request<'a>(
    scope: &'a InboxScope,
    original: &'a CommandRecord,
    expected_view: &'a [u8],
) -> InboxPoisonRequest<'a> {
    InboxPoisonRequest {
        scope,
        operation: &original.key().operation,
        recovery_scope: &original.key().recovery_scope,
        sequence: 1,
        expected_abort: InboxAbortSelector {
            command: original.id(),
            attempt_generation: original.attempt(),
            transaction: original.transaction_id(),
            owner_fence: original.abort_proof().unwrap(),
        },
        expected_view,
        checkpoint_generation: 1,
        review_operation_id: "review-malformed-input",
        reviewer: "operator",
    }
}

#[test]
fn reviewed_poison_and_explicit_retry_compete_on_the_original_abort() {
    for review_wins in [true, false] {
        let (_dir, store, effects) = accounted::setup(8);
        let scope = scope();
        install(&store, &scope);
        let original = aborted_with_code(&store, &effects, &scope, "invalid-argument");
        let retry = retry_request(&original, "concurrent-retry");
        let view = store.snapshot().unwrap();
        let token = review_view(&view, &scope);
        let input = poison_request(&scope, &original, &token);
        let InboxPoisonDecision::Prepared(review) =
            PreparedInboxPoisonReview::prepare(&view, &input, time(102), |_| Ok(())).unwrap()
        else {
            panic!("new review")
        };
        let prepared_retry = prepare(&view, &scope, &retry, 102);
        drop(view);
        if review_wins {
            let receipt = review.publish(&store, || Ok(time(103))).unwrap();
            assert!(matches!(
                prepared_retry.publish_retry_or_existing(
                    &store,
                    &request(&scope),
                    &retry,
                    || Ok(time(103)),
                    || panic!("conflicting retry reached acceptance"),
                    permission,
                ),
                Err(AtomicError::Conflict)
            ));
            let view = store.snapshot().unwrap();
            let (retained, result) = inspect(&view, original.key(), time(104), permission).unwrap();
            assert_eq!(retained.outcome(), Outcome::Aborted);
            assert_eq!(retained.attempt(), original.attempt());
            assert_eq!(retained.abort_proof(), original.abort_proof());
            assert_eq!(retained.inbox_poison_review(), Some(receipt));
            assert_eq!(retained.durable_format(), ("latent.command.v1", 5));
            assert_eq!(result.unwrap().code(), Some("invalid-argument"));
            let inbox = original.inbox_identity().unwrap();
            let (protected, expired_body) = inspect_inbox(
                &view,
                original.key(),
                inbox,
                &scope,
                time(original.result_expires()),
                permission,
            )
            .unwrap();
            assert!(expired_body.is_none());
            assert_eq!(protected.inbox_poison_review(), Some(receipt));
            assert!(matches!(
                inspect_inbox(
                    &view,
                    original.key(),
                    inbox,
                    &scope,
                    time(original.identity_expires()),
                    permission,
                ),
                Err(AtomicError::Expired)
            ));
            assert!(matches!(
                PreparedInboxPoisonReview::prepare(&view, &input, time(105), |_| Ok(())),
                Ok(InboxPoisonDecision::AlreadyReviewed(original)) if original == receipt
            ));
            let replacement = InboxPoisonRequest {
                reviewer: "different-operator",
                ..input
            };
            assert!(matches!(
                PreparedInboxPoisonReview::prepare(&view, &replacement, time(105), |_| Ok(())),
                Err(AtomicError::Conflict)
            ));
            for family in [Family::Inbox, Family::State, Family::Outbox] {
                assert!(view.scan(family, b"", 4, 1024).unwrap().is_empty());
            }
        } else {
            let _claim = publish(prepared_retry, &store, &scope, &retry, 102);
            assert_eq!(
                review.publish(&store, || panic!("stale review reached acceptance")),
                Err(AtomicError::Conflict)
            );
        }
    }
}

#[test]
fn poison_review_refuses_transient_aborts_and_expired_or_stale_proof() {
    for (code, expected_error) in [
        ("transient", AtomicError::Invalid),
        ("invalid-argument", AtomicError::Expired),
    ] {
        let (_dir, store, effects) = accounted::setup(8);
        let scope = scope();
        install(&store, &scope);
        let original = aborted_with_code(&store, &effects, &scope, code);
        let view = store.snapshot().unwrap();
        let token = review_view(&view, &scope);
        let stale = poison_request(&scope, &original, b"stale-view");
        assert!(matches!(
            PreparedInboxPoisonReview::prepare(&view, &stale, time(102), |_| Ok(())),
            Err(AtomicError::Conflict)
        ));
        let input = poison_request(&scope, &original, &token);
        match PreparedInboxPoisonReview::prepare(&view, &input, time(102), |_| Ok(())) {
            Ok(InboxPoisonDecision::Prepared(plan)) => {
                drop(view);
                assert_eq!(
                    plan.publish(&store, || Ok(time(original.result_expires()))),
                    Err(expected_error)
                );
            }
            Err(error) => assert_eq!(error, expected_error),
            Ok(InboxPoisonDecision::AlreadyReviewed(_)) => panic!("unexpected review"),
        }
        let view = store.snapshot().unwrap();
        let (retained, _) = inspect(&view, original.key(), time(103), permission).unwrap();
        assert_eq!(retained, original);
    }
}

fn retry_request(original: &CommandRecord, id: &str) -> RetryRequest {
    RetryRequest {
        request_id: id.into(),
        expected_abort: original.abort_proof().unwrap(),
    }
}

fn prepare(
    view: &ReadView,
    scope: &InboxScope,
    retry: &RetryRequest,
    now: u64,
) -> PreparedAdmission {
    let AdmissionDecision::New(plan) =
        PreparedAdmission::retry(view, &request(scope), retry, time(now), permission).unwrap()
    else {
        panic!("expected a new explicit retry");
    };
    plan.fence_inbox_scope(view, scope).unwrap()
}

fn publish(
    plan: PreparedAdmission,
    store: &EmbeddedStore,
    scope: &InboxScope,
    retry: &RetryRequest,
    now: u64,
) -> AdmittedCommand {
    match plan
        .publish_retry_or_existing(
            store,
            &request(scope),
            retry,
            || Ok(time(now)),
            || Ok(()),
            permission,
        )
        .unwrap()
    {
        PublishedAdmission::New(claim) => claim,
        PublishedAdmission::Existing(_) => panic!("retry unexpectedly lost its claim"),
    }
}

#[test]
fn scoped_equal_retries_share_one_attempt_and_keep_original_source_and_expiry() {
    let (_dir, store, effects) = accounted::setup(8);
    let scope = scope();
    install(&store, &scope);
    let original = aborted(&store, &effects, &scope);
    let view = store.snapshot().unwrap();
    assert_eq!(
        inspect_inbox_delivery(
            &view,
            &scope,
            &original.key().operation,
            &original.key().recovery_scope,
            1
        ),
        Ok(Some(InboxDeliveryInspection {
            outcome: Outcome::Aborted,
            retention: InboxRetention::from(&original),
            abort: Some(InboxAbortSelector {
                command: original.id(),
                attempt_generation: original.attempt(),
                transaction: original.transaction_id(),
                owner_fence: original.abort_proof().unwrap(),
            }),
            poison_review: None,
        }))
    );
    assert_eq!(
        inspect_inbox_delivery(&view, &scope, &original.key().operation, "other-trigger", 1),
        Ok(None)
    );
    drop(view);
    let retry = retry_request(&original, "same-retry");
    let view = store.snapshot().unwrap();
    let first = prepare(&view, &scope, &retry, 102);
    let second = prepare(&view, &scope, &retry, 102);
    drop(view);
    let claim = publish(first, &store, &scope, &retry, 102);
    let PublishedAdmission::Existing(winner) = second
        .publish_retry_or_existing(
            &store,
            &request(&scope),
            &retry,
            || Ok(time(103)),
            || Ok(()),
            permission,
        )
        .unwrap()
    else {
        panic!("equal retry started a second owner");
    };
    assert_eq!(&winner, claim.record());
    assert_eq!(winner.attempt(), 2);
    assert_eq!(winner.source(), original.source());
    assert_eq!(winner.result_expires(), original.result_expires());
    assert_eq!(winner.identity_expires(), original.identity_expires());
    assert_eq!(winner.inbox_identity(), original.inbox_identity());
    let view = store.snapshot().unwrap();
    assert_eq!(
        inspect_inbox_delivery(
            &view,
            &scope,
            &original.key().operation,
            &original.key().recovery_scope,
            1
        ),
        Ok(Some(InboxDeliveryInspection {
            outcome: Outcome::Pending,
            retention: InboxRetention::from(&winner),
            abort: None,
            poison_review: None,
        }))
    );
    assert!(matches!(
        PreparedAdmission::retry(
            &view,
            &request(&scope),
            &retry_request(&original, "different-retry"),
            time(103),
            permission,
        ),
        Err(AtomicError::RecoveryRequired)
    ));
    let envelope = CompleteEnvelope::success(
        &view,
        claim,
        Some(stage(&view)),
        vec![intent()],
        value(b"once"),
        &effects,
        time(104),
    )
    .unwrap();
    drop(view);
    let committed = settle(envelope, &store, &effects, 104);
    let view = store.snapshot().unwrap();
    let AdmissionDecision::Existing(replay) =
        PreparedAdmission::retry(&view, &request(&scope), &retry, time(105), permission).unwrap()
    else {
        panic!("lost retry response admitted another guest");
    };
    assert_eq!(replay, committed);
    assert_eq!(
        view.get(&attempt_row_key(original.id(), 1)).unwrap(),
        Some(original.encode().unwrap())
    );
    for family in [
        Family::Command,
        Family::State,
        Family::Outbox,
        Family::Inbox,
    ] {
        assert_eq!(view.scan(family, b"", 16, 1024 * 1024).unwrap().len(), 1);
    }
}

#[test]
fn simultaneous_inbox_retry_ids_advance_one_owner_and_only_one_effect() {
    use std::sync::{
        atomic::{AtomicUsize, Ordering},
        Barrier,
    };

    let (_dir, store, effects) = accounted::setup(8);
    let scope = scope();
    install(&store, &scope);
    let original = aborted(&store, &effects, &scope);
    let view = store.snapshot().unwrap();
    let attempts = ["retry-blue", "retry-green"].map(|id| {
        let request = retry_request(&original, id);
        (prepare(&view, &scope, &request, 102), request)
    });
    drop(view);
    let ready = Barrier::new(2);
    let accepted = AtomicUsize::new(0);
    let publish_one = |(plan, retry): (PreparedAdmission, RetryRequest)| {
        ready.wait();
        let outcome = plan.publish_retry_or_existing(
            &store,
            &request(&scope),
            &retry,
            || Ok(time(103)),
            || {
                accepted.fetch_add(1, Ordering::SeqCst);
                Ok(())
            },
            permission,
        );
        (retry, outcome)
    };
    let [mut left, mut right] = std::thread::scope(|threads| {
        let jobs = attempts.map(|attempt| threads.spawn(move || publish_one(attempt)));
        jobs.map(|job| job.join().unwrap())
    });
    if left.1.is_err() {
        std::mem::swap(&mut left, &mut right);
    }
    let (retry, Ok(PublishedAdmission::New(claim))) = left else {
        panic!("one new fenced inbox retry expected");
    };
    assert!(matches!(right.1, Err(AtomicError::RecoveryRequired)));
    assert_eq!(accepted.load(Ordering::SeqCst), 1);
    assert_eq!(claim.record().attempt(), 2);
    assert_eq!(claim.record().inbox_identity(), original.inbox_identity());

    let view = store.snapshot().unwrap();
    let envelope = CompleteEnvelope::success(
        &view,
        claim,
        Some(stage(&view)),
        vec![intent()],
        value(b"once"),
        &effects,
        time(104),
    )
    .unwrap();
    drop(view);
    let committed = settle(envelope, &store, &effects, 104);
    assert_eq!(committed.effect_ids().len(), 1);
    let view = store.snapshot().unwrap();
    let AdmissionDecision::Existing(replay) =
        PreparedAdmission::retry(&view, &request(&scope), &retry, time(105), permission).unwrap()
    else {
        panic!("winner recovery must not admit new work");
    };
    assert_eq!(replay, committed);
    assert!(matches!(
        PreparedAdmission::retry(&view, &request(&scope), &right.0, time(105), permission),
        Err(AtomicError::RecoveryRequired)
    ));
    for family in [
        Family::Command,
        Family::State,
        Family::Outbox,
        Family::Inbox,
    ] {
        assert_eq!(view.scan(family, b"", 16, 1024 * 1024).unwrap().len(), 1);
    }
}

#[test]
fn source_loss_refuses_scoped_retry_publication_and_cas_winner_recovery() {
    for winner_present in [false, true] {
        let (_dir, store, effects) = accounted::setup(8);
        let scope = scope();
        let source = install(&store, &scope);
        let original = aborted(&store, &effects, &scope);
        let retry = retry_request(&original, "source-fenced");
        let view = store.snapshot().unwrap();
        let first = prepare(&view, &scope, &retry, 102);
        let second = prepare(&view, &scope, &retry, 102);
        drop(view);
        let winner = winner_present.then(|| publish(first, &store, &scope, &retry, 102));
        damage(&store, &source);
        assert!(matches!(
            second.publish_retry_or_existing(
                &store,
                &request(&scope),
                &retry,
                || Ok(time(103)),
                || panic!("source mismatch reached final acceptance"),
                permission,
            ),
            Err(AtomicError::Conflict)
        ));
        let view = store.snapshot().unwrap();
        let retained =
            CommandRecord::decode(&view.get(&command_row_key(original.id())).unwrap().unwrap())
                .unwrap();
        assert_eq!(retained.attempt(), if winner_present { 2 } else { 1 });
        assert!(view.scan(Family::Inbox, b"", 16, 1024).unwrap().is_empty());
        drop(winner);
    }
}

#[test]
fn retry_source_fence_survives_final_disposition_and_physical_retirement() {
    for technical_abort in [false, true] {
        let (_dir, store, effects) = accounted::setup(8);
        let scope = scope();
        let source = install(&store, &scope);
        let original = aborted(&store, &effects, &scope);
        let retry = retry_request(&original, "terminal-fence");
        let view = store.snapshot().unwrap();
        let plan = prepare(&view, &scope, &retry, 102);
        drop(view);
        let claim = publish(plan, &store, &scope, &retry, 102);
        let view = store.snapshot().unwrap();
        let envelope = if technical_abort {
            let retirement = claim.retirement();
            drop(claim);
            CompleteEnvelope::technical_abort(
                &view,
                retirement.proven_noncommit().unwrap(),
                "transient".into(),
                time(103),
            )
        } else {
            CompleteEnvelope::rejection(&view, claim, "rejected".into(), value(b"no"), time(103))
        }
        .unwrap();
        drop(view);
        damage(&store, &source);
        assert!(matches!(
            envelope.publish(&store, |_| panic!(
                "changed source reached disposition fence"
            )),
            PreparedDisposition::KnownNotCommitted {
                reason: AtomicError::Conflict,
                ..
            }
        ));
        let (record, result) = inspect(
            &store.snapshot().unwrap(),
            original.key(),
            time(104),
            permission,
        )
        .unwrap();
        assert_eq!(record.outcome(), Outcome::Pending);
        assert_eq!(record.attempt(), 2);
        assert!(result.is_none());
    }
}

#[test]
fn scoped_retry_keeps_abort_proof_clock_and_original_attempt_limits() {
    let (_dir, store, effects) = accounted::setup(8);
    let scope = scope();
    install(&store, &scope);
    let original = aborted(&store, &effects, &scope);
    let mut retry = retry_request(&original, "bounded-retry");
    retry.expected_abort = Identity::derive(b"untrusted", &[b"proof"]);
    let view = store.snapshot().unwrap();
    assert!(matches!(
        PreparedAdmission::retry(&view, &request(&scope), &retry, time(102), permission),
        Err(AtomicError::RecoveryRequired)
    ));
    retry.expected_abort = original.abort_proof().unwrap();
    for observed in [
        time(original.result_expires()),
        CommandTime {
            unix_millis: 102,
            continuity_proven: false,
        },
    ] {
        assert!(
            PreparedAdmission::retry(&view, &request(&scope), &retry, observed, permission,)
                .is_err()
        );
    }
    drop(view);
    let mut previous = original;
    for attempt in 2..=3 {
        let retry = retry_request(&previous, &format!("attempt-{attempt}"));
        let view = store.snapshot().unwrap();
        let plan = prepare(&view, &scope, &retry, 100 + attempt * 2);
        drop(view);
        let claim = publish(plan, &store, &scope, &retry, 100 + attempt * 2);
        let retirement = claim.retirement();
        drop(claim);
        let view = store.snapshot().unwrap();
        let envelope = CompleteEnvelope::technical_abort(
            &view,
            retirement.proven_noncommit().unwrap(),
            "transient".into(),
            time(101 + attempt * 2),
        )
        .unwrap();
        drop(view);
        previous = settle(envelope, &store, &effects, 101 + attempt * 2);
    }
    assert!(matches!(
        PreparedAdmission::retry(
            &store.snapshot().unwrap(),
            &request(&scope),
            &retry_request(&previous, "one-too-many"),
            time(110),
            permission,
        ),
        Err(AtomicError::Expired)
    ));
    assert_eq!(previous.attempt(), 3);
    assert_eq!(previous.result_expires(), 1100);
}
