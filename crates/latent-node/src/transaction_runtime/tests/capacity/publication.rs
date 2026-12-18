//! Pause the actual protected writer on either side of original cancellation
//! acceptance. Only the test route waits. Neither the engine nor the commit
//! path needs a second implementation or fault injection support.
use super::*;
use crate::transaction_runtime::OriginalCommandCancelDisposition as Cancel;
use std::sync::{mpsc, Mutex};
use std::time::{Duration, Instant};
use tokio::sync::oneshot;

struct Pause {
    before: bool,
    reached: oneshot::Sender<()>,
    resume: mpsc::Receiver<()>,
}

impl Pause {
    fn wait(self) {
        self.reached.send(()).unwrap();
        self.resume.recv_timeout(Duration::from_secs(8)).unwrap();
    }
}

#[derive(Default)]
struct Route(Mutex<Option<Pause>>);

impl TransactionIngressFence for Route {
    fn with_current(
        &self,
        action: &mut dyn FnMut() -> Result<(), latent_core::PlatformError>,
    ) -> Result<(), latent_core::PlatformError> {
        let pause = self.0.lock().unwrap().take();
        match pause {
            Some(pause) if pause.before => {
                pause.wait();
                action()
            }
            Some(pause) => {
                action()?;
                pause.wait();
                Ok(())
            }
            None => action(),
        }
    }
}

#[tokio::test]
async fn withdrawing_waiter_before_original_accept_keeps_the_pending_command() {
    withdraw(true).await;
}

#[tokio::test]
async fn withdrawing_waiter_after_original_accept_keeps_the_committed_result() {
    withdraw(false).await;
}

async fn withdraw(before: bool) {
    let fixture = Fixture::with_staging_limits(one_slot()).await;
    // A committed outbox row is immediately eligible for dispatch. Its
    // worker shares the one native slot and can reacquire it between
    // writer retirement and the snapshot. Keep the durable row pending
    // so the capacity assertions observe only the original command.
    fixture.pause_effect_dispatch();
    let (admission, envelope, budget) = fixture.invocation(false, "disconnected-writer");
    let route = Arc::new(Route::default());
    let admission = Arc::try_unwrap(admission)
        .ok()
        .unwrap()
        .with_ingress_fence(route.clone());
    let guest = admission.admit(&envelope, &budget).await.unwrap();
    let TransactionAdmissionResult::Command { claim, host } =
        admission.take_result().unwrap().unwrap()
    else {
        panic!("no command");
    };
    let key = claim.record().key().clone();
    let original = fixture.original_cancellation_owner(&envelope);
    // Admission reserves one Result row even when no response exists.
    assert_eq!(fixture.rows(Family::Result).await, 1);
    guest.acquire(Mode::Command).unwrap();
    guest
        .put(b"counter".to_vec(), value(b"once"))
        .await
        .unwrap();
    guest
        .stage(staging::intent("approved-event"))
        .await
        .unwrap();
    guest.finish_guest_access();
    let _ = budget.finalize_at(None, Instant::now());
    let completion = CommandCompletion::new(
        claim,
        host,
        fixture.effects.clone(),
        fixture.time.clone(),
        fixture.commit_control(&envelope, &budget),
    )
    .unwrap();
    drop((guest, admission));
    let (reached, entered) = oneshot::channel();
    let (resume, release) = mpsc::sync_channel(1);
    *route.0.lock().unwrap() = Some(Pause {
        before,
        reached,
        resume: release,
    });
    // The activation owner survives loss of its caller. Dropping the physical
    // completion task itself would discard the cleanup witness and correctly
    // quarantine this dispatcher until process recovery.
    let (respond, waiter) = oneshot::channel();
    let writer = tokio::spawn(async move {
        let disposition = Box::pin(completion.finish(success(b"original reply"))).await;
        assert!(respond.send(disposition).is_err());
    });
    tokio::time::timeout(Duration::from_secs(6), entered)
        .await
        .unwrap()
        .unwrap();
    drop(waiter);
    assert_eq!(
        original.cancel("client disconnected"),
        if before {
            Cancel::Requested
        } else {
            Cancel::RecoveryRequired
        }
    );
    let io = fixture.protected_store().snapshot().unwrap();
    assert_eq!(io.active_writes, 1);
    assert!(io.retained_operation_bytes > 0);
    assert_eq!(fixture.native.snapshot().unwrap().ordinary.slots, 1);
    assert!(fixture
        .owners
        .reserve_ingress(512, Instant::now() + Duration::from_secs(1))
        .is_err());

    resume.send(()).unwrap();
    tokio::time::timeout(Duration::from_secs(6), writer)
        .await
        .unwrap()
        .unwrap();
    let retired = fixture.native.snapshot().unwrap();
    assert!(retired.physically_retired(), "{retired:?}");
    let next = fixture
        .owners
        .reserve_ingress(512, Instant::now() + Duration::from_secs(1))
        .unwrap();
    assert_eq!(fixture.native.snapshot().unwrap().ordinary.slots, 1);
    drop(next);
    assert!(fixture.native.snapshot().unwrap().physically_retired());
    let (command, body) = fixture.inspect(key).await;
    assert_eq!(fixture.rows(Family::Command).await, 1);
    assert_eq!(fixture.rows(Family::Result).await, 1);
    if before {
        assert_eq!(command.outcome(), Outcome::Pending);
        assert!(body.is_none());
        assert_eq!(fixture.rows(Family::State).await, 0);
        assert_eq!(fixture.rows(Family::Outbox).await, 0);
    } else {
        assert_eq!(command.outcome(), Outcome::Committed);
        assert_eq!(body.unwrap().value().unwrap().bytes, b"original reply");
        assert_eq!(fixture.rows(Family::State).await, 1);
        assert_eq!(fixture.rows(Family::Outbox).await, 1);
    }
    fixture.shutdown().await;
}
