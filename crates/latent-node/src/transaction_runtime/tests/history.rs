use super::*;
use latent_core::PlatformErrorCode;
use latent_state::{namespace::history::HistoryEpochs, session::StateScope};

async fn original_query(fixture: &Fixture) -> (Vec<u8>, StateScope) {
    let (admission, envelope, budget) = fixture.invocation(true, "original-view");
    let guest = admission.admit(&envelope, &budget).await.unwrap();
    let TransactionAdmissionResult::Query { host } = admission.take_result().unwrap().unwrap()
    else {
        panic!("query host absent");
    };
    host.acquire(Mode::Query).unwrap();
    let token = host.view_identity().unwrap().version;
    let scope = host.scope.clone();
    host.finish_guest_access();
    host.retire().await.unwrap();
    drop((guest, host, admission));
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    (token, scope)
}

#[tokio::test]
async fn real_query_returns_original_history_token_and_enforces_future_minimum() {
    let fixture = Fixture::new().await;
    let (token, scope) = original_query(&fixture).await;
    let mut identity =
        latent_state::session::version::ViewIdentity::from_token(&scope, &token).unwrap();
    let (admission, envelope, budget) =
        fixture.invocation_with_minimum(true, "same-view", Some(token.clone()));
    let guest = admission.admit(&envelope, &budget).await.unwrap();
    guest.acquire(Mode::Query).unwrap();
    assert_eq!(guest.view_identity().unwrap().version, token);
    let TransactionAdmissionResult::Query { host } = admission.take_result().unwrap().unwrap()
    else {
        panic!("query host absent");
    };
    host.finish_guest_access();
    host.retire().await.unwrap();
    drop((guest, host, admission));

    identity.namespace.generation += 1;
    let (admission, envelope, budget) =
        fixture.invocation_with_minimum(true, "future-view", Some(identity.token(&scope).unwrap()));
    assert_eq!(
        admission
            .admit(&envelope, &budget)
            .await
            .err()
            .unwrap()
            .code,
        PlatformErrorCode::StateConflict
    );
    assert!(admission.take_result().unwrap().is_none());
    assert_eq!(fixture.rows(Family::Command).await, 0);
    drop(admission);
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    fixture.shutdown().await;
}

#[tokio::test]
async fn real_query_refuses_old_schema_or_recovery_history_without_business_changes() {
    for epochs in [
        HistoryEpochs {
            schema: 2,
            recovery: 1,
        },
        HistoryEpochs {
            schema: 1,
            recovery: 2,
        },
    ] {
        let fixture = Fixture::new().await;
        let (token, _) = original_query(&fixture).await;
        fixture.change_history(epochs).await;
        let (admission, envelope, budget) =
            fixture.invocation_with_minimum(true, "old-view", Some(token));
        assert_eq!(
            admission
                .admit(&envelope, &budget)
                .await
                .err()
                .unwrap()
                .code,
            PlatformErrorCode::StateConflict
        );
        assert!(admission.take_result().unwrap().is_none());
        assert_eq!(fixture.rows(Family::State).await, 0);
        assert_eq!(fixture.rows(Family::Command).await, 0);
        drop(admission);
        assert!(fixture.native.snapshot().unwrap().physically_retired());
        let (current, scope) = original_query(&fixture).await;
        let identity =
            latent_state::session::version::ViewIdentity::from_token(&scope, &current).unwrap();
        assert_eq!(identity.epochs, epochs);
        fixture.shutdown().await;
    }
}

#[tokio::test]
async fn sealed_query_keeps_one_view_across_publication_but_not_revocation() {
    let fixture = Fixture::new().await;
    let (first, request, limits) = fixture.invocation(true, "before-write");
    let original = first.admit(&request, &limits).await.unwrap();
    original.acquire(Mode::Query).unwrap();
    let token = original.view_identity().unwrap().version;

    let (command, envelope, budget) = fixture.invocation(false, "write");
    let writer = command.admit(&envelope, &budget).await.unwrap();
    writer.acquire(Mode::Command).unwrap();
    // Pending publication advances the namespace before the session opens.
    // The guest, its command info and the retained authority must all see it.
    let scope = command.original_host_for_native_test().scope.clone();
    let mut observation =
        latent_state::session::version::ViewIdentity::from_token(&scope, &token).unwrap();
    observation.namespace.generation += 1;
    let pending = observation.token(&scope).unwrap();
    assert_eq!(writer.view_identity().unwrap().version, pending);
    assert_eq!(writer.command_info().unwrap().view.version, pending);
    assert_eq!(
        command
            .original_host_for_native_test()
            .authorization
            .namespace
            .record()
            .version,
        observation.namespace
    );
    writer
        .put(b"counter".to_vec(), value(b"published"))
        .await
        .unwrap();
    writer.finish_guest_access();
    let _ = budget.finalize_at(None, std::time::Instant::now());
    assert!(matches!(
        command
            .complete(success(b"done"), fixture.commit_control(&envelope, &budget))
            .await,
        ActivationOutcome::Succeeded(_)
    ));
    drop((writer, command));

    // The first access happens after the commit. It must still read the
    // snapshot bound to the returned token, never a later namespace.
    assert!(original.read(b"counter".to_vec()).await.unwrap().is_none());
    assert_eq!(original.view_identity().unwrap().version, token);
    let (next, update, grant) =
        fixture.invocation_with_minimum(true, "after-write", Some(token.clone()));
    let current = next.admit(&update, &grant).await.unwrap();
    current.acquire(Mode::Query).unwrap();
    observation.namespace.generation += 1;
    assert_eq!(
        current.view_identity().unwrap().version,
        observation.token(&scope).unwrap()
    );
    assert!(current.read(b"counter".to_vec()).await.unwrap().is_some());
    fixture.revoke();
    for host in [&original, &current] {
        assert_eq!(
            host.read(b"counter".to_vec()).await,
            Err(StateFailure::PermissionDenied)
        );
        host.finish_guest_access();
    }
    for admission in [&first, &next] {
        let TransactionAdmissionResult::Query { host } = admission.take_result().unwrap().unwrap()
        else {
            panic!("query host absent");
        };
        host.retire().await.unwrap();
    }
    drop((first, next, original, current));
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    assert_eq!(fixture.rows(Family::Command).await, 1);
    assert_eq!(fixture.rows(Family::State).await, 1);
    fixture.shutdown().await;
}

#[tokio::test]
async fn original_restored_store_refuses_queries_and_pending_before_review() {
    let fixture = Fixture::new().await;
    fixture.restore_paused().await;
    for query in [true, false] {
        let (admission, envelope, budget) = fixture.invocation(query, "restore-paused");
        assert_eq!(
            admission
                .admit(&envelope, &budget)
                .await
                .err()
                .unwrap()
                .code,
            PlatformErrorCode::Unavailable
        );
        assert!(admission.take_result().unwrap().is_none());
        drop(admission);
        assert!(fixture.native.snapshot().unwrap().physically_retired());
    }
    assert_eq!(fixture.rows(Family::Command).await, 0);
    assert_eq!(fixture.rows(Family::State).await, 0);
    fixture.shutdown().await;
}
