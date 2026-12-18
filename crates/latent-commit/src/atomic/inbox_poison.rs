//! Reviewed broker settlement for an original, proven invalid-input abort.
use super::{
    accounting, attempt_row_key, command_row_key, id, result_row_key,
    retention::ExpiredResult,
    validation::{command_metadata_bytes, read_result},
    writer::{row_charge, Usage},
    AtomicError, CommandRecord, CommandTime, DurableResult, Identity, InboxAbortSelector,
    InboxDeliveryInspection, InboxDeliveryStatus, InboxPoisonReview, Outcome,
};
use latent_core::{PlatformErrorCode, StateNamespaceId, TenantId};
use latent_state::{
    embedded::{
        AtomicBatch, EmbeddedStore, ExpectedRow, FencedStoreError, ReadView, RowMutation,
        StoreBinding,
    },
    inbox_scope::{require_existing, InboxScope},
    recovery::{maintenance::namespace_expectations, namespace_resume::NamespaceRecoveryView},
};

pub struct InboxPoisonRequest<'a> {
    pub scope: &'a InboxScope,
    pub operation: &'a str,
    pub recovery_scope: &'a str,
    pub sequence: u64,
    pub expected_abort: InboxAbortSelector,
    pub expected_view: &'a [u8],
    pub checkpoint_generation: u64,
    pub review_operation_id: &'a str,
    pub reviewer: &'a str,
}

pub enum InboxPoisonDecision {
    AlreadyReviewed(InboxPoisonReview),
    Prepared(PreparedInboxPoisonReview),
}

pub struct PreparedInboxPoisonReview {
    store: StoreBinding,
    batch: AtomicBatch,
    review: InboxPoisonReview,
    result_expires: u64,
}

impl PreparedInboxPoisonReview {
    /// Preparation is read-only. Retry admission and this review both compare
    /// the exact previous command row when accepting their one durable write.
    pub fn prepare(
        view: &ReadView,
        request: &InboxPoisonRequest<'_>,
        time: CommandTime,
        mut authorize: impl FnMut(Option<&CommandRecord>) -> Result<(), AtomicError>,
    ) -> Result<InboxPoisonDecision, AtomicError> {
        authorize(None)?;
        id(request.review_operation_id)?;
        id(request.reviewer)?;
        if request.checkpoint_generation == 0 {
            return Err(AtomicError::Invalid);
        }
        let scope_guard = require_existing(view, request.scope)?;
        let observed = super::inspect_inbox_delivery_status(
            view,
            request.scope,
            request.operation,
            request.recovery_scope,
            request.sequence,
        )?;
        if !matches!(
            observed,
            Some(InboxDeliveryStatus::Retained(InboxDeliveryInspection {
                outcome: Outcome::Aborted,
                abort: Some(abort),
                ..
            })) if abort == request.expected_abort
        ) {
            return Err(AtomicError::Conflict);
        }
        let command = command_row_key(request.expected_abort.command);
        let before = command_metadata_bytes(view, &command)?.ok_or(AtomicError::Corrupt)?;
        let mut record = CommandRecord::decode(&before)?;
        authorize(Some(&record))?;
        time.check(record.clock_floor())?;
        if time.unix_millis >= record.identity_expires() {
            return Err(AtomicError::Expired);
        }
        let operation = Identity::derive(
            b"lsf-inbox-poison-review-v1\0",
            &[
                &record.id().0,
                &request.expected_abort.owner_fence.0,
                request.reviewer.as_bytes(),
                request.review_operation_id.as_bytes(),
                request.expected_view,
                &request.checkpoint_generation.to_le_bytes(),
            ],
        );
        if let Some(review) = record.inbox_poison_review() {
            time.check(review.reviewed_at())?;
            return if review.operation() == operation {
                let _ = view.is_empty()?;
                Ok(InboxPoisonDecision::AlreadyReviewed(review))
            } else {
                Err(AtomicError::Conflict)
            };
        }
        if !record.accounted || !record.retention_review.is_empty() {
            return Err(AtomicError::Conflict);
        }
        let tenant = TenantId(record.key.tenant.clone());
        let namespace_id = StateNamespaceId(record.key.namespace.clone());
        let current = NamespaceRecoveryView::capture(view, &tenant, &namespace_id)?;
        if current.view_token()? != request.expected_view {
            return Err(AtomicError::Conflict);
        }
        if time.unix_millis >= record.result_expires {
            return Err(AtomicError::Expired);
        }
        let result_key = result_row_key(record.id(), record.attempt());
        let result_bytes = read_result(view, &result_key)?.ok_or(AtomicError::Corrupt)?;
        if result_bytes.starts_with(b"LCE\0") {
            ExpiredResult::decode(&result_bytes)?.verify(&record)?;
            return Err(AtomicError::Expired);
        }
        let result = DurableResult::decode(&result_bytes)?;
        result.verify(&record)?;
        if result.code() != Some(PlatformErrorCode::InvalidArgument.wire_code()) {
            return Err(AtomicError::Invalid);
        }
        let mut expectations = namespace_expectations(
            view,
            &tenant,
            &namespace_id,
            super::incarnation(record.key())?,
        )?
        .to_vec();
        let (mut usage, usage_key, usage_before) = Usage::read(view, record.key())?;
        if !usage.accounted || usage_before.is_none() {
            return Err(AtomicError::Corrupt);
        }
        let attempt = attempt_row_key(record.id(), record.attempt());
        let review = InboxPoisonReview {
            operation,
            reviewed_at: time.unix_millis,
        };
        record.inbox_poison_review = Some(review);
        let reviewed = record.encode()?;
        for key in [&command, &attempt] {
            let added = row_charge(key, &reviewed)?;
            usage.result_bytes = usage
                .result_bytes
                .checked_sub(row_charge(key, &before)?)
                .and_then(|bytes| bytes.checked_add(added))
                .ok_or(AtomicError::Limit)?;
        }
        usage.check(&current.namespace)?;
        expectations.extend([
            scope_guard,
            ExpectedRow {
                key: command.clone(),
                value: Some(before.clone()),
            },
            ExpectedRow {
                key: attempt.clone(),
                value: Some(before),
            },
            ExpectedRow {
                key: result_key,
                value: Some(result_bytes),
            },
            ExpectedRow {
                key: usage_key.clone(),
                value: usage_before,
            },
        ]);
        let mut batch = AtomicBatch {
            expectations,
            mutations: vec![
                RowMutation {
                    key: command,
                    value: Some(reviewed.clone()),
                },
                RowMutation {
                    key: attempt,
                    value: Some(reviewed),
                },
                RowMutation {
                    key: usage_key,
                    value: Some(usage.encode()?),
                },
            ],
        };
        accounting::apply(view, &tenant, &mut batch)?;
        Ok(InboxPoisonDecision::Prepared(Self {
            store: view.binding(),
            batch,
            review,
            result_expires: record.result_expires,
        }))
    }

    pub fn publish(
        self,
        store: &EmbeddedStore,
        accept: impl FnOnce() -> Result<CommandTime, AtomicError>,
    ) -> Result<InboxPoisonReview, AtomicError> {
        if !store.is_bound_to(&self.store) {
            return Err(AtomicError::PermissionDenied);
        }
        store
            .apply_fenced(self.batch, || {
                let time = accept()?;
                time.check(self.review.reviewed_at)?;
                if time.unix_millis >= self.result_expires {
                    return Err(AtomicError::Expired);
                }
                Ok(())
            })
            .map_err(|error| match error {
                FencedStoreError::Store(error) => AtomicError::from(error),
                FencedStoreError::Fence(error) => error,
            })?;
        Ok(self.review)
    }
}
