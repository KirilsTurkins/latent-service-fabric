//! Count/generation changes share the original envelope transaction. A missing
//! index with a positive head cannot become an affirmative reclamation grant.
use super::{
    append, checked_text, key, physical_prefix, AtomicBatch, Family, LocalPayloadIdentity,
    PayloadReference, ReadView, RowKey, StoreError, MAX_REFERENCE_BYTES,
};
use std::collections::BTreeMap;
const PREFIX: &[u8] = b"immutable-payload-retention-head-v1\0";
const FORMAT: &[u8] = b"LPH\0\x01";
struct Head {
    payload: LocalPayloadIdentity,
    generation: u64,
    owners: u64,
}
fn head_key(payload: &LocalPayloadIdentity) -> Result<RowKey, StoreError> {
    let prefix = physical_prefix(payload)?;
    Ok(key(PREFIX, &prefix[super::PHYSICAL_PREFIX.len()..]))
}
pub(super) fn is_head(key: &RowKey) -> bool {
    key.family == Family::PayloadReference && key.key.starts_with(PREFIX)
}
pub(super) fn validate_head(key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
    let head = decode(bytes)?;
    if head_key(&head.payload)? != *key {
        return Err(StoreError::Corrupt);
    }
    Ok(())
}
pub(super) fn head_tenant(key: &RowKey, bytes: &[u8]) -> Result<String, StoreError> {
    validate_head(key, bytes)?;
    Ok(decode(bytes)?.payload.tenant)
}
pub fn physical_owner_count(
    view: &ReadView,
    payload: &LocalPayloadIdentity,
) -> Result<Option<u64>, StoreError> {
    let key = head_key(payload)?;
    let bytes = view.get_bounded(&key, MAX_REFERENCE_BYTES)?;
    bytes
        .as_deref()
        .map(|bytes| {
            validate_head(&key, bytes)?;
            Ok(decode(bytes)?.owners)
        })
        .transpose()
}

pub struct RetiredPayloadPage {
    pub payloads: Vec<LocalPayloadIdentity>,
    pub resume: Option<Vec<u8>>,
}

/// Visit at most one page of retention heads, including heads still in use.
/// These candidates describe durable ownership only. The physical object,
/// current scope, and every live pin must be checked before reclamation.
pub fn retired_payload_heads(
    view: &ReadView,
    tenant: &latent_core::TenantId,
    after: Option<&[u8]>,
) -> Result<RetiredPayloadPage, StoreError> {
    checked_text(&tenant.0)?;
    if let Some(after) = after {
        if after.len() != PREFIX.len() + 32 || !after.starts_with(PREFIX) {
            return Err(StoreError::Conflict);
        }
        let key = key(PREFIX, &after[PREFIX.len()..]);
        let bytes = view
            .get_bounded(&key, MAX_REFERENCE_BYTES)?
            .ok_or(StoreError::Conflict)?;
        validate_head(&key, &bytes)?;
        if decode(&bytes)?.payload.tenant != tenant.0 {
            return Err(StoreError::Conflict);
        }
    }
    let rows = view.scan_after(
        Family::PayloadReference,
        PREFIX,
        after,
        16,
        16 * MAX_REFERENCE_BYTES,
    )?;
    let mut payloads = Vec::new();
    for (key, bytes) in rows.rows {
        let head = decode(&bytes)?;
        if head_key(&head.payload)? != key || head.payload.tenant != tenant.0 {
            return Err(StoreError::Corrupt);
        }
        if head.owners == 0 {
            payloads.push(head.payload);
        }
    }
    Ok(RetiredPayloadPage {
        payloads,
        resume: rows.resume,
    })
}

/// Inspect one bounded page against the durable generation of a physical object.
/// A continuation from a changed head is refused even when the owner count is
/// unchanged. The caller must enforce tenant and namespace authorization.
pub fn review_physical_owner_page(
    view: &ReadView,
    payload: &LocalPayloadIdentity,
    continuation: Option<(u64, &[u8])>,
) -> Result<(super::PayloadReferencePage, Option<u64>), StoreError> {
    let key = head_key(payload)?;
    let head = view
        .get_bounded(&key, MAX_REFERENCE_BYTES)?
        .map(|bytes| decode(&bytes))
        .transpose()?;
    if let Some(head) = &head {
        if head_key(&head.payload)? != key {
            return Err(StoreError::Corrupt);
        }
    }
    let generation = head.as_ref().map(|head| head.generation);
    if let Some((expected, after)) = continuation {
        let prefix = physical_prefix(payload)?;
        if Some(expected) != generation
            || after.len() != prefix.len() + 32
            || !after.starts_with(&prefix)
        {
            return Err(StoreError::Conflict);
        }
        let anchor = RowKey {
            family: Family::PayloadReference,
            key: after.to_vec(),
        };
        let row = view
            .get_bounded(&anchor, MAX_REFERENCE_BYTES)?
            .ok_or(StoreError::Conflict)?;
        super::validate_row(view, &anchor, &row)?;
    }
    let page = super::required_physical_page(
        view,
        payload,
        continuation.map(|(_, after)| after),
        super::MAX_REFERENCE_UPDATES,
        super::MAX_REFERENCE_UPDATES * MAX_REFERENCE_BYTES,
    )?;
    let owners = head.as_ref().map_or(0, |head| head.owners);
    if page.references.len() as u64 > owners
        || (continuation.is_none()
            && page.resume.is_none()
            && page.references.len() as u64 != owners)
    {
        return Err(StoreError::Corrupt);
    }
    Ok((page, generation))
}

/// Plan removal of one reviewed zero-owner head and release its exact tenant
/// metadata charge. The provider must prove durable physical absence before
/// applying this plan under its publication guard.
pub fn prepare_retired_head_removal(
    view: &ReadView,
    payload: &LocalPayloadIdentity,
    expected_generation: u64,
) -> Result<AtomicBatch, StoreError> {
    let (page, generation) = review_physical_owner_page(view, payload, None)?;
    if generation != Some(expected_generation)
        || !page.references.is_empty()
        || page.resume.is_some()
    {
        return Err(StoreError::Conflict);
    }
    let key = head_key(payload)?;
    let bytes = view
        .get_bounded(&key, MAX_REFERENCE_BYTES)?
        .ok_or(StoreError::Conflict)?;
    let usage = super::census_usage(&key, &bytes)?;
    let tenant = latent_core::TenantId(payload.tenant.clone());
    let accounting = crate::tenant::prepare_update(
        view,
        &tenant,
        crate::tenant::TenantDelta {
            removed: usage,
            ..crate::tenant::TenantDelta::default()
        },
    )?;
    let mut batch = AtomicBatch::default();
    append(&mut batch, key, Some(bytes), None)?;
    accounting.append_to(&mut batch)?;
    Ok(batch)
}

/// Validate one declared head and all its reciprocal indexes in bounded pages.
/// `false` means this key belongs to another catalogue row type. The supplied
/// view must be the same view used for the surrounding startup inventory.
pub fn validate_physical_inventory_head(
    view: &ReadView,
    key: &RowKey,
    bytes: &[u8],
) -> Result<bool, StoreError> {
    validate_physical_inventory_head_with_checkpoint(view, key, bytes, &mut || Ok(()))
}

/// Validate the reciprocal indexes while honoring the caller's original work
/// reservation between bounded pages. The callback grants no storage access.
pub fn validate_physical_inventory_head_with_checkpoint(
    view: &ReadView,
    key: &RowKey,
    bytes: &[u8],
    checkpoint: &mut dyn FnMut() -> Result<(), StoreError>,
) -> Result<bool, StoreError> {
    if !is_head(key) {
        return Ok(false);
    }
    checkpoint()?;
    validate_head(key, bytes)?;
    if view.get_bounded(key, MAX_REFERENCE_BYTES)?.as_deref() != Some(bytes) {
        return Err(StoreError::Corrupt);
    }
    let head = decode(bytes)?;
    let mut inventory = PhysicalInventory::begin(view, &head.payload)?;
    loop {
        checkpoint()?;
        let (_, complete) = inventory.next_page(
            view,
            super::MAX_REFERENCE_UPDATES,
            super::MAX_REFERENCE_UPDATES * MAX_REFERENCE_BYTES,
        )?;
        if complete {
            checkpoint()?;
            let _ = view.is_empty()?;
            return Ok(true);
        }
    }
}

/// A bounded, generation-fenced inventory of one physical object's owners.
/// Each page is checked against the original live view, engine and head bytes.
/// Completion is an observation, not authority to delete or read an object.
pub struct PhysicalInventory {
    payload: LocalPayloadIdentity,
    binding: crate::embedded::StoreBinding,
    view: usize,
    head: Option<Vec<u8>>,
    expected: u64,
    observed: u64,
    after: Option<Vec<u8>>,
    finished: bool,
}

impl PhysicalInventory {
    pub fn begin(view: &ReadView, payload: &LocalPayloadIdentity) -> Result<Self, StoreError> {
        let key = head_key(payload)?;
        let head = view.get_bounded(&key, MAX_REFERENCE_BYTES)?;
        let expected = match &head {
            Some(bytes) => {
                validate_head(&key, bytes)?;
                decode(bytes)?.owners
            }
            None => 0,
        };
        Ok(Self {
            payload: payload.clone(),
            binding: view.binding(),
            view: view.identity(),
            head,
            expected,
            observed: 0,
            after: None,
            finished: false,
        })
    }

    /// Returns a bounded page and whether the complete inventory matched its
    /// head. Callers must restart on conflict and independently obtain any
    /// publication or reclamation authority they need.
    pub fn next_page(
        &mut self,
        view: &ReadView,
        maximum_rows: usize,
        maximum_bytes: usize,
    ) -> Result<(Vec<PayloadReference>, bool), StoreError> {
        if self.finished {
            return Err(StoreError::Invalid);
        }
        // Any failed or unwound page invalidates the whole observation. Only
        // a fully verified incomplete page may make this cursor usable again.
        self.finished = true;
        if view.identity() != self.view
            || !view.is_bound_to(&self.binding)
            || view.get_bounded(&head_key(&self.payload)?, MAX_REFERENCE_BYTES)? != self.head
        {
            return Err(StoreError::Conflict);
        }
        let page = super::required_physical_page(
            view,
            &self.payload,
            self.after.as_deref(),
            maximum_rows,
            maximum_bytes,
        )?;
        let observed = self
            .observed
            .checked_add(page.references.len() as u64)
            .ok_or(StoreError::Capacity)?;
        if observed > self.expected || (page.resume.is_none() && observed != self.expected) {
            return Err(StoreError::Corrupt);
        }
        let _ = view.is_empty()?;
        self.observed = observed;
        self.after = page.resume;
        let complete = self.after.is_none();
        self.finished = complete;
        Ok((page.references, complete))
    }
}
pub(super) fn append_heads(
    view: &ReadView,
    updates: &[(Option<PayloadReference>, Option<PayloadReference>)],
    batch: &mut AtomicBatch,
) -> Result<(), StoreError> {
    let mut changes: BTreeMap<Vec<u8>, (LocalPayloadIdentity, i64, bool)> = BTreeMap::new();
    for (before, after) in updates {
        for (reference, delta, existed) in [(before, -1_i64, true), (after, 1_i64, false)] {
            if let Some(reference) = reference {
                let entry = changes.entry(head_key(&reference.payload)?.key).or_insert((
                    reference.payload.clone(),
                    0,
                    false,
                ));
                entry.1 = entry.1.checked_add(delta).ok_or(StoreError::Capacity)?;
                entry.2 |= existed;
            }
        }
    }
    for (bytes, (payload, delta, existed)) in changes {
        let key = RowKey {
            family: Family::PayloadReference,
            key: bytes,
        };
        let old = view.get_bounded(&key, MAX_REFERENCE_BYTES)?;
        let previous = if let Some(bytes) = &old {
            validate_head(&key, bytes)?;
            decode(bytes)?
        } else {
            if existed
                || !view
                    .scan_after(
                        Family::PayloadReference,
                        &physical_prefix(&payload)?,
                        None,
                        1,
                        4096,
                    )?
                    .rows
                    .is_empty()
            {
                return Err(StoreError::Corrupt);
            }
            Head {
                payload: payload.clone(),
                generation: 0,
                owners: 0,
            }
        };
        let owners = previous
            .owners
            .checked_add_signed(delta)
            .filter(|n| *n <= 65_536)
            .ok_or(StoreError::Corrupt)?;
        let generation = previous
            .generation
            .checked_add(1)
            .ok_or(StoreError::Capacity)?;
        append(
            batch,
            key,
            old,
            Some(encode(&Head {
                payload,
                generation,
                owners,
            })?),
        )?;
    }
    Ok(())
}
fn encode(head: &Head) -> Result<Vec<u8>, StoreError> {
    physical_prefix(&head.payload)?;
    checked_text(&head.payload.provider)?;
    if head.generation == 0 || head.owners > 65_536 || head.payload.provider_epoch == 0 {
        return Err(StoreError::Invalid);
    }
    let mut bytes = Vec::with_capacity(MAX_REFERENCE_BYTES);
    bytes.extend_from_slice(FORMAT);
    for number in [
        head.generation,
        head.owners,
        head.payload.provider_epoch,
        head.payload.size,
    ] {
        bytes.extend_from_slice(&number.to_le_bytes());
    }
    bytes.extend_from_slice(&head.payload.provider_configuration);
    bytes.extend_from_slice(&head.payload.digest);
    for text in [
        &head.payload.tenant,
        &head.payload.provider,
        &head.payload.blob_namespace,
        &head.payload.media_type,
    ] {
        checked_text(text)?;
        bytes.extend_from_slice(
            &u16::try_from(text.len())
                .map_err(|_| StoreError::Capacity)?
                .to_le_bytes(),
        );
        bytes.extend_from_slice(text.as_bytes());
    }
    if bytes.len() > MAX_REFERENCE_BYTES {
        return Err(StoreError::Capacity);
    }
    Ok(bytes)
}
fn decode(bytes: &[u8]) -> Result<Head, StoreError> {
    if bytes.len() > MAX_REFERENCE_BYTES || !bytes.starts_with(b"LPH\0") {
        return Err(StoreError::Corrupt);
    }
    if !bytes.starts_with(FORMAT) {
        return Err(StoreError::UnsupportedFormat);
    }
    let mut input = &bytes[FORMAT.len()..];
    let generation = number(&mut input)?;
    let owners = number(&mut input)?;
    let provider_epoch = number(&mut input)?;
    let size = number(&mut input)?;
    let provider_configuration = take(&mut input, 32)?
        .try_into()
        .map_err(|_| StoreError::Corrupt)?;
    let digest = take(&mut input, 32)?
        .try_into()
        .map_err(|_| StoreError::Corrupt)?;
    let payload = LocalPayloadIdentity {
        tenant: text(&mut input)?,
        provider: text(&mut input)?,
        blob_namespace: text(&mut input)?,
        media_type: text(&mut input)?,
        provider_epoch,
        provider_configuration,
        digest,
        size,
    };
    if !input.is_empty() || generation == 0 || owners > 65_536 || provider_epoch == 0 {
        return Err(StoreError::Corrupt);
    }
    physical_prefix(&payload).map_err(|_| StoreError::Corrupt)?;
    Ok(Head {
        payload,
        generation,
        owners,
    })
}
fn take<'a>(input: &mut &'a [u8], length: usize) -> Result<&'a [u8], StoreError> {
    let (value, rest) = input.split_at_checked(length).ok_or(StoreError::Corrupt)?;
    *input = rest;
    Ok(value)
}
fn number(input: &mut &[u8]) -> Result<u64, StoreError> {
    Ok(u64::from_le_bytes(
        take(input, 8)?
            .try_into()
            .map_err(|_| StoreError::Corrupt)?,
    ))
}
fn text(input: &mut &[u8]) -> Result<String, StoreError> {
    let length = usize::from(u16::from_le_bytes(
        take(input, 2)?
            .try_into()
            .map_err(|_| StoreError::Corrupt)?,
    ));
    if length == 0 || length > 128 {
        return Err(StoreError::Corrupt);
    }
    let value = std::str::from_utf8(take(input, length)?).map_err(|_| StoreError::Corrupt)?;
    checked_text(value).map_err(|_| StoreError::Corrupt)?;
    Ok(value.into())
}
