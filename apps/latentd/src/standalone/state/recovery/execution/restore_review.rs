//! Approve exactly the operator-reviewed restored window on the paused view.
use super::{digest, Codecs};
use latent_state::{
    embedded::{AtomicBatch, ExpectedRow, Family, ReadView, RowKey, StoreError},
    namespace::{
        compatibility::RetainedInventory,
        history::{history_key, HistoryStatus},
        namespace_record_key, NamespaceStatus,
    },
    recovery::{
        guard_key, namespace_resume::NamespaceRecoveryView, RecoveryGuard, RecoveryStatus,
    },
};

pub(super) struct PreparedReview {
    pub batch: AtomicBatch,
    pub report: serde_json::Value,
}

pub(super) fn status(guard: &RecoveryGuard) -> serde_json::Value {
    let status = match guard.status() {
        RecoveryStatus::Staging => "staging",
        RecoveryStatus::ReconciliationRequired => "reconciliation-required",
        RecoveryStatus::ReviewAccepted => "review-accepted",
    };
    serde_json::json!({
        "status": status,
        "restoreOperationDigest": digest(guard.operation_digest()),
        "snapshotDigest": digest(guard.snapshot_digest()),
        "windowDigest": digest(guard.window_digest()),
        "acceptedReviewDigest": (guard.status() == RecoveryStatus::ReviewAccepted)
            .then(|| digest(guard.review_digest())),
    })
}

pub(super) fn prepare(
    view: &ReadView,
    codecs: &Codecs,
    observed: &NamespaceRecoveryView,
    inventory: &RetainedInventory,
    expected_view: &[u8],
    snapshot: &str,
    acknowledged_window: &str,
) -> Result<PreparedReview, StoreError> {
    prepare_selected(
        view,
        observed,
        inventory,
        ReviewInput {
            expected_view,
            snapshot,
            acknowledged_window,
            review: codecs.review,
        },
        || codecs.check(),
    )
}

struct ReviewInput<'a> {
    expected_view: &'a [u8],
    snapshot: &'a str,
    acknowledged_window: &'a str,
    review: [u8; 32],
}

fn prepare_selected(
    view: &ReadView,
    observed: &NamespaceRecoveryView,
    inventory: &RetainedInventory,
    input: ReviewInput<'_>,
    current: impl FnOnce() -> Result<(), StoreError>,
) -> Result<PreparedReview, StoreError> {
    let snapshot =
        super::super::assets::digest_bytes(input.snapshot).map_err(|_| StoreError::Invalid)?;
    let window = super::super::assets::digest_bytes(input.acknowledged_window)
        .map_err(|_| StoreError::Invalid)?;
    let guard = observed.guard.as_ref().ok_or(StoreError::Unavailable)?;
    if observed.namespace.status != NamespaceStatus::Quiescing
        || observed.history.status != HistoryStatus::ReconciliationRequired
        || guard.snapshot_digest() != snapshot
        || guard.window_digest() != window
        || observed.view_token()? != input.expected_view
        || RecoveryGuard::capture(view)?.as_ref() != Some(guard)
    {
        return Err(StoreError::Conflict);
    }
    let replay = guard.status() == RecoveryStatus::ReviewAccepted;
    if replay && guard.review_digest() != input.review {
        return Err(StoreError::Conflict);
    }
    inventory
        .require_retirement_drained()
        .map_err(|_| StoreError::Unavailable)?;
    let mut batch = if replay {
        current()?;
        // A replay discloses the original decision, but it still passes through
        // the current writer fence. It must not bypass a concurrent resume or
        // replacement of the original restored guard.
        AtomicBatch {
            expectations: vec![ExpectedRow {
                key: guard_key(),
                value: Some(guard.encode()?),
            }],
            mutations: vec![],
        }
    } else {
        guard.prepare_reviewed(view, input.review, |_, _, _| current())?
    };
    let namespace = &observed.namespace;
    let record = RowKey {
        family: Family::Namespace,
        key: namespace_record_key(&namespace.tenant, &namespace.id)
            .map_err(|_| StoreError::Corrupt)?,
    };
    let history = history_key(
        &namespace.tenant,
        &namespace.id,
        namespace.version.incarnation,
    )
    .map_err(|_| StoreError::Corrupt)?;
    for (key, value) in [
        (
            record,
            namespace.encode().map_err(|_| StoreError::Corrupt)?,
        ),
        (
            history,
            observed.history.encode().map_err(|_| StoreError::Corrupt)?,
        ),
    ] {
        if view.get(&key)?.as_deref() != Some(value.as_slice()) {
            return Err(StoreError::Conflict);
        }
        batch.expectations.push(ExpectedRow {
            key,
            value: Some(value),
        });
    }
    Ok(PreparedReview {
        batch,
        report: serde_json::json!({
            "action":"review",
            "restoreOperationDigest": digest(guard.operation_digest()),
            "snapshotDigest": digest(snapshot),
            "windowDigest": digest(window),
            "reviewDigest": digest(input.review),
            "replay": replay,
        }),
    })
}

#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
mod tests;
