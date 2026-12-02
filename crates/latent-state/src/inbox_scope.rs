//! Durable first-source descriptions. The operator and protected recovery owners
//! must independently establish creation and restore authority; these rows and
//! plans are not evidence that older history has not been restored.

use crate::embedded::{
    AtomicBatch, ExpectedRow, Family, ReadView, RowKey, RowMutation, StoreError,
};
use latent_core::{StateNamespaceId, TenantId};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

const PREFIX: &[u8] = b"inbox-source-v1\0";
const MAX_BYTES: usize = 2048;

/// A host-selected logical subscription and its authenticated first origin.
/// Neither this value nor its stable key grants broker or namespace access.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct InboxScope {
    pub tenant: String,
    pub namespace: String,
    pub incarnation: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub entity: Option<String>,
    pub processing_scope: String,
    pub provider: String,
    pub stream: String,
    pub stream_created: String,
}

impl InboxScope {
    fn validate(&self) -> Result<(), StoreError> {
        for value in [
            &self.tenant,
            &self.namespace,
            &self.processing_scope,
            &self.provider,
            &self.stream,
            &self.stream_created,
        ] {
            if value.is_empty() || value.len() > 128 || value.chars().any(char::is_control) {
                return Err(StoreError::Invalid);
            }
        }
        if self.incarnation == 0
            || self.entity.as_ref().is_some_and(|entity| {
                entity.is_empty() || entity.len() > 128 || entity.chars().any(char::is_control)
            })
        {
            return Err(StoreError::Invalid);
        }
        Ok(())
    }

    fn key(&self) -> Result<RowKey, StoreError> {
        self.validate()?;
        let mut hash = Sha256::new();
        hash.update(PREFIX);
        let incarnation = self.incarnation.to_le_bytes();
        for part in [
            self.tenant.as_bytes(),
            self.namespace.as_bytes(),
            incarnation.as_slice(),
            self.processing_scope.as_bytes(),
        ] {
            hash.update((part.len() as u64).to_le_bytes());
            hash.update(part);
        }
        let mut key = PREFIX.to_vec();
        key.extend_from_slice(&hash.finalize());
        Ok(RowKey {
            family: Family::Maintenance,
            key,
        })
    }

    /// Derive the existing trusted-input scope identifier from the exact
    /// descriptive source. This digest does not authorize creating the record.
    pub fn input_binding(&self) -> Result<String, StoreError> {
        self.validate()?;
        let incarnation = self.incarnation.to_le_bytes();
        let mut hash = Sha256::new();
        hash.update(b"lsf-jetstream-input-scope-v1\0");
        for part in [
            self.tenant.as_bytes(),
            self.provider.as_bytes(),
            self.stream.as_bytes(),
            self.stream_created.as_bytes(),
            self.processing_scope.as_bytes(),
            self.namespace.as_bytes(),
            incarnation.as_slice(),
        ] {
            hash.update((part.len() as u64).to_le_bytes());
            hash.update(part);
        }
        if let Some(entity) = &self.entity {
            hash.update(b"lsf-inbox-fixed-entity-v1\0");
            hash.update((entity.len() as u64).to_le_bytes());
            hash.update(entity.as_bytes());
        }
        Ok(format!(
            "{:x}",
            latent_core::digest::HexDigest(hash.finalize())
        ))
    }

    fn encode(&self) -> Result<Vec<u8>, StoreError> {
        self.validate()?;
        let mut bytes = serde_json::to_vec(self).map_err(|_| StoreError::Invalid)?;
        if bytes.len() > MAX_BYTES - 32 {
            return Err(StoreError::Capacity);
        }
        // Detect damaged bytes; this checksum is not an authentication or
        // protected-restore continuity proof.
        let mut hash = Sha256::new();
        hash.update(PREFIX);
        hash.update(&bytes);
        bytes.extend_from_slice(&hash.finalize());
        Ok(bytes)
    }

    fn decode(bytes: &[u8]) -> Result<Self, StoreError> {
        if bytes.len() <= 32 || bytes.len() > MAX_BYTES {
            return Err(StoreError::Corrupt);
        }
        let value: Self =
            serde_json::from_slice(&bytes[..bytes.len() - 32]).map_err(|_| StoreError::Corrupt)?;
        if value.encode().map_err(|_| StoreError::Corrupt)? != bytes {
            return Err(StoreError::Corrupt);
        }
        Ok(value)
    }
}

pub fn validate_row(key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
    retained_scope(key, bytes).map(|_| ())
}

/// Decode a custody row and validate its canonical physical key.
pub fn retained_scope(key: &RowKey, bytes: &[u8]) -> Result<InboxScope, StoreError> {
    if key.family != Family::Maintenance || !key.key.starts_with(PREFIX) {
        return Err(StoreError::UnsupportedFormat);
    }
    let record = InboxScope::decode(bytes)?;
    if record.key().map_err(|_| StoreError::Corrupt)? != *key {
        return Err(StoreError::Corrupt);
    }
    Ok(record)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn source() -> InboxScope {
        InboxScope {
            tenant: "tenant".into(),
            namespace: "orders".into(),
            incarnation: 1,
            entity: None,
            processing_scope: "incoming".into(),
            provider: "jetstream".into(),
            stream: "orders".into(),
            stream_created: "2026-11-23T00:00:00Z".into(),
        }
    }

    #[test]
    fn retained_scope_refuses_valid_bytes_under_a_different_processing_key() {
        let source = source();
        let bytes = source.encode().unwrap();
        assert_eq!(
            retained_scope(&source.key().unwrap(), &bytes),
            Ok(source.clone())
        );
        let other = InboxScope {
            processing_scope: "fork".into(),
            ..source
        };
        assert_eq!(
            retained_scope(&other.key().unwrap(), &bytes),
            Err(StoreError::Corrupt)
        );
    }

    #[test]
    fn fixed_entity_changes_input_binding_without_forking_the_custody_key() {
        let namespace = source();
        let first = InboxScope {
            entity: Some("order-7".into()),
            ..namespace.clone()
        };
        let second = InboxScope {
            entity: Some("order-8".into()),
            ..namespace.clone()
        };
        // Changing the fixed entity must conflict with the original immutable
        // custody record, not allocate a fresh logical processing scope.
        assert_eq!(namespace.key().unwrap(), first.key().unwrap());
        assert_eq!(first.key().unwrap(), second.key().unwrap());
        assert_ne!(
            namespace.input_binding().unwrap(),
            first.input_binding().unwrap()
        );
        assert_ne!(
            first.input_binding().unwrap(),
            second.input_binding().unwrap()
        );
        for record in [namespace, first, second] {
            let bytes = record.encode().unwrap();
            assert_eq!(retained_scope(&record.key().unwrap(), &bytes), Ok(record));
        }
    }

    #[test]
    fn namespace_scope_preserves_the_existing_canonical_encoding() {
        let source = source();
        // An absent fixed entity retains the pre-entity bytes and checksum.
        let json = br#"{"tenant":"tenant","namespace":"orders","incarnation":1,"processing_scope":"incoming","provider":"jetstream","stream":"orders","stream_created":"2026-11-23T00:00:00Z"}"#;
        let mut bytes = json.to_vec();
        let mut hash = Sha256::new();
        hash.update(PREFIX);
        hash.update(json);
        bytes.extend_from_slice(&hash.finalize());
        assert_eq!(source.encode().unwrap(), bytes);
        assert_eq!(retained_scope(&source.key().unwrap(), &bytes), Ok(source));
    }
}

/// Incremental description of immutable source rows in the existing ordered
/// startup scan. Its generation is the retained row count; deletion requires a
/// separately reviewed history scheme. Completeness and authorization still
/// belong to the scan owner.
pub struct InboxScopeInventory {
    hash: Sha256,
    previous: Option<Vec<u8>>,
    count: u64,
    failed: bool,
}

impl Default for InboxScopeInventory {
    fn default() -> Self {
        let mut hash = Sha256::new();
        hash.update(b"lsf-inbox-source-inventory-v1\0");
        Self {
            hash,
            previous: None,
            count: 0,
            failed: false,
        }
    }
}

impl InboxScopeInventory {
    pub(crate) fn read(
        view: &ReadView,
        mut live: impl FnMut() -> Result<(), StoreError>,
    ) -> Result<Option<crate::store_identity::InboxCustodyWatermark>, StoreError> {
        let mut inventory = Self::default();
        let mut after = None;
        loop {
            live()?;
            let page = view.scan_after(
                Family::Maintenance,
                PREFIX,
                after.as_deref(),
                64,
                128 * 1024,
            )?;
            for (key, bytes) in page.rows {
                inventory.observe(&key, &bytes)?;
            }
            let Some(cursor) = page.resume else {
                live()?;
                return inventory.finish();
            };
            after = Some(cursor);
        }
    }

    pub fn observe(&mut self, key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
        if self.failed {
            return Err(StoreError::Corrupt);
        }
        let result = self.observe_inner(key, bytes);
        if result.is_err() {
            self.failed = true;
        }
        result
    }

    fn observe_inner(&mut self, key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
        if key.family != Family::Maintenance || !key.key.starts_with(PREFIX) {
            return Ok(());
        }
        validate_row(key, bytes)?;
        if self
            .previous
            .as_ref()
            .is_some_and(|prior| prior.as_slice() >= key.key.as_slice())
        {
            return Err(StoreError::Corrupt);
        }
        self.count = self
            .count
            .checked_add(1)
            .filter(|count| *count <= 65_536)
            .ok_or(StoreError::Capacity)?;
        for part in [key.key.as_slice(), bytes] {
            self.hash.update((part.len() as u64).to_le_bytes());
            self.hash.update(part);
        }
        self.previous = Some(key.key.clone());
        Ok(())
    }

    pub fn finish(
        self,
    ) -> Result<Option<crate::store_identity::InboxCustodyWatermark>, StoreError> {
        if self.failed {
            return Err(StoreError::Corrupt);
        }
        if self.count == 0 {
            return Ok(None);
        }
        let digest: [u8; 32] = self.hash.finalize().into();
        if digest == [0; 32] {
            return Err(StoreError::Corrupt);
        }
        Ok(Some(crate::store_identity::InboxCustodyWatermark {
            generation: self.count,
            digest,
        }))
    }
}

/// Describe the before and after inventories for exactly one known source row
/// during an independently validated, complete ordered scan. This supplies no
/// approval, exclusion fence, checkpoint write authority, or restore proof.
pub struct InboxScopeAddition {
    key: RowKey,
    bytes: Vec<u8>,
    before: InboxScopeInventory,
    after: InboxScopeInventory,
    seen: bool,
    failed: bool,
}

impl InboxScopeAddition {
    pub fn new(source: &InboxScope) -> Result<Self, StoreError> {
        Ok(Self {
            key: source.key()?,
            bytes: source.encode()?,
            before: InboxScopeInventory::default(),
            after: InboxScopeInventory::default(),
            seen: false,
            failed: false,
        })
    }

    pub fn observe(&mut self, key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
        if self.failed {
            return Err(StoreError::Corrupt);
        }
        let result = (|| {
            self.after.observe(key, bytes)?;
            if key == &self.key {
                if self.seen || bytes != self.bytes {
                    return Err(StoreError::Conflict);
                }
                self.seen = true;
            } else {
                self.before.observe(key, bytes)?;
            }
            Ok(())
        })();
        if result.is_err() {
            self.failed = true;
        }
        result
    }

    pub fn finish(
        self,
        expected_before: Option<crate::store_identity::InboxCustodyWatermark>,
    ) -> Result<crate::store_identity::InboxCustodyWatermark, StoreError> {
        if self.failed {
            return Err(StoreError::Corrupt);
        }
        if !self.seen || self.before.finish()? != expected_before {
            return Err(StoreError::Conflict);
        }
        let after = self.after.finish()?.ok_or(StoreError::Corrupt)?;
        let previous = expected_before.map_or(0, |value| value.generation);
        if after.generation != previous.checked_add(1).ok_or(StoreError::Capacity)? {
            return Err(StoreError::Conflict);
        }
        Ok(after)
    }
}

pub fn census_contribution(
    view: &ReadView,
    key: &RowKey,
    bytes: &[u8],
) -> Result<crate::tenant::TenantCensusContribution, StoreError> {
    validate_row(key, bytes)?;
    let record = InboxScope::decode(bytes)?;
    let tenant = TenantId(record.tenant);
    let namespace = StateNamespaceId(record.namespace);
    let current = crate::namespace::catalog::NamespaceCatalog::read_in(view, &tenant, &namespace)
        .map_err(|_| StoreError::Corrupt)?
        .ok_or(StoreError::Corrupt)?;
    if current.record().version.incarnation < record.incarnation {
        return Err(StoreError::Corrupt);
    }
    Ok(crate::tenant::TenantCensusContribution::Usage {
        tenant,
        usage: crate::tenant::TenantUsage {
            metadata_rows: 1,
            metadata_bytes: crate::tenant::row_charge(key, bytes)?,
            ..Default::default()
        },
    })
}

/// A lower atomic plan only. The installed owner must establish trusted origin,
/// explicit initial-scope approval, older-restore continuity, and a final host
/// acceptance fence before publishing; this type does not establish any of them.
pub struct PreparedInboxScope {
    batch: AtomicBatch,
    existing: bool,
}
impl PreparedInboxScope {
    pub fn prepare(view: &ReadView, record: &InboxScope) -> Result<Self, StoreError> {
        let key = record.key()?;
        let bytes = record.encode()?;
        let tenant = TenantId(record.tenant.clone());
        let namespace = StateNamespaceId(record.namespace.clone());
        crate::tenant::inspect(view, &tenant)?.ok_or(StoreError::UnsupportedFormat)?;
        let mut expectations = crate::recovery::namespace_readiness_expectations(
            view,
            &tenant,
            &namespace,
            record.incarnation,
        )?
        .to_vec();
        let original = view.get_typed_bounded(&key, MAX_BYTES)?;
        if let Some(old) = &original {
            validate_row(&key, old)?;
            if *old != bytes {
                return Err(StoreError::Conflict);
            }
        }
        let existing = original.is_some();
        expectations.push(ExpectedRow {
            key: key.clone(),
            value: original,
        });
        let mut batch = AtomicBatch {
            expectations,
            mutations: Vec::new(),
        };
        if existing {
            crate::tenant::prepare_update(view, &tenant, crate::tenant::TenantDelta::default())?
                .append_read_expectations(&mut batch)?;
        } else {
            let delta = crate::tenant::TenantDelta {
                added: crate::tenant::TenantUsage {
                    metadata_rows: 1,
                    metadata_bytes: crate::tenant::row_charge(&key, &bytes)?,
                    ..Default::default()
                },
                ..Default::default()
            };
            batch.mutations.push(RowMutation {
                key,
                value: Some(bytes),
            });
            crate::tenant::prepare_update(view, &tenant, delta)?.append_to(&mut batch)?;
        }
        Ok(Self { batch, existing })
    }
    #[must_use]
    pub fn existing(&self) -> bool {
        self.existing
    }
    #[must_use]
    pub fn into_batch(self) -> AtomicBatch {
        self.batch
    }
}

/// Capture an already-published exact source for a dependent atomic writer.
/// Missing history is never interpreted as approval to create a new scope.
pub fn require_existing(view: &ReadView, scope: &InboxScope) -> Result<ExpectedRow, StoreError> {
    let plan = PreparedInboxScope::prepare(view, scope)?;
    if !plan.existing {
        return Err(StoreError::Conflict);
    }
    let key = scope.key()?;
    plan.batch
        .expectations
        .into_iter()
        .find(|expected| expected.key == key && expected.value.is_some())
        .ok_or(StoreError::Corrupt)
}
