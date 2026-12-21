//! Worker-borrowed admission and complete-envelope writer.

#[cfg(target_os = "linux")]
mod payloads;
#[cfg(target_os = "linux")]
pub use payloads::{CapturedLocalPayload, PayloadAttachment, PayloadAttachmentTarget};

use super::{
    codec::{Decoder, Encoder, METADATA_BYTES},
    command_identity, fingerprint, id, incarnation,
    record::{attempt_row_key, command_row_key, outcome_tag, result_row_key},
    AdmissionInput, AtomicError, CommandAccess, CommandRecord, CommandTime, DurableResult,
    Identity, Outcome,
};
use latent_core::{
    transaction_contract::{CommandKey, Value},
    StateNamespaceId, TenantId,
};
use latent_effects::authority::{
    CommitLink, DurableEffectAuthority, EffectAuthorityOwner, EffectScope, EffectTime,
};
use latent_state::{
    embedded::{
        AtomicBatch, EmbeddedStore, ExpectedRow, Family, FencedStoreError, ReadView, RowKey,
        RowMutation,
    },
    namespace::{namespace_record_key, NamespacePins, NamespaceRecord, NamespaceStatus},
    reservation::{reservation_key, LogicalReservation},
    session::StatePlan,
};

pub enum AdmissionDecision {
    New(PreparedAdmission),
    Existing(CommandRecord),
}
/// Result of publishing a first-attempt claim, including a concurrent winner.
pub enum PublishedAdmission {
    New(AdmittedCommand),
    Existing(CommandRecord),
}
pub struct PreparedAdmission {
    record: CommandRecord,
    batch: AtomicBatch,
    scope_guard: Option<ExpectedRow>,
}
/// Once-only host claim, deliberately not cloneable or reconstructible from a
/// caller-supplied receipt. The runtime owns physical executor/IO guards separately.
pub struct AdmittedCommand {
    pub(super) record: CommandRecord,
    pub(super) expected: Vec<u8>,
    pub(super) physical: std::sync::Arc<super::ownership::AttemptState>,
    #[cfg(target_os = "linux")]
    pub(super) payload_session:
        Option<latent_capabilities::broker::SessionResourceTableReservation>,
}
pub struct CompleteEnvelope {
    claim: AdmittedCommand,
    terminal: CommandRecord,
    result: DurableResult,
    batch: AtomicBatch,
    authorities: Vec<DurableEffectAuthority>,
    old_state_payloads: Vec<latent_state::payload_references::StatePayloadLink>,
    state_binding: Option<latent_state::embedded::StoreBinding>,
    state_detach_only: bool,
    #[cfg(target_os = "linux")]
    payloads: Vec<latent_blobs::provider::CapturedLocalPayload>,
    #[cfg(target_os = "linux")]
    retired_payload_session: Option<latent_capabilities::broker::RetiredCapabilitySession>,
}

/// Verify an already-published source against the authenticated inbox identity
/// in the same view used by the transaction writer. This grants no authority.
pub fn verify_inbox_scope(
    view: &ReadView,
    key: &CommandKey,
    inbox: &super::InboxIdentity,
    scope: &latent_state::inbox_scope::InboxScope,
) -> Result<ExpectedRow, AtomicError> {
    if key.tenant != scope.tenant
        || key.namespace != scope.namespace
        || incarnation(key)? != scope.incarnation
        || key.entity != scope.entity
        || inbox.provider != scope.provider
        || inbox.binding != scope.input_binding()?
    {
        return Err(AtomicError::Conflict);
    }
    Ok(latent_state::inbox_scope::require_existing(view, scope)?)
}

/// A bounded closed observation of the namespace expectation in an actually
/// prepared complete envelope. This is not a grant or a durable disposition.
pub struct EnvelopeNamespaceExpectation {
    expected: ExpectedRow,
    outcome: Outcome,
}
impl EnvelopeNamespaceExpectation {
    #[must_use]
    pub fn is_technical_abort(&self) -> bool {
        self.outcome == Outcome::Aborted
    }
    #[must_use]
    pub fn matches(&self, expected: &ExpectedRow) -> bool {
        self.expected.key == expected.key && self.expected.value == expected.value
    }

    #[must_use]
    pub fn retained_bytes(&self) -> usize {
        self.expected.key.key.len() + self.expected.value.as_ref().map_or(0, Vec::len) + 256
    }
}
pub enum PreparedDisposition {
    Confirmed {
        command: Box<CommandRecord>,
        result: Box<DurableResult>,
    },
    KnownNotCommitted {
        command: Box<AdmittedCommand>,
        reason: AtomicError,
    },
    RecoveryRequired {
        identity: Box<CommandRecord>,
    },
}

impl PreparedAdmission {
    #[allow(
        clippy::too_many_lines,
        reason = "Keep every admission expectation and reservation in one reviewable atomic plan"
    )]
    pub fn prepare(
        view: &ReadView,
        input: AdmissionInput,
        time: CommandTime,
        mut authorize: impl FnMut(CommandAccess, Option<&CommandRecord>) -> Result<(), AtomicError>,
    ) -> Result<AdmissionDecision, AtomicError> {
        authorize(CommandAccess::Admit, None)?;
        latent_state::tenant::inspect(view, &TenantId(input.key.tenant.clone()))?;
        time.check(0)?;
        input.source.validate()?;
        id(&input.result_read_policy)?;
        input.result_policy.validate()?;
        if input.owner_epoch == 0 || input.source.input_format != input.fingerprint.input_format {
            return Err(AtomicError::Invalid);
        }
        let command_id = command_identity(&input.key)?;
        let fingerprint = fingerprint(&input.fingerprint, input.inbox.as_ref())?;
        let key = command_row_key(command_id);
        if let Some(bytes) = view.get(&key)? {
            if super::RetiredCommand::is_present(&bytes) {
                let floor = super::RetiredCommand::decode(&bytes)?;
                floor.verify_key(&input.key)?;
                time.check(floor.retired_at())?;
                return Err(AtomicError::Expired);
            }
            let existing = CommandRecord::decode(&bytes)?;
            authorize(CommandAccess::Replay, Some(&existing))?;
            if existing.key != input.key || existing.fingerprint != fingerprint {
                return Err(AtomicError::Conflict);
            }
            time.check(existing.clock_floor)?;
            // Replay authorization can outlive the coherent admission view.
            let _ = view.is_empty()?;
            return Ok(AdmissionDecision::Existing(existing));
        }
        let terminal_inbox = input
            .inbox
            .as_ref()
            .map(|inbox| inbox.row_key(&input.key))
            .transpose()?;
        if let Some(key) = &terminal_inbox {
            // A new operation or caller can select a different command key for
            // the same broker input. A terminal marker still owns that input.
            if view.get_bounded(key, 86)?.is_some() {
                return Err(AtomicError::Conflict);
            }
        }
        let (mut namespace, namespace_key, namespace_bytes) =
            namespace(view, &input.key, &input.source.state_schema)?;
        let result_expires = time
            .unix_millis
            .checked_add(input.result_policy.result_millis)
            .ok_or(AtomicError::Limit)?;
        let identity_expires = time
            .unix_millis
            .checked_add(input.result_policy.identity_millis)
            .ok_or(AtomicError::Limit)?;
        let record = CommandRecord {
            accounted: true,
            retention_review: vec![],
            inbox_poison_review: None,
            key: input.key,
            id: command_id,
            fingerprint,
            source: input.source,
            result_read_policy: input.result_read_policy,
            result_policy: input.result_policy,
            admitted_at: time.unix_millis,
            clock_floor: time.unix_millis,
            result_expires,
            identity_expires,
            owner_epoch: input.owner_epoch,
            attempt: 1,
            outcome: Outcome::Pending,
            completed_at: 0,
            committed_version: None,
            committed_view_token: vec![],
            result_digest: Identity([0; 32]),
            effects: vec![],
            inbox: input.inbox,
            abort_proof: None,
        };
        let reserve = record.result_policy.reservation_for(record.accounted)?;
        let (mut usage, usage_key, usage_bytes) = Usage::read(view, &record.key)?;
        if !usage.accounted {
            return Err(AtomicError::UnsupportedFormat);
        }
        if usage_bytes.is_none() {
            usage.result_bytes = row_charge(&usage_key, &usage.encode()?)?;
        }
        usage.results = usage.results.checked_add(1).ok_or(AtomicError::Limit)?;
        usage.result_bytes = usage
            .result_bytes
            .checked_add(reserve)
            .ok_or(AtomicError::Limit)?;
        usage.reserved = usage
            .reserved
            .checked_add(reserve)
            .ok_or(AtomicError::Limit)?;
        usage.recovery_reserved = usage
            .recovery_reserved
            .checked_add(METADATA_BYTES as u64)
            .ok_or(AtomicError::Limit)?;
        usage.check(&namespace)?;
        namespace.pins.retained_results = namespace
            .pins
            .retained_results
            .checked_add(1)
            .ok_or(AtomicError::Limit)?;
        namespace.version.generation = namespace
            .version
            .generation
            .checked_add(1)
            .ok_or(AtomicError::Limit)?;
        let encoded = record.encode()?;
        let reservation = reservation_key(&record.id.0)?;
        let attempt_key = attempt_row_key(record.id, record.attempt);
        let result_key = result_row_key(record.id, record.attempt);
        let mut batch = AtomicBatch {
            expectations: vec![
                ExpectedRow {
                    key: key.clone(),
                    value: None,
                },
                ExpectedRow {
                    key: attempt_key.clone(),
                    value: None,
                },
                ExpectedRow {
                    key: result_key.clone(),
                    value: None,
                },
                ExpectedRow {
                    key: namespace_key.clone(),
                    value: Some(namespace_bytes),
                },
                ExpectedRow {
                    key: usage_key.clone(),
                    value: usage_bytes,
                },
                ExpectedRow {
                    key: reservation.clone(),
                    value: None,
                },
            ],
            mutations: vec![
                RowMutation {
                    key,
                    value: Some(encoded.clone()),
                },
                RowMutation {
                    key: attempt_key,
                    value: Some(encoded),
                },
                RowMutation {
                    key: result_key,
                    value: Some(pending_result(&record)),
                },
                RowMutation {
                    key: namespace_key,
                    value: Some(namespace.encode().map_err(|_| AtomicError::Invalid)?),
                },
                RowMutation {
                    key: usage_key,
                    value: Some(usage.encode()?),
                },
                RowMutation {
                    key: reservation,
                    value: Some(
                        LogicalReservation {
                            generation: 1,
                            bytes: reserve,
                        }
                        .encode_accounted()?,
                    ),
                },
            ],
        };
        super::accounting::apply(view, &TenantId(record.key.tenant.clone()), &mut batch)?;
        if let Some(key) = terminal_inbox {
            batch.expectations.push(ExpectedRow { key, value: None });
        }
        Ok(AdmissionDecision::New(Self {
            record,
            batch,
            scope_guard: None,
        }))
    }
    #[must_use]
    pub fn record(&self) -> &CommandRecord {
        &self.record
    }
    #[must_use]
    pub fn batch(&self) -> &AtomicBatch {
        &self.batch
    }
    /// Attach the current matching source row to the pending and final writers,
    /// including an explicitly prepared retry. This adds a source expectation,
    /// not an abort proof or permission to start another attempt.
    pub fn fence_inbox_scope(
        mut self,
        view: &ReadView,
        scope: &latent_state::inbox_scope::InboxScope,
    ) -> Result<Self, AtomicError> {
        let inbox = self.record.inbox.as_ref().ok_or(AtomicError::Invalid)?;
        let expected = verify_inbox_scope(view, &self.record.key, inbox, scope)?;
        if self.scope_guard.is_some()
            || self
                .batch
                .expectations
                .iter()
                .any(|row| row.key == expected.key)
            || self
                .batch
                .mutations
                .iter()
                .any(|row| row.key == expected.key)
        {
            return Err(AtomicError::Invalid);
        }
        self.batch.expectations.push(expected.clone());
        self.scope_guard = Some(expected);
        Ok(self)
    }
    pub fn publish(
        self,
        store: &EmbeddedStore,
        final_accept: impl FnOnce() -> Result<(), AtomicError>,
    ) -> Result<AdmittedCommand, AtomicError> {
        let expected = self.record.encode()?;
        store
            .apply_fenced(self.batch, final_accept)
            .map_err(fenced_error)?;
        let physical = super::ownership::AttemptState::new(
            self.record.clone(),
            expected.clone(),
            self.scope_guard.clone(),
        );
        Ok(AdmittedCommand {
            record: self.record,
            expected,
            physical,
            #[cfg(target_os = "linux")]
            payload_session: None,
        })
    }

    /// Publish a first attempt or observe an identical claim that won its CAS.
    /// Only an engine expectation conflict permits the fresh, authorized read;
    /// a failed authority fence or uncertain write is never retried or replaced.
    /// Re-observe the original protected clock only for a present winner: a
    /// competing admission may have captured a later floor than this caller.
    /// The observation does not renew this caller's admission or deadline.
    pub fn publish_or_existing(
        self,
        store: &EmbeddedStore,
        current_time: impl FnOnce() -> Result<CommandTime, AtomicError>,
        final_accept: impl FnOnce() -> Result<(), AtomicError>,
        mut authorize: impl FnMut(CommandAccess, Option<&CommandRecord>) -> Result<(), AtomicError>,
    ) -> Result<PublishedAdmission, AtomicError> {
        if self.record.attempt != 1 {
            return Err(AtomicError::Invalid);
        }
        let expected = self.record.encode()?;
        match store.apply_fenced(self.batch, final_accept) {
            Ok(()) => {
                let physical = super::ownership::AttemptState::new(
                    self.record.clone(),
                    expected.clone(),
                    self.scope_guard.clone(),
                );
                Ok(PublishedAdmission::New(AdmittedCommand {
                    record: self.record,
                    expected,
                    physical,
                    #[cfg(target_os = "linux")]
                    payload_session: None,
                }))
            }
            Err(FencedStoreError::Store(latent_state::embedded::StoreError::Conflict)) => {
                let view = store.snapshot()?;
                if let Some(guard) = &self.scope_guard {
                    if view.get(&guard.key)? != guard.value {
                        return Err(AtomicError::Conflict);
                    }
                }
                let bytes = view
                    .get(&command_row_key(self.record.id))?
                    .ok_or(AtomicError::Conflict)?;
                let time = current_time()?;
                if super::RetiredCommand::is_present(&bytes) {
                    let floor = super::RetiredCommand::decode(&bytes)?;
                    floor.verify_key(&self.record.key)?;
                    time.check(floor.retired_at())?;
                    return Err(AtomicError::Expired);
                }
                let existing = CommandRecord::decode(&bytes)?;
                authorize(CommandAccess::Replay, Some(&existing))?;
                if existing.key != self.record.key
                    || existing.fingerprint != self.record.fingerprint
                {
                    return Err(AtomicError::Conflict);
                }
                time.check(existing.clock_floor)?;
                // Clock observation and authorization may outlive the
                // coherent source/command view used to recover this winner.
                let _ = view.is_empty()?;
                Ok(PublishedAdmission::Existing(existing))
            }
            Err(error) => Err(fenced_error(error)),
        }
    }

    /// Publish an explicit retry or recover the same retry's winning receipt.
    /// Only a definite engine CAS conflict permits a fresh authorized read.
    pub fn publish_retry_or_existing(
        self,
        store: &EmbeddedStore,
        input: &AdmissionInput,
        request: &RetryRequest,
        current_time: impl FnOnce() -> Result<CommandTime, AtomicError>,
        final_accept: impl FnOnce() -> Result<(), AtomicError>,
        mut authorize: impl FnMut(CommandAccess, Option<&CommandRecord>) -> Result<(), AtomicError>,
    ) -> Result<PublishedAdmission, AtomicError> {
        if self.record.attempt <= 1
            || self.record.key != input.key
            || self.record.fingerprint != fingerprint(&input.fingerprint, input.inbox.as_ref())?
        {
            return Err(AtomicError::Invalid);
        }
        id(&request.request_id)?;
        let retry_id = Identity::derive(
            b"lsf-command-retry-v1\0",
            &[&self.record.id.0, request.request_id.as_bytes()],
        );
        let retry_key =
            super::record::row_key(Family::Maintenance, b"command-retry-v1\0", retry_id, None);
        let receipt_bytes = self
            .batch
            .mutations
            .iter()
            .find(|row| row.key == retry_key)
            .and_then(|row| row.value.as_deref())
            .ok_or(AtomicError::Invalid)?;
        let receipt = super::retry_receipt::RetryReceipt::decode(receipt_bytes)?;
        receipt.validate_key(&retry_key)?;
        if receipt.attempt != self.record.attempt
            || receipt.abort_proof != request.expected_abort
            || receipt.fingerprint != self.record.fingerprint
        {
            return Err(AtomicError::Invalid);
        }
        let expected = self.record.encode()?;
        match store.apply_fenced(self.batch, final_accept) {
            Ok(()) => {
                let physical = super::ownership::AttemptState::new(
                    self.record.clone(),
                    expected.clone(),
                    self.scope_guard.clone(),
                );
                Ok(PublishedAdmission::New(AdmittedCommand {
                    record: self.record,
                    expected,
                    physical,
                    #[cfg(target_os = "linux")]
                    payload_session: None,
                }))
            }
            Err(FencedStoreError::Store(latent_state::embedded::StoreError::Conflict)) => {
                let view = store.snapshot()?;
                if let Some(guard) = &self.scope_guard {
                    if view.get(&guard.key)? != guard.value {
                        return Err(AtomicError::Conflict);
                    }
                }
                match Self::retry(&view, input, request, current_time()?, &mut authorize)? {
                    AdmissionDecision::Existing(record)
                        if record.attempt == self.record.attempt =>
                    {
                        // A matching retry receipt cannot outlive the same
                        // source/command view after clock and policy callbacks.
                        let _ = view.is_empty()?;
                        Ok(PublishedAdmission::Existing(record))
                    }
                    _ => Err(AtomicError::Conflict),
                }
            }
            Err(error) => Err(fenced_error(error)),
        }
    }
}
impl AdmittedCommand {
    #[must_use]
    pub fn record(&self) -> &CommandRecord {
        &self.record
    }
}

/// Caller-attributable retry identity and server-issued durable abort fence.
pub struct RetryRequest {
    pub request_id: String,
    pub expected_abort: Identity,
}
impl PreparedAdmission {
    #[allow(
        clippy::too_many_lines,
        reason = "Keep the historical attempt, retry receipt and new reservation CAS together"
    )]
    pub fn retry(
        view: &ReadView,
        input: &AdmissionInput,
        request: &RetryRequest,
        time: CommandTime,
        mut authorize: impl FnMut(CommandAccess, Option<&CommandRecord>) -> Result<(), AtomicError>,
    ) -> Result<AdmissionDecision, AtomicError> {
        authorize(CommandAccess::Admit, None)?;
        let installed_tenant =
            latent_state::tenant::inspect(view, &TenantId(input.key.tenant.clone()))?.is_some();
        time.check(0)?;
        id(&request.request_id)?;
        let identity = command_identity(&input.key)?;
        let fingerprint = fingerprint(&input.fingerprint, input.inbox.as_ref())?;
        let command_key = command_row_key(identity);
        let old_bytes = view
            .get(&command_key)?
            .ok_or(AtomicError::RecoveryRequired)?;
        if super::RetiredCommand::is_present(&old_bytes) {
            let floor = super::RetiredCommand::decode(&old_bytes)?;
            floor.verify_key(&input.key)?;
            time.check(floor.retired_at())?;
            return Err(AtomicError::Expired);
        }
        let old = CommandRecord::decode(&old_bytes)?;
        authorize(CommandAccess::Admit, Some(&old))?;
        if old.key != input.key || old.fingerprint != fingerprint || input.owner_epoch == 0 {
            return Err(AtomicError::Conflict);
        }
        time.check(old.clock_floor)?;
        let retry_id = Identity::derive(
            b"lsf-command-retry-v1\0",
            &[&identity.0, request.request_id.as_bytes()],
        );
        let retry_key =
            super::record::row_key(Family::Maintenance, b"command-retry-v1\0", retry_id, None);
        if let Some(bytes) = view.get(&retry_key)? {
            let receipt = super::retry_receipt::RetryReceipt::decode(&bytes)?;
            receipt.validate_key(&retry_key)?;
            if receipt.abort_proof != request.expected_abort || receipt.fingerprint != fingerprint {
                return Err(AtomicError::Conflict);
            }
            let bytes = view
                .get(&attempt_row_key(identity, receipt.attempt))?
                .ok_or(AtomicError::Corrupt)?;
            let record = CommandRecord::decode(&bytes)?;
            authorize(CommandAccess::Replay, Some(&record))?;
            if record.key != input.key || record.fingerprint != fingerprint {
                return Err(AtomicError::Corrupt);
            }
            if !record.accounted {
                // Supported original LCM3/LCT1 retries have no retention index.
                // They remain readable only in the explicit uninstalled tenant
                // profile; a new configuration cannot reconstruct ownership.
                if installed_tenant || receipt.is_accounted() || record.attempt != receipt.attempt {
                    return Err(AtomicError::UnsupportedFormat);
                }
                let _ = view.is_empty()?;
                return Ok(AdmissionDecision::Existing(record));
            }
            let index_key = super::retention::RetryIndex::row_key(identity, receipt.attempt);
            let index = super::retention::RetryIndex::decode(
                &view.get(&index_key)?.ok_or(AtomicError::Corrupt)?,
            )?;
            if index.key() != index_key || index.retry != retry_id {
                return Err(AtomicError::Corrupt);
            }
            receipt.verify(&record, &index)?;
            return Ok(AdmissionDecision::Existing(record));
        }
        if old.outcome != Outcome::Aborted || old.abort_proof != Some(request.expected_abort) {
            return Err(AtomicError::RecoveryRequired);
        }
        if old.inbox_poison_review().is_some() {
            return Err(AtomicError::Conflict);
        }
        if time.unix_millis >= old.result_expires
            || old.attempt >= old.result_policy.maximum_attempts
        {
            return Err(AtomicError::Expired);
        }
        let (mut namespace, namespace_key, namespace_bytes) =
            namespace(view, &old.key, &old.source.state_schema)?;
        let mut record = old.clone();
        record.attempt = record.attempt.checked_add(1).ok_or(AtomicError::Limit)?;
        record.owner_epoch = input.owner_epoch;
        record.outcome = Outcome::Pending;
        record.completed_at = 0;
        record.committed_version = None;
        record.committed_view_token.clear();
        record.clock_floor = time.unix_millis;
        record.result_digest = Identity([0; 32]);
        record.effects.clear();
        record.abort_proof = None;
        let reserve = record.result_policy.reservation_for(record.accounted)?;
        let (mut usage, usage_key, usage_bytes) = Usage::read(view, &record.key)?;
        if usage.accounted != record.accounted {
            return Err(AtomicError::Corrupt);
        }
        let retained_reservation = view.get(&reservation_key(&identity.0)?)?;
        if retained_reservation.is_some() {
            return Err(AtomicError::Corrupt);
        }
        if old.accounted {
            let retained = super::retention::AUDIT_RESERVED_BYTES;
            usage.result_bytes = usage
                .result_bytes
                .checked_sub(retained)
                .ok_or(AtomicError::Corrupt)?;
            usage.reserved = usage
                .reserved
                .checked_sub(retained)
                .ok_or(AtomicError::Corrupt)?;
            usage.recovery_reserved = usage
                .recovery_reserved
                .checked_sub(retained)
                .ok_or(AtomicError::Corrupt)?;
            usage.result_bytes = usage
                .result_bytes
                .checked_sub(row_charge(&command_key, &old_bytes)?)
                .ok_or(AtomicError::Corrupt)?;
        }
        usage.results = usage.results.checked_add(1).ok_or(AtomicError::Limit)?;
        usage.result_bytes = usage
            .result_bytes
            .checked_add(reserve)
            .ok_or(AtomicError::Limit)?;
        usage.reserved = usage
            .reserved
            .checked_add(reserve)
            .ok_or(AtomicError::Limit)?;
        usage.recovery_reserved = usage
            .recovery_reserved
            .checked_add(METADATA_BYTES as u64)
            .ok_or(AtomicError::Limit)?;
        usage.check(&namespace)?;
        namespace.pins.retained_results = namespace
            .pins
            .retained_results
            .checked_add(1)
            .ok_or(AtomicError::Limit)?;
        namespace.version.generation = namespace
            .version
            .generation
            .checked_add(1)
            .ok_or(AtomicError::Limit)?;
        let encoded = record.encode()?;
        let attempt = attempt_row_key(identity, record.attempt);
        let reservation = reservation_key(&identity.0)?;
        let result_key = result_row_key(identity, record.attempt);
        let retry_bytes = super::retry_receipt::RetryReceipt::create(
            &record,
            retry_id,
            request.expected_abort,
            installed_tenant,
        )?;
        let retry_index = super::retention::RetryIndex::new(identity, record.attempt, retry_id)?;
        let index_bytes = retry_index.encode()?;
        if record.accounted {
            usage.result_bytes = usage
                .result_bytes
                .checked_add(row_charge(&retry_key, &retry_bytes)?)
                .and_then(|bytes| {
                    bytes.checked_add(row_charge(&retry_index.key(), &index_bytes).ok()?)
                })
                .ok_or(AtomicError::Limit)?;
            usage.check(&namespace)?;
        }
        let mut batch = AtomicBatch {
            expectations: vec![
                ExpectedRow {
                    key: command_key.clone(),
                    value: Some(old_bytes),
                },
                ExpectedRow {
                    key: attempt.clone(),
                    value: None,
                },
                ExpectedRow {
                    key: result_key.clone(),
                    value: None,
                },
                ExpectedRow {
                    key: retry_key.clone(),
                    value: None,
                },
                ExpectedRow {
                    key: reservation.clone(),
                    value: retained_reservation,
                },
                ExpectedRow {
                    key: namespace_key.clone(),
                    value: Some(namespace_bytes),
                },
                ExpectedRow {
                    key: usage_key.clone(),
                    value: usage_bytes,
                },
            ],
            mutations: vec![
                RowMutation {
                    key: command_key,
                    value: Some(encoded.clone()),
                },
                RowMutation {
                    key: attempt,
                    value: Some(encoded),
                },
                RowMutation {
                    key: result_key,
                    value: Some(pending_result(&record)),
                },
                RowMutation {
                    key: retry_key,
                    value: Some(retry_bytes),
                },
                RowMutation {
                    key: reservation,
                    value: Some(
                        LogicalReservation {
                            generation: record.attempt,
                            bytes: reserve,
                        }
                        .encode_for(record.accounted)?,
                    ),
                },
                RowMutation {
                    key: namespace_key,
                    value: Some(namespace.encode().map_err(|_| AtomicError::Invalid)?),
                },
                RowMutation {
                    key: usage_key,
                    value: Some(usage.encode()?),
                },
            ],
        };
        if record.accounted {
            batch.expectations.push(ExpectedRow {
                key: retry_index.key(),
                value: None,
            });
            batch.mutations.push(RowMutation {
                key: retry_index.key(),
                value: Some(index_bytes),
            });
        }
        super::accounting::apply(view, &TenantId(record.key.tenant.clone()), &mut batch)?;
        Ok(AdmissionDecision::New(Self {
            record,
            batch,
            scope_guard: None,
        }))
    }
}

/// Guest intent requests contain only approved aliases and owned bounded values.
/// Capturing them cannot publish rows; the final writer repeats current rule checks.
pub struct StagedIntent {
    pub binding: String,
    pub operation: String,
    pub payload: Value,
    pub expires_at_millis: Option<u64>,
}

impl CompleteEnvelope {
    /// The coordinator moves this affine guard into the one accepted native
    /// writer. Decoding metadata cannot construct it or assert retirement.
    pub fn physical_work(&self) -> Result<super::PhysicalAttemptWork, AtomicError> {
        self.claim.physical_work()
    }
    /// State-only/no-intent commands need no effect authority owner. They still
    /// use the same complete atomic namespace/state/result/command envelope.
    pub fn success_without_intents(
        view: &ReadView,
        claim: AdmittedCommand,
        state: Option<StatePlan>,
        value: Value,
        time: CommandTime,
    ) -> Result<Self, AtomicError> {
        let version = next_namespace_version(view, &claim.record)?;
        let token = disposition_view_token(view, &claim.record, state.as_ref(), version)?;
        let result = DurableResult::new(
            &claim.record,
            Outcome::Committed,
            None,
            value,
            version,
            token,
        )?;
        Self::prepare(view, claim, state, result, vec![], vec![], time, None)
    }

    pub fn namespace_expectation(&self) -> Result<EnvelopeNamespaceExpectation, AtomicError> {
        let key = RowKey {
            family: Family::Namespace,
            key: namespace_record_key(
                &TenantId(self.terminal.key.tenant.clone()),
                &StateNamespaceId(self.terminal.key.namespace.clone()),
            )
            .map_err(|_| AtomicError::Invalid)?,
        };
        let mut matching = self.batch.expectations.iter().filter(|row| row.key == key);
        let expected = matching.next().ok_or(AtomicError::Invalid)?.clone();
        if matching.next().is_some() || expected.value.is_none() {
            return Err(AtomicError::Invalid);
        }
        Ok(EnvelopeNamespaceExpectation {
            expected,
            outcome: self.terminal.outcome,
        })
    }

    pub fn success(
        view: &ReadView,
        claim: AdmittedCommand,
        state: Option<StatePlan>,
        intents: Vec<StagedIntent>,
        value: Value,
        effects: &EffectAuthorityOwner,
        time: CommandTime,
    ) -> Result<Self, AtomicError> {
        if intents.len() > 128 {
            return Err(AtomicError::Limit);
        }
        let minimum_bytes = intents
            .iter()
            .try_fold(value.bytes.len(), |bytes, intent| {
                intent.payload.validate().map_err(|_| AtomicError::Limit)?;
                bytes
                    .checked_add(
                        intent.payload.bytes.len()
                            + intent.payload.media_type.len()
                            + intent
                                .payload
                                .metadata
                                .iter()
                                .map(|(a, b)| a.len() + b.len() + 4)
                                .sum::<usize>(),
                    )
                    .ok_or(AtomicError::Limit)
            })?;
        if minimum_bytes > latent_core::transaction_contract::STAGED_BYTES {
            return Err(AtomicError::Limit);
        }
        let version = next_namespace_version(view, &claim.record)?;
        let token = disposition_view_token(view, &claim.record, state.as_ref(), version)?;
        let result = DurableResult::new(
            &claim.record,
            Outcome::Committed,
            None,
            value,
            version,
            token,
        )?;
        let mut authorities = Vec::with_capacity(intents.len());
        let mut effect_rows = Vec::with_capacity(intents.len() * 3);
        for (sequence, intent) in intents.into_iter().enumerate() {
            id(&intent.binding)?;
            id(&intent.operation)?;
            intent.payload.validate().map_err(|_| AtomicError::Limit)?;
            let sequence = u32::try_from(sequence).map_err(|_| AtomicError::Limit)?;
            let effect_id = claim.record.effect_id(sequence);
            let scope = EffectScope {
                tenant: claim.record.key.tenant.clone(),
                namespace: claim.record.key.namespace.clone(),
                incarnation: incarnation(&claim.record.key)?,
                publication: claim.record.source.publication.clone(),
                binding: intent.binding,
                operation: intent.operation,
            };
            let link = CommitLink {
                command: claim.record.id.hex(),
                caller_scope: claim.record.key.recovery_scope.clone(),
                attempt: claim.record.attempt,
                commit: claim.record.disposition_id().hex(),
                effect: effect_id.hex(),
                sequence,
            };
            let authority = effects.capture_until(
                &scope,
                link,
                intent.payload.bytes.len() as u64,
                latent_effects::payload::payload_digest(&intent.payload)?,
                EffectTime {
                    unix_millis: time.unix_millis,
                    continuity_proven: time.continuity_proven,
                },
                intent.expires_at_millis,
            )?;
            let record = latent_effects::dispatch::EffectRecord::committed(&authority)?.encode()?;
            let payload = latent_effects::payload::PayloadRecord::new(&authority, intent.payload)?
                .encode()?;
            effect_rows.push(RowMutation {
                key: latent_effects::dispatch_store::effect_row_key(&effect_id.hex())?,
                value: Some(record),
            });
            effect_rows.push(RowMutation {
                key: latent_effects::dispatch_store::effect_payload_key(&effect_id.hex())?,
                value: Some(payload),
            });
            effect_rows.push(latent_effects::dispatch_store::initial_due_mutation(
                &authority,
            )?);
            authorities.push(authority);
        }
        Self::prepare(
            view,
            claim,
            state,
            result,
            authorities,
            effect_rows,
            time,
            None,
        )
    }
    /// The caller has already discarded every staged application mutation and
    /// intent. Only result/command/accounting and approved terminal inbox rows persist.
    pub fn rejection(
        view: &ReadView,
        claim: AdmittedCommand,
        code: String,
        value: Value,
        time: CommandTime,
    ) -> Result<Self, AtomicError> {
        let version = next_namespace_version(view, &claim.record)?;
        let token = disposition_view_token(view, &claim.record, None, version)?;
        let result = DurableResult::new(
            &claim.record,
            Outcome::Rejected,
            Some(code),
            value,
            version,
            token,
        )?;
        Self::prepare(view, claim, None, result, vec![], vec![], time, None)
    }
    /// Private physical retirement evidence permits terminal technical metadata,
    /// with no application writes, intents or processed-input acknowledgement.
    pub fn technical_abort(
        view: &ReadView,
        retired: super::RetiredAttempt,
        code: String,
        time: CommandTime,
    ) -> Result<Self, AtomicError> {
        let physical = super::ownership::AttemptState::new(
            retired.record.clone(),
            retired.expected.clone(),
            retired.scope_guard.clone(),
        );
        let claim = AdmittedCommand {
            record: retired.record,
            expected: retired.expected,
            physical,
            #[cfg(target_os = "linux")]
            payload_session: None,
        };
        let proof = Identity::derive(
            b"lsf-proven-abort-v1\0",
            &[&claim.expected, &claim.record.transaction_id().0],
        );
        let value = Value {
            bytes: vec![],
            media_type: String::from("application/vnd.lsf.technical-abort-v1"),
            metadata: vec![],
        };
        let version = next_namespace_version(view, &claim.record)?;
        let token = disposition_view_token(view, &claim.record, None, version)?;
        let result = DurableResult::new(
            &claim.record,
            Outcome::Aborted,
            Some(code),
            value,
            version,
            token,
        )?;
        Self::prepare(view, claim, None, result, vec![], vec![], time, Some(proof))
    }
    #[must_use]
    pub fn authorities(&self) -> &[DurableEffectAuthority] {
        &self.authorities
    }
    #[must_use]
    pub fn batch(&self) -> &AtomicBatch {
        &self.batch
    }
    #[must_use]
    pub fn command(&self) -> &CommandRecord {
        &self.terminal
    }
    pub fn publish(
        self,
        store: &EmbeddedStore,
        final_accept: impl FnOnce(&[DurableEffectAuthority]) -> Result<(), AtomicError>,
    ) -> PreparedDisposition {
        if !self.old_state_payloads.is_empty()
            || (self.state_binding.is_some() && !self.state_detach_only)
        {
            return PreparedDisposition::KnownNotCommitted {
                command: Box::new(self.claim),
                reason: AtomicError::UnsupportedFormat,
            };
        }
        if self.state_detach_only
            && !self
                .state_binding
                .as_ref()
                .is_some_and(|binding| store.is_bound_to(binding))
        {
            return PreparedDisposition::KnownNotCommitted {
                command: Box::new(self.claim),
                reason: AtomicError::PermissionDenied,
            };
        }
        #[cfg(target_os = "linux")]
        if !self.payloads.is_empty() {
            return PreparedDisposition::KnownNotCommitted {
                command: Box::new(self.claim),
                reason: AtomicError::Invalid,
            };
        }
        self.publish_inner(store, |envelope| final_accept(&envelope.authorities), || {})
    }
    fn publish_inner(
        mut self,
        store: &EmbeddedStore,
        final_accept: impl FnOnce(&Self) -> Result<(), AtomicError>,
        after_commit: impl FnOnce(),
    ) -> PreparedDisposition {
        use super::ownership::{ACCEPTED, TERMINAL, UNKNOWN};
        use std::sync::atomic::Ordering;
        let batch = std::mem::take(&mut self.batch);
        match store.apply_fenced(batch, || {
            final_accept(&self)?;
            self.claim.physical.phase.store(ACCEPTED, Ordering::Release);
            Ok(())
        }) {
            Ok(()) => {
                after_commit();
                self.claim.physical.phase.store(TERMINAL, Ordering::Release);
                PreparedDisposition::Confirmed {
                    command: Box::new(self.terminal),
                    result: Box::new(self.result),
                }
            }
            Err(FencedStoreError::Store(
                latent_state::embedded::StoreError::CommitUncertain
                | latent_state::embedded::StoreError::Unavailable,
            )) => {
                self.claim.physical.phase.store(UNKNOWN, Ordering::Release);
                PreparedDisposition::RecoveryRequired {
                    identity: Box::new(self.claim.record.clone()),
                }
            }
            Err(error) => PreparedDisposition::KnownNotCommitted {
                command: Box::new(self.claim),
                reason: fenced_error(error),
            },
        }
    }
    #[allow(
        clippy::too_many_arguments,
        clippy::too_many_lines,
        reason = "The complete owned envelope is validated as one physical transaction, never piecemeal"
    )]
    pub(super) fn prepare(
        view: &ReadView,
        claim: AdmittedCommand,
        state: Option<StatePlan>,
        result: DurableResult,
        authorities: Vec<DurableEffectAuthority>,
        effect_rows: Vec<RowMutation>,
        time: CommandTime,
        abort_proof: Option<Identity>,
    ) -> Result<Self, AtomicError> {
        time.check(claim.record.clock_floor)?;
        let (mut namespace, namespace_key, namespace_bytes) =
            namespace(view, &claim.record.key, &claim.record.source.state_schema)?;
        if view.get(&command_row_key(claim.record.id))? != Some(claim.expected.clone()) {
            return Err(AtomicError::Conflict);
        }
        let mut terminal = claim.record.clone();
        let version = latent_state::namespace::NamespaceVersion {
            incarnation: namespace.version.incarnation,
            generation: namespace
                .version
                .generation
                .checked_add(1)
                .ok_or(AtomicError::Limit)?,
        };
        if result.committed_version != version
            || result.committed_view_token
                != disposition_view_token(view, &claim.record, state.as_ref(), version)?
        {
            return Err(AtomicError::Invalid);
        }
        terminal.outcome = result.outcome;
        terminal.committed_version = Some(version);
        terminal
            .committed_view_token
            .clone_from(&result.committed_view_token);
        terminal.completed_at = time.unix_millis;
        terminal.clock_floor = time.unix_millis;
        terminal.result_digest = result.digest;
        terminal.abort_proof = abort_proof;
        terminal.effects = (0..authorities.len())
            .map(|sequence| {
                u32::try_from(sequence)
                    .map(|sequence| terminal.effect_id(sequence))
                    .map_err(|_| AtomicError::Limit)
            })
            .collect::<Result<_, _>>()?;
        let terminal_bytes = terminal.encode()?;
        let result_bytes = result.encode()?;
        let (mut usage, usage_key, usage_bytes) = Usage::read(view, &terminal.key)?;
        let reserve = terminal.result_policy.reservation_for(terminal.accounted)?;
        if usage.accounted != terminal.accounted {
            return Err(AtomicError::Corrupt);
        }
        let audit_reserve = if terminal.accounted {
            super::retention::AUDIT_RESERVED_BYTES
        } else {
            0
        };
        usage.reserved = usage
            .reserved
            .checked_sub(reserve)
            .and_then(|bytes| bytes.checked_add(audit_reserve))
            .ok_or(AtomicError::Corrupt)?;
        usage.recovery_reserved = usage
            .recovery_reserved
            .checked_sub(METADATA_BYTES as u64)
            .and_then(|bytes| bytes.checked_add(audit_reserve))
            .ok_or(AtomicError::Corrupt)?;
        usage.result_bytes = usage
            .result_bytes
            .checked_sub(reserve)
            .and_then(|bytes| {
                bytes.checked_add(terminal_charge(&terminal, &terminal_bytes, &result_bytes).ok()?)
            })
            .and_then(|bytes| bytes.checked_add(audit_reserve))
            .ok_or(AtomicError::Corrupt)?;
        for row in &effect_rows {
            let bytes = row.key.key.len() as u64 + row.value.as_ref().map_or(0, |v| v.len() as u64);
            match row.key.family {
                Family::Outbox => {
                    usage.effects = usage.effects.checked_add(1).ok_or(AtomicError::Limit)?;
                    let authority = authorities
                        .iter()
                        .find(|authority| {
                            latent_effects::dispatch_store::effect_row_key(&authority.link().effect)
                                .ok()
                                .as_ref()
                                == Some(&row.key)
                        })
                        .ok_or(AtomicError::Corrupt)?;
                    let charged = if terminal.accounted {
                        latent_effects::dispatch_store::DispatchCatalog::retention_charge(
                            authority,
                        )?
                    } else {
                        bytes
                    };
                    usage.effect_bytes = usage
                        .effect_bytes
                        .checked_add(charged)
                        .ok_or(AtomicError::Limit)?;
                }
                Family::PayloadReference => {
                    usage.payload_bytes = usage
                        .payload_bytes
                        .checked_add(if terminal.accounted {
                            row_charge(&row.key, row.value.as_deref().ok_or(AtomicError::Corrupt)?)?
                        } else {
                            bytes
                        })
                        .ok_or(AtomicError::Limit)?;
                }
                Family::Maintenance => {}
                _ => return Err(AtomicError::Invalid),
            }
        }
        usage.check(&namespace)?;
        let mut pins: NamespacePins = namespace.pins;
        pins.unresolved_effects = pins
            .unresolved_effects
            .checked_add(authorities.len() as u64)
            .ok_or(AtomicError::Limit)?;
        pins.payload_references = pins
            .payload_references
            .checked_add(authorities.len() as u64)
            .ok_or(AtomicError::Limit)?;
        let command_key = command_row_key(terminal.id);
        let attempt_key = attempt_row_key(terminal.id, terminal.attempt);
        let result_key = result_row_key(terminal.id, terminal.attempt);
        let reservation = reservation_key(&terminal.id.0)?;
        let mut batch = AtomicBatch {
            expectations: vec![
                ExpectedRow {
                    key: command_key.clone(),
                    value: Some(claim.expected.clone()),
                },
                ExpectedRow {
                    key: attempt_key.clone(),
                    value: Some(claim.expected.clone()),
                },
                ExpectedRow {
                    key: result_key.clone(),
                    value: Some(pending_result(&terminal)),
                },
                ExpectedRow {
                    key: usage_key.clone(),
                    value: usage_bytes,
                },
                ExpectedRow {
                    key: reservation.clone(),
                    value: Some(
                        LogicalReservation {
                            generation: terminal.attempt,
                            bytes: reserve,
                        }
                        .encode_for(terminal.accounted)?,
                    ),
                },
            ],
            mutations: vec![
                RowMutation {
                    key: command_key,
                    value: Some(terminal_bytes.clone()),
                },
                RowMutation {
                    key: attempt_key,
                    value: Some(terminal_bytes),
                },
                RowMutation {
                    key: result_key,
                    value: Some(result_bytes),
                },
                RowMutation {
                    key: usage_key,
                    value: Some(usage.encode()?),
                },
                RowMutation {
                    key: reservation,
                    value: None,
                },
            ],
        };
        if let Some(guard) = &claim.physical.scope_guard {
            if view.get(&guard.key)? != guard.value {
                return Err(AtomicError::Conflict);
            }
            batch.expectations.push(guard.clone());
        }
        if result.outcome != Outcome::Aborted {
            if let Some(inbox) = &terminal.inbox {
                let key = inbox.row_key(&terminal.key)?;
                batch.expectations.push(ExpectedRow {
                    key: key.clone(),
                    value: None,
                });
                let mut value = Encoder::new(b"LIC\0\x01");
                value.identity(terminal.id);
                value.number(terminal.attempt);
                value.0.push(outcome_tag(terminal.outcome));
                value.identity(inbox.payload_digest);
                value.number(time.unix_millis);
                batch.mutations.push(RowMutation {
                    key,
                    value: Some(value.finish(METADATA_BYTES)?),
                });
                pins.inbox_protection = pins
                    .inbox_protection
                    .checked_add(1)
                    .ok_or(AtomicError::Limit)?;
            }
        }
        for row in &effect_rows {
            batch.expectations.push(ExpectedRow {
                key: row.key.clone(),
                value: None,
            });
        }
        batch.mutations.extend(effect_rows);
        if let Some(state) = state {
            let scope = state.scope();
            if terminal.outcome != Outcome::Committed
                || scope.tenant.0 != terminal.key.tenant
                || scope.namespace.0 != terminal.key.namespace
                || scope.incarnation != incarnation(&terminal.key)?
                || scope.entity != terminal.key.entity
                || scope.state_schema != terminal.source.state_schema
                || state.version().generation
                    != namespace
                        .version
                        .generation
                        .checked_add(1)
                        .ok_or(AtomicError::Limit)?
            {
                return Err(AtomicError::Invalid);
            }
            state.append_to(&mut batch, pins)?;
        } else {
            let scope = super::record::record_scope(&terminal)?;
            let captured = latent_state::session::version::capture_view(view, &scope)?;
            batch.expectations.push(captured.history_expectation());
            batch.expectations.push(captured.recovery_expectation());
            namespace.pins = pins;
            namespace.version.generation = namespace
                .version
                .generation
                .checked_add(1)
                .ok_or(AtomicError::Limit)?;
            batch.expectations.push(ExpectedRow {
                key: namespace_key.clone(),
                value: Some(namespace_bytes),
            });
            batch.mutations.push(RowMutation {
                key: namespace_key,
                value: Some(namespace.encode().map_err(|_| AtomicError::Invalid)?),
            });
        }
        let mut old_state_payloads = Vec::new();
        let mut state_link_bytes = 0usize;
        for row in batch
            .mutations
            .iter()
            .filter(|row| row.key.family == Family::State)
        {
            if let Some(link) =
                latent_state::session::retained_state_payload_reference(view, &row.key)?
            {
                state_link_bytes = state_link_bytes
                    .checked_add(link.encode()?.len())
                    .ok_or(AtomicError::Limit)?;
                if old_state_payloads.len()
                    >= latent_state::payload_references::MAX_REFERENCE_UPDATES
                    || state_link_bytes > latent_core::transaction_contract::STAGED_BYTES
                {
                    return Err(AtomicError::Limit);
                }
                old_state_payloads.push(link);
            }
        }
        super::accounting::apply(view, &TenantId(terminal.key.tenant.clone()), &mut batch)?;
        let staged = batch.mutations.iter().try_fold(0usize, |bytes, row| {
            bytes
                .checked_add(row.key.key.len() + row.value.as_ref().map_or(0, Vec::len))
                .ok_or(AtomicError::Limit)
        })?;
        if staged > latent_core::transaction_contract::STAGED_BYTES
            || batch.expectations.len() > 1024
            || batch.mutations.len() > 1024
        {
            return Err(AtomicError::Limit);
        }
        let state_binding = (!old_state_payloads.is_empty()).then(|| view.binding());
        Ok(Self {
            claim,
            terminal,
            result,
            batch,
            authorities,
            old_state_payloads,
            state_binding,
            state_detach_only: false,
            #[cfg(target_os = "linux")]
            payloads: Vec::new(),
            #[cfg(target_os = "linux")]
            retired_payload_session: None,
        })
    }
}

fn pending_result(record: &CommandRecord) -> Vec<u8> {
    let mut out = Encoder::new(b"LCP\0\x01");
    out.identity(record.id);
    out.number(record.attempt);
    out.0.push(match record.result_policy.replay {
        super::ReplayPolicy::Full => 1,
        super::ReplayPolicy::ReceiptOnly => 2,
    });
    out.0
}

pub fn inspect(
    view: &ReadView,
    key: &latent_core::transaction_contract::CommandKey,
    time: CommandTime,
    mut authorize: impl FnMut(CommandAccess, Option<&CommandRecord>) -> Result<(), AtomicError>,
) -> Result<(CommandRecord, Option<DurableResult>), AtomicError> {
    authorize(CommandAccess::Replay, None)?;
    latent_state::tenant::inspect(view, &TenantId(key.tenant.clone()))?;
    let record = view
        .decode_row(&command_row_key(command_identity(key)?), |bytes| {
            if super::RetiredCommand::is_present(bytes) {
                let floor = super::RetiredCommand::decode(bytes)?;
                floor.verify_key(key)?;
                time.check(floor.retired_at())?;
                return Err(AtomicError::Expired);
            }
            CommandRecord::decode(bytes)
        })?
        .ok_or(AtomicError::NotFound)??;
    authorize(CommandAccess::Replay, Some(&record))?;
    if record.key != *key {
        return Err(AtomicError::Corrupt);
    }
    time.check(record.clock_floor)?;
    if record.outcome == Outcome::Pending || time.unix_millis >= record.result_expires {
        return Ok((record, None));
    }
    let result = view
        .decode_row(
            &result_row_key(record.id, record.attempt),
            DurableResult::decode,
        )?
        .ok_or(AtomicError::Corrupt)??;
    result.verify(&record)?;
    Ok((record, Some(result)))
}
#[allow(
    clippy::needless_pass_by_value,
    reason = "Result::map_err transfers the closed engine/fence error into the host error"
)]
pub(super) fn fenced_error(error: FencedStoreError<AtomicError>) -> AtomicError {
    match error {
        FencedStoreError::Store(error) => error.into(),
        FencedStoreError::Fence(error) => error,
    }
}
pub(super) fn next_namespace_version(
    view: &ReadView,
    record: &CommandRecord,
) -> Result<latent_state::namespace::NamespaceVersion, AtomicError> {
    let (namespace, _, _) = namespace(view, &record.key, &record.source.state_schema)?;
    Ok(latent_state::namespace::NamespaceVersion {
        incarnation: namespace.version.incarnation,
        generation: namespace
            .version
            .generation
            .checked_add(1)
            .ok_or(AtomicError::Limit)?,
    })
}

pub(super) fn disposition_view_token(
    view: &ReadView,
    record: &CommandRecord,
    state: Option<&StatePlan>,
    version: latent_state::namespace::NamespaceVersion,
) -> Result<Vec<u8>, AtomicError> {
    let scope = super::record::record_scope(record)?;
    let mut actual = latent_state::session::version::capture_view(view, &scope)?.identity();
    actual.namespace = version;
    if let Some(state) = state {
        if state.view_identity() != actual || state.scope() != &scope {
            return Err(AtomicError::Invalid);
        }
        Ok(state.view_token()?)
    } else {
        Ok(actual.token(&scope)?)
    }
}

fn namespace(
    view: &ReadView,
    key: &latent_core::transaction_contract::CommandKey,
    schema: &str,
) -> Result<(NamespaceRecord, RowKey, Vec<u8>), AtomicError> {
    let row = RowKey {
        family: Family::Namespace,
        key: namespace_record_key(
            &TenantId(key.tenant.clone()),
            &StateNamespaceId(key.namespace.clone()),
        )
        .map_err(|_| AtomicError::Invalid)?,
    };
    let bytes = view.get(&row)?.ok_or(AtomicError::NotFound)?;
    let record = NamespaceRecord::decode(&bytes).map_err(|_| AtomicError::Corrupt)?;
    if record.status != NamespaceStatus::Active
        || record.version.incarnation != incarnation(key)?
        || record.state_schema != schema
    {
        return Err(AtomicError::Conflict);
    }
    Ok((record, row, bytes))
}
pub(super) struct Usage {
    pub(super) accounted: bool,
    pub(super) review_clock: Option<super::MaintenanceProgress>,
    pub(super) results: u64,
    pub(super) result_bytes: u64,
    pub(super) effects: u64,
    pub(super) effect_bytes: u64,
    pub(super) payload_bytes: u64,
    pub(super) reserved: u64,
    pub(super) recovery_reserved: u64,
}
impl Default for Usage {
    fn default() -> Self {
        Self {
            accounted: true,
            review_clock: None,
            results: 0,
            result_bytes: 0,
            effects: 0,
            effect_bytes: 0,
            payload_bytes: 0,
            reserved: 0,
            recovery_reserved: 0,
        }
    }
}
impl Usage {
    pub(super) fn read(
        view: &ReadView,
        key: &latent_core::transaction_contract::CommandKey,
    ) -> Result<(Self, RowKey, Option<Vec<u8>>), AtomicError> {
        let row = usage_row_key(&key.tenant, &key.namespace, incarnation(key)?)?;
        Self::read_row(view, row)
    }
    pub(super) fn read_row(
        view: &ReadView,
        row: RowKey,
    ) -> Result<(Self, RowKey, Option<Vec<u8>>), AtomicError> {
        // A legacy store may have a value limit smaller than the fixed modern
        // quota row. In that case the engine limit itself bounds the copy.
        let bytes = match view.get_bounded(&row, latent_state::reservation::QUOTA_BYTES) {
            Err(latent_state::embedded::StoreError::Invalid) => view.get(&row)?,
            result => result?,
        };
        let usage = if let Some(bytes) = &bytes {
            Self::decode(bytes)?
        } else {
            Self::default()
        };
        Ok((usage, row, bytes))
    }
    pub(super) fn decode(bytes: &[u8]) -> Result<Self, AtomicError> {
        latent_state::reservation::NamespaceLedger::decode(bytes)?;
        let accounted = bytes.starts_with(latent_state::reservation::QUOTA_MAGIC);
        let bound = if accounted {
            latent_state::reservation::QUOTA_BYTES
        } else {
            61
        };
        if bytes.len() != bound {
            return Err(AtomicError::Corrupt);
        }
        let mut input = Decoder::new(
            bytes,
            if accounted {
                latent_state::reservation::QUOTA_MAGIC
            } else {
                b"LCU\0\x01"
            },
            bound,
        )?;
        let mut usage = Self {
            accounted,
            review_clock: None,
            results: input.number()?,
            result_bytes: input.number()?,
            effects: input.number()?,
            effect_bytes: input.number()?,
            payload_bytes: input.number()?,
            reserved: input.number()?,
            recovery_reserved: input.number()?,
        };
        if accounted {
            let length = usize::from(u16::from_le_bytes(
                input
                    .take(2)?
                    .try_into()
                    .map_err(|_| AtomicError::Corrupt)?,
            ));
            if length > 146 {
                return Err(AtomicError::Corrupt);
            }
            if length != 0 {
                let clock = super::MaintenanceProgress::decode(input.take(length)?)?;
                if clock.cursor.is_some() {
                    return Err(AtomicError::Corrupt);
                }
                usage.review_clock = Some(clock);
            }
            if input
                .take(bound - 63 - length)?
                .iter()
                .any(|byte| *byte != 0)
            {
                return Err(AtomicError::Corrupt);
            }
        }
        input.finish()?;
        if usage.results > 1_000_000
            || usage.effects > 1_000_000
            || [
                usage.result_bytes,
                usage.effect_bytes,
                usage.payload_bytes,
                usage.reserved,
                usage.recovery_reserved,
            ]
            .iter()
            .any(|bytes| *bytes > 1024 * 1024 * 1024)
            || usage.reserved > usage.result_bytes
            || usage.recovery_reserved > usage.reserved
        {
            return Err(AtomicError::Corrupt);
        }
        Ok(usage)
    }
    pub(super) fn encode(&self) -> Result<Vec<u8>, AtomicError> {
        let mut out = Encoder::new(if self.accounted {
            latent_state::reservation::QUOTA_MAGIC
        } else {
            b"LCU\0\x01"
        });
        for number in [
            self.results,
            self.result_bytes,
            self.effects,
            self.effect_bytes,
            self.payload_bytes,
            self.reserved,
            self.recovery_reserved,
        ] {
            out.number(number);
        }
        if self.accounted {
            let clock = self
                .review_clock
                .as_ref()
                .map(super::MaintenanceProgress::encode)
                .transpose()?
                .unwrap_or_default();
            if clock.len() > 146
                || self
                    .review_clock
                    .as_ref()
                    .is_some_and(|clock| clock.cursor.is_some())
            {
                return Err(AtomicError::Invalid);
            }
            out.0.extend_from_slice(
                &u16::try_from(clock.len())
                    .map_err(|_| AtomicError::Limit)?
                    .to_le_bytes(),
            );
            out.0.extend_from_slice(&clock);
            out.0.resize(latent_state::reservation::QUOTA_BYTES, 0);
        } else if self.review_clock.is_some() {
            return Err(AtomicError::UnsupportedFormat);
        }
        latent_state::reservation::NamespaceLedger::decode(&out.0)?;
        Ok(out.0)
    }
    pub(super) fn check(&self, namespace: &NamespaceRecord) -> Result<(), AtomicError> {
        let quota = namespace.quota;
        if self.results > quota.result_rows
            || self.result_bytes > quota.result_bytes
            || self.effects > quota.effect_rows
            || self.effect_bytes > quota.effect_bytes
            || self.payload_bytes > quota.payload_bytes
            || self.recovery_reserved > quota.recovery_bytes
        {
            return Err(AtomicError::Limit);
        }
        Ok(())
    }
}

pub(super) fn usage_row_key(
    tenant: &str,
    namespace: &str,
    incarnation: u64,
) -> Result<RowKey, AtomicError> {
    Ok(latent_state::reservation::namespace_ledger_key(
        &TenantId(tenant.into()),
        &StateNamespaceId(namespace.into()),
        incarnation,
    )?)
}

/// Closed per-row accounting: encoded family/key/value plus the declared
/// conservative index/table allowance. The engine also fences actual disk size.
pub(super) fn row_charge(key: &RowKey, value: &[u8]) -> Result<u64, AtomicError> {
    u64::try_from(key.key.len())
        .ok()
        .and_then(|bytes| bytes.checked_add(value.len() as u64))
        .and_then(|bytes| bytes.checked_add(65))
        .ok_or(AtomicError::Limit)
}

fn terminal_charge(
    record: &CommandRecord,
    command: &[u8],
    result: &[u8],
) -> Result<u64, AtomicError> {
    if !record.accounted {
        return Ok(result.len() as u64);
    }
    let mut bytes = row_charge(&command_row_key(record.id), command)?
        .checked_add(row_charge(
            &attempt_row_key(record.id, record.attempt),
            command,
        )?)
        .and_then(|bytes| {
            bytes.checked_add(row_charge(&result_row_key(record.id, record.attempt), result).ok()?)
        })
        .ok_or(AtomicError::Limit)?;
    if record.outcome != Outcome::Aborted {
        if let Some(inbox) = &record.inbox {
            bytes = bytes
                .checked_add(row_charge(&inbox.row_key(&record.key)?, &[0; 86])?)
                .ok_or(AtomicError::Limit)?;
        }
    }
    Ok(bytes)
}
