//! Closed startup validation over a single worker-owned view. Page and point
//! reads stay bounded; no collection of the complete store or native owner escapes.

use super::{
    codec::{Decoder, METADATA_BYTES},
    record::{attempt_row_key, command_row_key, inbox_command_key, inbox_row_key, result_row_key},
    retention::{ExpiredResult, MaintenanceProgress, PROGRESS_KEY},
    AtomicError, CommandRecord, DurableResult, Identity, Outcome, ReplayPolicy,
};
use latent_core::transaction_contract::CommandKey;
use latent_state::{
    embedded::{Family, ReadView, RowKey, StoreError},
    inbox_scope::{require_existing, InboxScope},
    reservation::{reservation_key, LogicalReservation, KEY_PREFIX},
};

const COMMAND: &[u8] = b"command-v1\0";
const ATTEMPT: &[u8] = b"command-attempt-v1\0";
const RESULT: &[u8] = b"command-result-v1\0";
const INBOX: &[u8] = b"inbox-v1\0";
const USAGE: &[u8] = b"command-usage-v1\0";
const RETRY: &[u8] = b"command-retry-v1\0";

/// Validate only this owner's declared families and prefixes. Unknown formats
/// fail closed and must be routed to their installed codec owner explicitly.
pub fn validate_row(key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
    validate_local(key, bytes).map_err(storage_error)
}

/// Codec-owned metadata from a completely validated local durable row. Formats
/// evolve independently; this projection neither reads linked business data
/// nor grants result access, maintenance, recovery or fresh execution.
pub fn durable_row_format(key: &RowKey, bytes: &[u8]) -> Result<(&'static str, u32), AtomicError> {
    validate_local(key, bytes)?;
    match key.family {
        Family::Command if super::RetiredCommand::is_present(bytes) => {
            Ok(("latent.command-retired.v1", 1))
        }
        Family::Command | Family::Attempt => Ok(CommandRecord::decode(bytes)?.durable_format()),
        Family::Result if bytes.starts_with(b"LCP\0") => Ok(("latent.result-pending.v1", 1)),
        Family::Result if bytes.starts_with(b"LCE\0") => Ok(("latent.result-expired.v1", 1)),
        Family::Result => Ok(DurableResult::decode(bytes)?.durable_format()),
        Family::Inbox => Ok(("latent.inbox.v1", 1)),
        Family::Maintenance if key.key.starts_with(USAGE) => {
            Ok(latent_state::reservation::NamespaceLedger::decode(bytes)?.durable_format())
        }
        _ => Err(AtomicError::UnsupportedFormat),
    }
}

fn validate_local(key: &RowKey, bytes: &[u8]) -> Result<(), AtomicError> {
    match key.family {
        Family::Command if key.key.starts_with(COMMAND) => {
            if super::RetiredCommand::is_present(bytes) {
                let floor = super::RetiredCommand::decode(bytes)?;
                return if *key == command_row_key(floor.id()) {
                    Ok(())
                } else {
                    Err(AtomicError::Corrupt)
                };
            }
            let record = CommandRecord::decode(bytes)?;
            if *key != command_row_key(record.id) {
                return Err(AtomicError::Corrupt);
            }
        }
        Family::Attempt if key.key.starts_with(ATTEMPT) => {
            let record = CommandRecord::decode(bytes)?;
            if *key != attempt_row_key(record.id, record.attempt) {
                return Err(AtomicError::Corrupt);
            }
        }
        Family::Result if key.key.starts_with(RESULT) => {
            let (command, attempt) = identity_attempt(key, RESULT)?;
            if bytes.starts_with(b"LCP\0") {
                let (id, generation, _) = pending(bytes)?;
                if command != id || attempt != generation {
                    return Err(AtomicError::Corrupt);
                }
            } else if bytes.starts_with(b"LCE\0") {
                let result = ExpiredResult::decode(bytes)?;
                if command != result.command || attempt != result.attempt {
                    return Err(AtomicError::Corrupt);
                }
            } else {
                let result = DurableResult::decode(bytes)?;
                if command != result.command || attempt != result.attempt {
                    return Err(AtomicError::Corrupt);
                }
            }
        }
        Family::Inbox if key.key.starts_with(INBOX) => {
            identity(key, INBOX)?;
            inbox(bytes)?;
        }
        Family::Maintenance if key.key == PROGRESS_KEY => {
            MaintenanceProgress::decode(bytes)?;
        }
        Family::Maintenance if key.key.starts_with(USAGE) => {
            namespace_usage_key(&key.key[USAGE.len()..])?;
            super::writer::Usage::decode(bytes)?;
        }
        Family::Maintenance if key.key.starts_with(RETRY) => {
            super::retry_receipt::RetryReceipt::decode(bytes)?.validate_key(key)?;
        }
        Family::Maintenance if key.key.starts_with(super::retention::RETRY_INDEX_PREFIX) => {
            let index = super::retention::RetryIndex::decode(bytes)?;
            if *key != index.key() {
                return Err(AtomicError::Corrupt);
            }
        }
        Family::Maintenance
            if key.key.starts_with(KEY_PREFIX) && key.key.len() == KEY_PREFIX.len() + 32 =>
        {
            let reservation = LogicalReservation::decode(bytes)?;
            if reservation.generation > 16 || reservation.bytes > 2 * 1024 * 1024 {
                return Err(AtomicError::Corrupt);
            }
        }
        _ => return Err(AtomicError::UnsupportedFormat),
    }
    Ok(())
}

/// Check command/attempt/result/inbox/reservation linkage from this same view.
/// This does not infer a recovery grant or prior physical retirement from bytes.
pub fn validate_linked_row(view: &ReadView, key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
    validate_linked(view, key, bytes).map_err(storage_error)
}

fn validate_linked(view: &ReadView, key: &RowKey, bytes: &[u8]) -> Result<(), AtomicError> {
    validate_local(key, bytes)?;
    match key.family {
        Family::Command => {
            validate_command(view, bytes)?;
        }
        Family::Attempt => {
            let attempt = CommandRecord::decode(bytes)?;
            let current_bytes = required(view, &command_row_key(attempt.id))?;
            let current = CommandRecord::decode(&current_bytes)?;
            if current.attempt < attempt.attempt
                || !same_original(&attempt, &current)
                || (current.attempt == attempt.attempt && current != attempt)
                || (current.attempt > attempt.attempt && attempt.outcome != Outcome::Aborted)
            {
                return Err(AtomicError::Corrupt);
            }
            if current.attempt > attempt.attempt {
                // A historical abort may coexist with a newer Pending owner.
                // Verify that owner's actual linked rows before accepting its
                // command-wide reservation on behalf of the older attempt.
                validate_command(view, &current_bytes)?;
            }
            validate_disposition(view, &attempt, &current)?;
        }
        Family::Result => {
            let (id, generation) = identity_attempt(key, RESULT)?;
            let record = CommandRecord::decode(&required(view, &attempt_row_key(id, generation))?)?;
            verify_result(bytes, &record)?;
        }
        Family::Inbox => {
            linked_inbox_attempt(view, key, bytes)?;
        }
        Family::Maintenance if key.key.starts_with(KEY_PREFIX) => {
            let id = identity(key, KEY_PREFIX)?;
            let record = CommandRecord::decode(&required(view, &command_row_key(id))?)?;
            let reservation = LogicalReservation::decode(bytes)?;
            if record.outcome != Outcome::Pending {
                return Err(AtomicError::Corrupt);
            }
            let reserved = record.result_policy.reservation_for(record.accounted)?;
            if bytes != reservation.encode_for(record.accounted)?
                || record.attempt != reservation.generation
                || reservation.bytes != reserved
            {
                return Err(AtomicError::Corrupt);
            }
        }
        Family::Maintenance if key.key.starts_with(super::retention::RETRY_INDEX_PREFIX) => {
            let index = super::retention::RetryIndex::decode(bytes)?;
            let record = CommandRecord::decode(&required(
                view,
                &attempt_row_key(index.command, index.attempt),
            )?)?;
            if !record.accounted || record.attempt != index.attempt {
                return Err(AtomicError::Corrupt);
            }
            let receipt = required(view, &index.retry_key())?;
            let receipt = super::retry_receipt::RetryReceipt::decode(&receipt)?;
            receipt.validate_key(&index.retry_key())?;
            receipt.verify(&record, &index)?;
        }
        Family::Maintenance if key.key.starts_with(RETRY) => {
            let receipt = super::retry_receipt::RetryReceipt::decode(bytes)?;
            if receipt.is_accounted() {
                receipt.linked_tenant(view, key)?;
            }
        }
        _ => {}
    }
    Ok(())
}

/// Original record horizons and effect count. These describe the protected
/// history, never permission to replay a body, retire an identity or redeliver.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct InboxRetention {
    pub attempt_generation: u64,
    pub result_expires: u64,
    pub identity_expires: u64,
    pub effect_count: usize,
}

impl From<&CommandRecord> for InboxRetention {
    fn from(record: &CommandRecord) -> Self {
        Self {
            attempt_generation: record.attempt(),
            result_expires: record.result_expires(),
            identity_expires: record.identity_expires(),
            effect_count: record.effect_ids().len(),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct InboxDeliveryInspection {
    pub retention: InboxRetention,
    pub outcome: Outcome,
    pub abort: Option<InboxAbortSelector>,
    pub poison_review: Option<super::InboxPoisonReview>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum InboxDeliveryStatus {
    Retained(InboxDeliveryInspection),
    Expired,
}

/// Description of the exact approved operation before it can be retried. The
/// runtime independently verifies this data against the original durable abort.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct InboxAbortSelector {
    pub command: Identity,
    pub attempt_generation: u64,
    pub transaction: Identity,
    pub owner_fence: Identity,
}

/// Descriptive metadata for one authenticated stream sequence. The caller
/// supplies current operator authority, the configured trigger's recovery scope
/// and the original read view. Only committed and rejected deliveries have an
/// inbox marker. A missing outcome never grants retry or replay permission.
pub fn inspect_inbox_delivery(
    view: &ReadView,
    source: &InboxScope,
    operation: &str,
    recovery_scope: &str,
    stream_sequence: u64,
) -> Result<Option<InboxDeliveryInspection>, StoreError> {
    let status =
        inspect_inbox_delivery_status(view, source, operation, recovery_scope, stream_sequence)?;
    Ok(match status {
        Some(InboxDeliveryStatus::Retained(delivery)) => Some(delivery),
        Some(InboxDeliveryStatus::Expired) | None => None,
    })
}

/// Inspect the original scoped disposition or an explicitly retired identity.
/// Expiry conveys no historical outcome or permission to replay the delivery.
pub fn inspect_inbox_delivery_status(
    view: &ReadView,
    source: &InboxScope,
    operation: &str,
    recovery_scope: &str,
    stream_sequence: u64,
) -> Result<Option<InboxDeliveryStatus>, StoreError> {
    require_existing(view, source)?;
    if stream_sequence == 0 {
        return Err(StoreError::Invalid);
    }
    let binding = source.input_binding()?;
    let key = inbox_row_key(
        &source.tenant,
        &source.namespace,
        source.incarnation,
        &source.provider,
        &binding,
        &stream_sequence.to_string(),
    );
    let Some(bytes) = view.get_bounded(&key, 86)? else {
        let result = inspect_inbox_attempt(
            view,
            source,
            operation,
            recovery_scope,
            &binding,
            stream_sequence,
        );
        return result.map_err(storage_error);
    };
    let result = (|| {
        let record = linked_inbox_attempt(view, &key, &bytes)?;
        let current = read_command_metadata(view, &command_row_key(record.id))?;
        if current != record {
            return Err(AtomicError::Corrupt);
        }
        // The stream marker is scoped to the input source, whereas command
        // recovery also requires the original operation and caller identity.
        if record.key.entity != source.entity
            || record.key.operation != operation
            || record.key.recovery_scope != recovery_scope
        {
            return Ok(None);
        }
        Ok(Some(InboxDeliveryStatus::Retained(
            InboxDeliveryInspection {
                outcome: record.outcome(),
                retention: InboxRetention::from(&record),
                abort: None,
                poison_review: None,
            },
        )))
    })();
    result.map_err(storage_error)
}

fn inspect_inbox_attempt(
    view: &ReadView,
    source: &InboxScope,
    operation: &str,
    recovery_scope: &str,
    binding: &str,
    sequence: u64,
) -> Result<Option<InboxDeliveryStatus>, AtomicError> {
    let message = sequence.to_string();
    let key = CommandKey {
        tenant: source.tenant.clone(),
        namespace: source.namespace.clone(),
        incarnation: source.incarnation.to_string(),
        recovery_scope: recovery_scope.into(),
        operation: operation.into(),
        entity: source.entity.clone(),
        client_key: inbox_command_key(&source.provider, binding, &message)?,
    };
    let id = super::command_identity(&key)?;
    let Some(bytes) = command_metadata_bytes(view, &command_row_key(id))? else {
        return Ok(None);
    };
    if super::RetiredCommand::is_present(&bytes) {
        super::RetiredCommand::decode(&bytes)?.verify_key(&key)?;
        return Ok(Some(InboxDeliveryStatus::Expired));
    }
    let record = CommandRecord::decode(&bytes)?;
    if record.key() != &key
        || record.id() != id
        || !record.inbox_identity().is_some_and(|inbox| {
            inbox.provider == source.provider
                && inbox.binding == binding
                && inbox.message == message
        })
        || !matches!(record.outcome(), Outcome::Pending | Outcome::Aborted)
        || read_command_metadata(view, &attempt_row_key(id, record.attempt()))? != record
    {
        return Err(AtomicError::Corrupt);
    }
    Ok(Some(InboxDeliveryStatus::Retained(
        InboxDeliveryInspection {
            outcome: record.outcome(),
            retention: InboxRetention::from(&record),
            abort: record.abort_proof().map(|owner_fence| InboxAbortSelector {
                command: id,
                attempt_generation: record.attempt(),
                transaction: record.transaction_id(),
                owner_fence,
            }),
            poison_review: record.inbox_poison_review(),
        },
    )))
}

fn linked_inbox_attempt(
    view: &ReadView,
    key: &RowKey,
    bytes: &[u8],
) -> Result<CommandRecord, AtomicError> {
    let marker = inbox(bytes)?;
    let record = read_command_metadata(view, &attempt_row_key(marker.command, marker.attempt))?;
    let approved = record.inbox.as_ref().ok_or(AtomicError::Corrupt)?;
    if approved.row_key(&record.key)? != *key
        || record.id != marker.command
        || record.attempt != marker.attempt
        || record.outcome != marker.outcome
        || approved.payload_digest != marker.payload
        || record.completed_at != marker.completed_at
    {
        return Err(AtomicError::Corrupt);
    }
    Ok(record)
}

pub(super) fn command_metadata_bytes(
    view: &ReadView,
    key: &RowKey,
) -> Result<Option<Vec<u8>>, StoreError> {
    match view.get_bounded(key, METADATA_BYTES) {
        // The engine may enforce an even smaller value bound.
        Err(StoreError::Invalid) => view.get(key),
        result => result,
    }
}

fn read_command_metadata(view: &ReadView, key: &RowKey) -> Result<CommandRecord, AtomicError> {
    let bytes = command_metadata_bytes(view, key)?.ok_or(AtomicError::Corrupt)?;
    CommandRecord::decode(&bytes)
}

fn validate_command(view: &ReadView, bytes: &[u8]) -> Result<(), AtomicError> {
    if super::RetiredCommand::is_present(bytes) {
        return validate_floor(view, bytes);
    }
    let command = CommandRecord::decode(bytes)?;
    if required(view, &attempt_row_key(command.id, command.attempt))? != bytes {
        return Err(AtomicError::Corrupt);
    }
    let audit = super::retention::RetentionAudit::capture(&command)?;
    let purged = audit.as_ref().map_or(0, |audit| audit.purged_attempts);
    for generation in 1..=purged {
        for key in [
            attempt_row_key(command.id, generation),
            result_row_key(command.id, generation),
        ] {
            let present = if key.family == Family::Result {
                read_result(view, &key)?.is_some()
            } else {
                view.get(&key)?.is_some()
            };
            if present {
                return Err(AtomicError::Corrupt);
            }
        }
    }
    for generation in purged + 1..command.attempt {
        let prior =
            CommandRecord::decode(&required(view, &attempt_row_key(command.id, generation))?)?;
        if prior.outcome != Outcome::Aborted || !same_original(&prior, &command) {
            return Err(AtomicError::Corrupt);
        }
    }
    validate_disposition(view, &command, &command)
}

fn same_original(one: &CommandRecord, two: &CommandRecord) -> bool {
    one.accounted == two.accounted
        && one.id == two.id
        && one.key == two.key
        && one.fingerprint == two.fingerprint
        && one.source == two.source
        && one.result_read_policy == two.result_read_policy
        && one.result_policy == two.result_policy
        && one.admitted_at == two.admitted_at
        && one.result_expires == two.result_expires
        && one.identity_expires == two.identity_expires
        && one.inbox == two.inbox
}

fn validate_disposition(
    view: &ReadView,
    record: &CommandRecord,
    current: &CommandRecord,
) -> Result<(), AtomicError> {
    verify_result(
        &required(view, &result_row_key(record.id, record.attempt))?,
        record,
    )?;
    let reservation = view.get(&reservation_key(&record.id.0)?)?;
    // This row is command-wide: after an explicitly proven abort, its owner
    // can be a newer Pending generation rather than this historical record.
    if current.outcome == Outcome::Pending {
        let bytes = reservation.as_deref().ok_or(AtomicError::Corrupt)?;
        let reservation = LogicalReservation::decode(bytes)?;
        if bytes != reservation.encode_for(current.accounted)?
            || reservation.generation != current.attempt
            || reservation.bytes != current.result_policy.reservation_for(current.accounted)?
        {
            return Err(AtomicError::Corrupt);
        }
    } else if reservation.is_some() {
        return Err(AtomicError::Corrupt);
    }
    let (usage, _, bytes) = super::writer::Usage::read(view, &record.key)?;
    if bytes.is_none() || usage.accounted != record.accounted {
        return Err(AtomicError::Corrupt);
    }
    if record.accounted && record.outcome != Outcome::Pending {
        let reserved = super::retention::RetentionAudit::capture(record)?
            .map_or(Ok(super::retention::AUDIT_RESERVED_BYTES), |audit| {
                audit.reservation()
            })?;
        if current.attempt == record.attempt && usage.reserved < reserved {
            return Err(AtomicError::Corrupt);
        }
    }
    let audit = super::retention::RetentionAudit::capture(record)?;
    if let Some(audit) = &audit {
        if audit.attempt == record.attempt {
            audit.verify(record)?;
        } else if audit.attempt < record.attempt || record.outcome != Outcome::Aborted {
            return Err(AtomicError::Corrupt);
        }
    }
    let purged = usize::try_from(
        audit
            .as_ref()
            .filter(|audit| audit.attempt == record.attempt)
            .map_or(0, |audit| audit.purged),
    )
    .map_err(|_| AtomicError::Corrupt)?;
    for effect in record.effects.iter().take(purged) {
        for key in [
            latent_effects::dispatch_store::effect_row_key(&effect.hex())?,
            latent_effects::dispatch_store::effect_payload_key(&effect.hex())?,
        ] {
            if view.get(&key)?.is_some() {
                return Err(AtomicError::Corrupt);
            }
        }
    }
    for effect in record.effects.iter().skip(purged) {
        let bytes = required(
            view,
            &latent_effects::dispatch_store::effect_row_key(&effect.hex())?,
        )?;
        let effect_record = latent_effects::dispatch::EffectRecord::decode(&bytes)?;
        let authority = effect_record.authority()?;
        if authority.link().command != record.id.hex()
            || authority.link().attempt != record.attempt
            || authority.link().commit != record.disposition_id().hex()
            || authority.link().effect != effect.hex()
            || authority.scope().tenant != record.key.tenant
            || authority.scope().namespace != record.key.namespace
            || authority.scope().incarnation != super::incarnation(&record.key)?
            || authority.link().caller_scope != record.key.recovery_scope
        {
            return Err(AtomicError::Corrupt);
        }
        let payload = latent_effects::payload::PayloadRecord::decode(&required(
            view,
            &latent_effects::dispatch_store::effect_payload_key(&effect.hex())?,
        )?)?;
        payload.verify(&authority)?;
    }
    if matches!(record.outcome, Outcome::Committed | Outcome::Rejected) {
        if let Some(identity) = &record.inbox {
            let marker = inbox(&required(view, &identity.row_key(&record.key)?)?)?;
            if marker.command != record.id
                || marker.attempt != record.attempt
                || marker.outcome != record.outcome
                || marker.payload != identity.payload_digest
                || marker.completed_at != record.completed_at
            {
                return Err(AtomicError::Corrupt);
            }
        }
    }
    Ok(())
}

fn validate_floor(view: &ReadView, bytes: &[u8]) -> Result<(), AtomicError> {
    let floor = super::RetiredCommand::decode(bytes)?;
    let namespace_key = RowKey {
        family: Family::Namespace,
        key: latent_state::namespace::namespace_record_key(
            &latent_core::TenantId(floor.tenant.clone()),
            &latent_core::StateNamespaceId(floor.namespace_name.clone()),
        )
        .map_err(|_| AtomicError::Corrupt)?,
    };
    let namespace =
        latent_state::namespace::NamespaceRecord::decode(&required(view, &namespace_key)?)
            .map_err(|_| AtomicError::Corrupt)?;
    if namespace.version.incarnation != floor.incarnation || namespace.pins.retained_results == 0 {
        return Err(AtomicError::Corrupt);
    }
    let key =
        super::writer::usage_row_key(&floor.tenant, &floor.namespace_name, floor.incarnation)?;
    let (usage, _, value) = super::writer::Usage::read_row(view, key)?;
    if value.is_none()
        || !usage.accounted
        || usage.results == 0
        || usage.result_bytes < super::writer::row_charge(&command_row_key(floor.command), bytes)?
    {
        return Err(AtomicError::Corrupt);
    }
    for key in [reservation_key(&floor.command.0)?] {
        if view.get(&key)?.is_some() {
            return Err(AtomicError::Corrupt);
        }
    }
    for generation in 1..=16 {
        for key in [
            attempt_row_key(floor.command, generation),
            result_row_key(floor.command, generation),
            super::retention::RetryIndex::row_key(floor.command, generation),
        ] {
            let present = if key.family == Family::Result {
                read_result(view, &key)?.is_some()
            } else {
                view.get(&key)?.is_some()
            };
            if present {
                return Err(AtomicError::Corrupt);
            }
        }
    }
    Ok(())
}

fn verify_result(bytes: &[u8], record: &CommandRecord) -> Result<(), AtomicError> {
    if record.outcome == Outcome::Pending {
        let (id, generation, replay) = pending(bytes)?;
        if id != record.id || generation != record.attempt || replay != record.result_policy.replay
        {
            return Err(AtomicError::Corrupt);
        }
        Ok(())
    } else if bytes.starts_with(b"LCE\0") {
        ExpiredResult::decode(bytes)?.verify(record)
    } else {
        DurableResult::decode(bytes)?.verify(record)
    }
}

/// Run all ten logical families in bounded coherent pages. A foreign codec
/// callback is mandatory for namespaces, state, dispatcher history and indexes;
/// it must reject uninstalled formats rather than accepting opaque records.
pub fn validate_view(
    view: &ReadView,
    foreign: impl FnMut(&ReadView, &RowKey, &[u8]) -> Result<(), StoreError>,
) -> Result<(), StoreError> {
    validate_view_observed(view, foreign, |_, _, _| Ok(()))
}

/// Observe each row after the original closed codec/link validation, during
/// that same finite walk. The observer owns no view and cannot publish state.
pub fn validate_view_observed(
    view: &ReadView,
    foreign: impl FnMut(&ReadView, &RowKey, &[u8]) -> Result<(), StoreError>,
    observer: impl FnMut(&ReadView, &RowKey, &[u8]) -> Result<(), StoreError>,
) -> Result<(), StoreError> {
    validate_view_observed_with_checkpoint(view, foreign, observer, || Ok(()))
}

/// Preserve the original reservation during both the outer walk and nested
/// bounded payload inventories, including their final successful page.
pub fn validate_view_observed_with_checkpoint(
    view: &ReadView,
    mut foreign: impl FnMut(&ReadView, &RowKey, &[u8]) -> Result<(), StoreError>,
    mut observer: impl FnMut(&ReadView, &RowKey, &[u8]) -> Result<(), StoreError>,
    mut checkpoint: impl FnMut() -> Result<(), StoreError>,
) -> Result<(), StoreError> {
    let mut total = 0usize;
    for family in [
        Family::Namespace,
        Family::State,
        Family::Tombstone,
        Family::Command,
        Family::Result,
        Family::Outbox,
        Family::Attempt,
        Family::Inbox,
        Family::PayloadReference,
        Family::Maintenance,
    ] {
        let mut resume = None;
        loop {
            checkpoint()?;
            let page = view.scan_after(family, b"", resume.as_deref(), 128, 2 * 1024 * 1024)?;
            total = total
                .checked_add(page.rows.len())
                .ok_or(StoreError::Capacity)?;
            if total > 65_536 {
                return Err(StoreError::Capacity);
            }
            for (key, bytes) in &page.rows {
                checkpoint()?;
                if latent_state::payload_references::owns_row(key) {
                    if !latent_state::payload_references::validate_physical_inventory_head_with_checkpoint(
                        view, key, bytes, &mut checkpoint,
                    )? && !latent_state::payload_references::validate_state_linked_row(
                        view, key, bytes,
                    )? {
                        super::payload_links::inspect_payload_reference(view, key, bytes)
                            .map_err(storage_error)?;
                    }
                    observer(view, key, bytes)?;
                    continue;
                }
                match validate_linked_row(view, key, bytes) {
                    Err(StoreError::UnsupportedFormat) => foreign(view, key, bytes)?,
                    other => other?,
                }
                if (key.family == Family::Outbox
                    && key
                        .key
                        .starts_with(latent_effects::dispatch_store::EFFECT_PREFIX))
                    || (key.family == Family::PayloadReference
                        && key
                            .key
                            .starts_with(latent_effects::dispatch_store::PAYLOAD_PREFIX))
                {
                    validate_effect_link(view, key, bytes).map_err(storage_error)?;
                }
                observer(view, key, bytes)?;
            }
            match page.resume {
                Some(next) => resume = Some(next),
                None => break,
            }
        }
    }
    checkpoint()
}

pub(super) fn tenant_for_linked_row(
    view: &ReadView,
    key: &RowKey,
    bytes: &[u8],
) -> Result<latent_core::TenantId, AtomicError> {
    validate_linked(view, key, bytes)?;
    let record = match key.family {
        Family::Command if super::RetiredCommand::is_present(bytes) => {
            return Ok(latent_core::TenantId(
                super::RetiredCommand::decode(bytes)?.tenant,
            ))
        }
        Family::Command | Family::Attempt => CommandRecord::decode(bytes)?,
        Family::Result => {
            let (command, attempt) = identity_attempt(key, RESULT)?;
            CommandRecord::decode(&required(view, &attempt_row_key(command, attempt))?)?
        }
        Family::Inbox => {
            let marker = inbox(bytes)?;
            CommandRecord::decode(&required(
                view,
                &attempt_row_key(marker.command, marker.attempt),
            )?)?
        }
        Family::Maintenance if key.key.starts_with(KEY_PREFIX) => {
            let command = identity(key, KEY_PREFIX)?;
            CommandRecord::decode(&required(view, &command_row_key(command))?)?
        }
        Family::Maintenance if key.key.starts_with(RETRY) => {
            return super::retry_receipt::RetryReceipt::decode(bytes)?.linked_tenant(view, key)
        }
        Family::Maintenance if key.key.starts_with(super::retention::RETRY_INDEX_PREFIX) => {
            let index = super::retention::RetryIndex::decode(bytes)?;
            CommandRecord::decode(&required(
                view,
                &attempt_row_key(index.command, index.attempt),
            )?)?
        }
        _ => return Err(AtomicError::UnsupportedFormat),
    };
    if !record.accounted {
        return Err(AtomicError::UnsupportedFormat);
    }
    Ok(latent_core::TenantId(record.key.tenant))
}

fn validate_effect_link(view: &ReadView, key: &RowKey, bytes: &[u8]) -> Result<(), AtomicError> {
    let effect = if key.family == Family::Outbox {
        latent_effects::dispatch::EffectRecord::decode(bytes)?
            .authority()?
            .link()
            .effect
            .clone()
    } else {
        latent_effects::payload::PayloadRecord::decode(bytes)?
            .effect()
            .to_owned()
    };
    let record = latent_effects::dispatch::EffectRecord::decode(&required(
        view,
        &latent_effects::dispatch_store::effect_row_key(&effect)?,
    )?)?;
    let authority = record.authority()?;
    let command_id = parse_identity(&authority.link().command)?;
    let command = CommandRecord::decode(&required(
        view,
        &attempt_row_key(command_id, authority.link().attempt),
    )?)?;
    if command.outcome != Outcome::Committed
        || command
            .effect_ids()
            .get(authority.link().sequence as usize)
            .map(|i| i.hex())
            .as_deref()
            != Some(effect.as_str())
        || authority.link().commit != command.disposition_id().hex()
        || authority.link().caller_scope != command.key.recovery_scope
        || authority.scope().tenant != command.key.tenant
        || authority.scope().namespace != command.key.namespace
        || authority.scope().incarnation != super::incarnation(&command.key)?
        || authority.scope().publication != command.source.publication
    {
        return Err(AtomicError::Corrupt);
    }
    let payload = latent_effects::payload::PayloadRecord::decode(&required(
        view,
        &latent_effects::dispatch_store::effect_payload_key(&effect)?,
    )?)?;
    payload.verify(&authority)?;
    Ok(())
}

pub(super) fn parse_identity(text: &str) -> Result<Identity, AtomicError> {
    if text.len() != 64 {
        return Err(AtomicError::Corrupt);
    }
    let mut bytes = [0u8; 32];
    for (slot, pair) in bytes.iter_mut().zip(text.as_bytes().chunks_exact(2)) {
        let digit = |byte| match byte {
            b'0'..=b'9' => Ok(byte - b'0'),
            b'a'..=b'f' => Ok(byte - b'a' + 10),
            _ => Err(AtomicError::Corrupt),
        };
        *slot = (digit(pair[0])? << 4) | digit(pair[1])?;
    }
    Ok(Identity(bytes))
}

fn identity(key: &RowKey, prefix: &[u8]) -> Result<Identity, AtomicError> {
    if !key.key.starts_with(prefix) || key.key.len() != prefix.len() + 32 {
        return Err(AtomicError::Corrupt);
    }
    Ok(Identity(
        key.key[prefix.len()..]
            .try_into()
            .map_err(|_| AtomicError::Corrupt)?,
    ))
}
fn identity_attempt(key: &RowKey, prefix: &[u8]) -> Result<(Identity, u64), AtomicError> {
    if !key.key.starts_with(prefix) || key.key.len() != prefix.len() + 40 {
        return Err(AtomicError::Corrupt);
    }
    let id = Identity(
        key.key[prefix.len()..prefix.len() + 32]
            .try_into()
            .map_err(|_| AtomicError::Corrupt)?,
    );
    let generation = u64::from_be_bytes(
        key.key[prefix.len() + 32..]
            .try_into()
            .map_err(|_| AtomicError::Corrupt)?,
    );
    if generation == 0 || generation > 16 {
        return Err(AtomicError::Corrupt);
    }
    Ok((id, generation))
}
fn pending(bytes: &[u8]) -> Result<(Identity, u64, ReplayPolicy), AtomicError> {
    let mut input = Decoder::new(bytes, b"LCP\0\x01", 46)?;
    let id = input.identity()?;
    let generation = input.number()?;
    let replay = match input.byte()? {
        1 => ReplayPolicy::Full,
        2 => ReplayPolicy::ReceiptOnly,
        _ => return Err(AtomicError::Corrupt),
    };
    input.finish()?;
    if generation == 0 || generation > 16 {
        return Err(AtomicError::Corrupt);
    }
    Ok((id, generation, replay))
}
struct InboxMarker {
    command: Identity,
    attempt: u64,
    outcome: Outcome,
    payload: Identity,
    completed_at: u64,
}
fn inbox(bytes: &[u8]) -> Result<InboxMarker, AtomicError> {
    let mut input = Decoder::new(bytes, b"LIC\0\x01", 86)?;
    let command = input.identity()?;
    let attempt = input.number()?;
    let outcome = match input.byte()? {
        1 => Outcome::Committed,
        2 => Outcome::Rejected,
        _ => return Err(AtomicError::Corrupt),
    };
    let payload = input.identity()?;
    let completed_at = input.number()?;
    input.finish()?;
    if attempt == 0 || attempt > 16 {
        return Err(AtomicError::Corrupt);
    }
    Ok(InboxMarker {
        command,
        attempt,
        outcome,
        payload,
        completed_at,
    })
}
// Result bytes can be much larger than other record types. Bound them before
// copying, including linked-record validation performed before maintenance.
pub(super) fn read_result(view: &ReadView, key: &RowKey) -> Result<Option<Vec<u8>>, StoreError> {
    match view.get_bounded(key, super::codec::RESULT_BYTES) {
        Err(StoreError::Invalid) => view.get(key),
        result => result,
    }
}

fn required(view: &ReadView, key: &RowKey) -> Result<Vec<u8>, AtomicError> {
    let value = if key.family == Family::Result {
        read_result(view, key)?
    } else {
        view.get(key)?
    };
    value.ok_or(AtomicError::Corrupt)
}
fn namespace_usage_key(bytes: &[u8]) -> Result<(), AtomicError> {
    let mut rest = bytes.strip_prefix(b"ns-v1\0").ok_or(AtomicError::Corrupt)?;
    for _ in 0..2 {
        let header = rest.get(..2).ok_or(AtomicError::Corrupt)?;
        let length = usize::from(u16::from_le_bytes(
            header.try_into().map_err(|_| AtomicError::Corrupt)?,
        ));
        if !(1..=256).contains(&length) {
            return Err(AtomicError::Corrupt);
        }
        let text = std::str::from_utf8(rest.get(2..2 + length).ok_or(AtomicError::Corrupt)?)
            .map_err(|_| AtomicError::Corrupt)?;
        super::id(text).map_err(|_| AtomicError::Corrupt)?;
        rest = &rest[2 + length..];
    }
    if rest.len() != 8
        || u64::from_le_bytes(rest.try_into().map_err(|_| AtomicError::Corrupt)?) == 0
    {
        return Err(AtomicError::Corrupt);
    }
    Ok(())
}
fn storage_error(error: AtomicError) -> StoreError {
    match error {
        AtomicError::UnsupportedFormat => StoreError::UnsupportedFormat,
        AtomicError::Limit => StoreError::Capacity,
        AtomicError::Expired => StoreError::SnapshotExpired,
        AtomicError::Unavailable | AtomicError::RecoveryRequired => StoreError::Unavailable,
        _ => StoreError::Corrupt,
    }
}
