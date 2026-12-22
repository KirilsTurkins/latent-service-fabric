use std::sync::Arc;

use crate::dispatch_store::DispatchCatalog;
use latent_state::embedded::StoreError;
use latent_state::protected_store::{ProtectedStoreDispatcher, ProtectedStoreError};
use latent_state::store_io::{StoreIoError, StoreIoKind, StoreIoOwner};

use super::capacity::AttemptCapacity;
use super::store;
use super::worker::{ReceiptWork, Services};
use super::{DispatcherConfig, DispatcherError};

pub(super) async fn drive(
    services: Arc<Services>,
    jobs: StoreIoOwner<Arc<Services>>,
    config: DispatcherConfig,
    role: ProtectedStoreDispatcher,
    mut receipts: tokio::sync::mpsc::Receiver<ReceiptWork>,
) {
    let mut cursor = None;
    let mut pending_receipt = None;
    let mut previous_observation = None;
    let mut next_observation = tokio::time::Instant::now();
    loop {
        // Drain one bounded wave before the next scan. Keep the receipt and
        // all its reservations if the protected writer is backpressured.
        for _ in 0..config.workers {
            let Some(receipt) = pending_receipt.take().or_else(|| receipts.try_recv().ok()) else {
                break;
            };
            if let Some(pending) = record(&services, receipt).await {
                pending_receipt = Some(pending);
                break;
            }
        }
        let (closed, commands_retired) =
            services.shared.state.lock().map_or((true, false), |state| {
                (state.closed, state.command_owners == 0)
            });
        match jobs.snapshot() {
            Ok(snapshot)
                if closed
                    && commands_retired
                    && snapshot.physically_retired()
                    && pending_receipt.is_none()
                    && receipts.is_empty() =>
            {
                break
            }
            Err(error) => services.shared.fail(error.into()),
            _ => {}
        }
        if pending_receipt.is_none() && services.shared.available() {
            for _ in 0..config.scan_pages_per_tick {
                match scan(&services, &jobs, &config, cursor.clone()).await {
                    Ok(next) => {
                        cursor = next;
                        if cursor.is_none() {
                            break;
                        }
                    }
                    Err(error) if backpressure(error) => break,
                    Err(error) => {
                        services.shared.fail(error);
                        break;
                    }
                }
            }
        }
        // Recount history only when the outbox may have changed. Polls still
        // advance the age of pending work. Fresh management reads always use
        // refresh_counts; the due index and admission never use this snapshot.
        if tokio::time::Instant::now() >= next_observation {
            match store::periodic_counts(&services.store, previous_observation.take()).await {
                Ok(observed) => {
                    let counts = observed.counts;
                    previous_observation = Some(observed);
                    let counts_time = services.time.observe();
                    let mut state = services
                        .shared
                        .state
                        .lock()
                        .unwrap_or_else(std::sync::PoisonError::into_inner);
                    state.counts = counts;
                    state.counts_time = counts_time;
                }
                Err(error) if backpressure(error) => {}
                Err(error) => services.shared.fail(error),
            }
            next_observation = tokio::time::Instant::now() + config.poll_interval;
        }
        // Exactly one scheduling owner and timer; receipt persistence is served
        // first. Fixed workers wait on bounded receipt slots, never own timers.
        tokio::select! {
            // Notifications may coalesce when several workers finish together.
            // Receiving directly keeps already queued receipts moving without
            // waiting for another poll interval. A backpressured receipt stays
            // the sole pending owner and is retried on the normal schedule.
            receipt = receipts.recv(), if pending_receipt.is_none() => {
                pending_receipt = receipt;
            },
            () = services.shared.notify.notified() => {},
            () = tokio::time::sleep_until(next_observation) => {},
        }
    }
    let safe = services
        .authority
        .owners()
        .is_ok_and(|owners| owners.physical == 0)
        && services
            .shared
            .state
            .lock()
            .is_ok_and(|state| state.effects_empty());
    if safe {
        role.retire().await;
    } else {
        drop(role);
    }
    services
        .shared
        .state
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
        .scheduling_retired = true;
}

async fn scan(
    services: &Services,
    jobs: &StoreIoOwner<Arc<Services>>,
    config: &DispatcherConfig,
    cursor: Option<Vec<u8>>,
) -> Result<Option<Vec<u8>>, DispatcherError> {
    let page = store::candidates(
        &services.store,
        services.time.observe(),
        cursor,
        config.page_rows,
        config.page_bytes,
    )
    .await?;
    for candidate in page.rows {
        let Some(mut guard) = services.shared.admit(
            &candidate.authority.scope().tenant,
            &candidate.due.effect,
            config,
        ) else {
            continue;
        };
        let capacity = match AttemptCapacity::reserve(services, &candidate) {
            Ok(capacity) => capacity,
            Err(error) if super::capacity::transient(error) => continue,
            Err(error) => return Err(error),
        };
        guard.retain_capacity(Arc::clone(&capacity));
        match jobs.submit(
            StoreIoKind::Read,
            DispatcherConfig::ATTEMPT_BYTES,
            move |services| {
                super::worker::run(services, candidate, guard, capacity);
            },
        ) {
            Ok(job) => drop(job), // Detach result observation; accepted work still runs once.
            Err(error) => {
                let reason = error.reason;
                drop(error.operation); // Never started: its guard releases bounded admission.
                if !matches!(
                    reason,
                    StoreIoError::QueueFull
                        | StoreIoError::AcceptedFull
                        | StoreIoError::ByteBudget
                        | StoreIoError::AdmissionClosed
                ) {
                    return Err(reason.into());
                }
            }
        }
    }
    Ok(page.resume)
}

async fn record(services: &Services, receipt: ReceiptWork) -> Option<ReceiptWork> {
    let epoch = services.epoch;
    let time = services.time.observe();
    let attempt = receipt.attempt.clone();
    let mut durable = receipt.outcome.receipt.clone();
    durable.observed_at_millis = time.unix_millis;
    let retry = receipt.outcome.retry;
    let persist = receipt
        .sample
        .span(latent_core::measurement::Stage::EffectPersist);
    let result = receipt
        .sample
        .instrument(store::call_retaining(
            &services.store,
            StoreIoKind::Write,
            super::capacity::RECEIPT_BYTES,
            Arc::clone(&receipt.capacity),
            move |store| {
                DispatchCatalog::complete(store, epoch, &attempt, durable, retry, time).map(|_| ())
            },
        ))
        .await;
    drop(persist);
    if result
        .as_ref()
        .is_err_and(|error| admission_backpressure(*error))
    {
        return Some(receipt);
    }
    if let Err(error) = &result {
        services.shared.fail(*error);
    }
    let _ = receipt.completed.send(result);
    None
}

pub(super) fn backpressure(error: DispatcherError) -> bool {
    admission_backpressure(error)
        || matches!(
            error,
            DispatcherError::ProtectedStore(ProtectedStoreError::Store(StoreError::Capacity))
        )
}

fn admission_backpressure(error: DispatcherError) -> bool {
    matches!(
        error,
        DispatcherError::ProtectedStore(ProtectedStoreError::Io(
            StoreIoError::QueueFull | StoreIoError::AcceptedFull | StoreIoError::ByteBudget
        ))
    )
}
