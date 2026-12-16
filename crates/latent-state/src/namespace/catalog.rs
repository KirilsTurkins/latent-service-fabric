//! Shared-engine persistence/preparation ports. All returned rows/batches are
//! non-authorizing; the namespace/policy owner invokes its final currentness
//! callback inside `EmbeddedStore::apply_fenced` before physical commit. This
//! module never opens a path, creates a second database or holds a policy lock.

use crate::embedded::{
    AtomicBatch, EmbeddedStore, ExpectedRow, Family, ReadView, RowKey, RowMutation, StoreError,
};
use latent_core::{StateNamespaceId, TenantId};

use super::{
    identity, namespace_operation_key, namespace_record_key, namespace_tenant_prefix,
    NamespaceError, NamespaceQuota, NamespaceRecord, NamespaceTransition, NamespaceVersion,
    RECORD_BYTES,
};

const RECEIPT_MAGIC: &[u8] = b"lsf-namespace-operation-v1\0";
const RECEIPT_BYTES: usize = 8192;

/// Host-derived authenticated context. It contains no reusable credentials.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct NamespaceOperationContext {
    pub tenant: TenantId,
    pub actor: String,
    pub operation_id: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum NamespaceMutation {
    Create {
        id: StateNamespaceId,
        state_schema: String,
        quota: NamespaceQuota,
    },
    Transition {
        id: StateNamespaceId,
        expected: NamespaceVersion,
        action: NamespaceTransition,
    },
}

impl NamespaceMutation {
    fn id(&self) -> &StateNamespaceId {
        match self {
            Self::Create { id, .. } | Self::Transition { id, .. } => id,
        }
    }

    /// Exact bounded canonical request bytes. Expected versions survive replay.
    fn canonical(&self) -> Result<Vec<u8>, NamespaceError> {
        let (tag, record) = match self {
            Self::Create {
                id,
                state_schema,
                quota,
            } => (
                1,
                NamespaceRecord::create(
                    TenantId("request".into()),
                    id.clone(),
                    state_schema.clone(),
                    *quota,
                )?,
            ),
            Self::Transition {
                id,
                expected,
                action,
            } => {
                identity(&id.0)?;
                if expected.incarnation == 0 || expected.generation == 0 {
                    return Err(NamespaceError::Invalid);
                }
                let mut bytes = vec![2];
                super::frame(&mut bytes, id.0.as_bytes())?;
                bytes.extend_from_slice(&expected.incarnation.to_le_bytes());
                bytes.extend_from_slice(&expected.generation.to_le_bytes());
                match action {
                    NamespaceTransition::Quiesce => bytes.push(1),
                    NamespaceTransition::Retire => bytes.push(2),
                    NamespaceTransition::Destroy => bytes.push(3),
                    NamespaceTransition::Recreate {
                        state_schema,
                        quota,
                    } => {
                        bytes.push(4);
                        let next = NamespaceRecord::create(
                            TenantId("request".into()),
                            id.clone(),
                            state_schema.clone(),
                            *quota,
                        )?;
                        bytes.extend_from_slice(&next.encode()?);
                    }
                }
                return Ok(bytes);
            }
        };
        let mut bytes = vec![tag];
        bytes.extend_from_slice(&record.encode()?);
        Ok(bytes)
    }

    fn decode_canonical(bytes: &[u8]) -> Result<Self, NamespaceError> {
        let mut cursor = super::Cursor { bytes, offset: 1 };
        let mutation = match bytes.first() {
            Some(1) => {
                let record = NamespaceRecord::decode(cursor.take(bytes.len() - 1)?)?;
                Self::Create {
                    id: record.id,
                    state_schema: record.state_schema,
                    quota: record.quota,
                }
            }
            Some(2) => {
                let id = StateNamespaceId(cursor.text()?);
                let expected = NamespaceVersion {
                    incarnation: cursor.u64()?,
                    generation: cursor.u64()?,
                };
                let action = match cursor.take(1)?[0] {
                    1 => NamespaceTransition::Quiesce,
                    2 => NamespaceTransition::Retire,
                    3 => NamespaceTransition::Destroy,
                    4 => {
                        let record =
                            NamespaceRecord::decode(cursor.take(bytes.len() - cursor.offset)?)?;
                        if record.id != id {
                            return Err(NamespaceError::Corrupt);
                        }
                        NamespaceTransition::Recreate {
                            state_schema: record.state_schema,
                            quota: record.quota,
                        }
                    }
                    _ => return Err(NamespaceError::Corrupt),
                };
                Self::Transition {
                    id,
                    expected,
                    action,
                }
            }
            _ => return Err(NamespaceError::Corrupt),
        };
        if cursor.offset != bytes.len() || mutation.canonical()? != bytes {
            return Err(NamespaceError::Corrupt);
        }
        Ok(mutation)
    }

    fn matches_outcome(&self, record: &NamespaceRecord) -> Result<bool, NamespaceError> {
        Ok(match self {
            Self::Create {
                id,
                state_schema,
                quota,
            } => {
                NamespaceRecord::create(
                    record.tenant.clone(),
                    id.clone(),
                    state_schema.clone(),
                    *quota,
                )? == *record
            }
            Self::Transition {
                id,
                expected,
                action,
            } => {
                let (incarnation, status, configuration) = match action {
                    NamespaceTransition::Quiesce => (
                        Some(expected.incarnation),
                        super::NamespaceStatus::Quiescing,
                        true,
                    ),
                    NamespaceTransition::Retire => (
                        Some(expected.incarnation),
                        super::NamespaceStatus::Retired,
                        true,
                    ),
                    NamespaceTransition::Destroy => (
                        Some(expected.incarnation),
                        super::NamespaceStatus::Tombstone,
                        true,
                    ),
                    NamespaceTransition::Recreate {
                        state_schema,
                        quota,
                    } => (
                        expected.incarnation.checked_add(1),
                        super::NamespaceStatus::Active,
                        record.state_schema == *state_schema && record.quota == *quota,
                    ),
                };
                record.id == *id
                    && Some(record.version.generation) == expected.generation.checked_add(1)
                    && Some(record.version.incarnation) == incarnation
                    && record.status == status
                    && configuration
            }
        })
    }
}

/// Immutable historical outcome, distinct from current inspection permission.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct NamespaceOperationReceipt {
    pub context: NamespaceOperationContext,
    pub record: NamespaceRecord,
    request: Vec<u8>,
}

impl NamespaceOperationReceipt {
    /// The immutable original mutation, including its original generation.
    pub fn mutation(&self) -> Result<NamespaceMutation, NamespaceError> {
        NamespaceMutation::decode_canonical(&self.request)
    }

    /// Opaque receipt identity over the exact persisted bytes, not authority.
    pub fn digest(&self) -> Result<[u8; 32], NamespaceError> {
        use sha2::{Digest, Sha256};
        let mut digest = Sha256::new();
        digest.update(b"lsf-namespace-receipt-v1\0");
        digest.update(self.encode()?);
        Ok(digest.finalize().into())
    }

    fn encode(&self) -> Result<Vec<u8>, NamespaceError> {
        identity(&self.context.actor)?;
        identity(&self.context.operation_id)?;
        let record = self.record.encode()?;
        let mut bytes = RECEIPT_MAGIC.to_vec();
        for value in [
            self.context.tenant.0.as_bytes(),
            self.context.actor.as_bytes(),
            self.context.operation_id.as_bytes(),
            self.request.as_slice(),
            record.as_slice(),
        ] {
            super::frame(&mut bytes, value)?;
        }
        if bytes.len() > RECEIPT_BYTES {
            return Err(NamespaceError::Capacity);
        }
        Ok(bytes)
    }

    fn decode(bytes: &[u8]) -> Result<Self, NamespaceError> {
        if bytes.len() > RECEIPT_BYTES || !bytes.starts_with(RECEIPT_MAGIC) {
            return Err(NamespaceError::Corrupt);
        }
        let mut cursor = super::Cursor {
            bytes,
            offset: RECEIPT_MAGIC.len(),
        };
        let context = NamespaceOperationContext {
            tenant: TenantId(cursor.text()?),
            actor: cursor.text()?,
            operation_id: cursor.text()?,
        };
        let request_bytes = usize::from(cursor.u16()?);
        if request_bytes > RECORD_BYTES + 1024 {
            return Err(NamespaceError::Corrupt);
        }
        let request = cursor.take(request_bytes)?.to_vec();
        let record_bytes = usize::from(cursor.u16()?);
        let record = NamespaceRecord::decode(cursor.take(record_bytes)?)?;
        if cursor.offset != bytes.len() || record.tenant != context.tenant {
            return Err(NamespaceError::Corrupt);
        }
        identity(&context.actor).map_err(|_| NamespaceError::Corrupt)?;
        identity(&context.operation_id).map_err(|_| NamespaceError::Corrupt)?;
        if !NamespaceMutation::decode_canonical(&request)?.matches_outcome(&record)? {
            return Err(NamespaceError::Corrupt);
        }
        Ok(Self {
            context,
            record,
            request,
        })
    }
}

/// Keep the exact expected namespace/receipt rows in the final engine writer.
/// Consumers must not strip these expectations or publish the record separately.
#[derive(Debug)]
pub struct PreparedNamespaceMutation {
    pub batch: AtomicBatch,
    pub receipt: NamespaceOperationReceipt,
    pub replay: bool,
    pub observed: Option<NamespaceRead>,
}

/// A decoded row and its exact bytes from one engine read view. It is data,
/// never an allow decision. Preserve `expectation()` in the actual writer.
#[derive(Debug)]
pub struct NamespaceRead {
    record: NamespaceRecord,
    expected: ExpectedRow,
}

impl NamespaceRead {
    /// Actual owned capacities for a trusted producer moving this native read
    /// beside its prepaid metadata permit. This is descriptive, never authority.
    #[must_use]
    pub fn retained_bytes(&self) -> usize {
        std::mem::size_of::<Self>()
            .saturating_add(self.record.tenant.0.capacity())
            .saturating_add(self.record.id.0.capacity())
            .saturating_add(self.record.state_schema.capacity())
            .saturating_add(self.expected.key.key.capacity())
            .saturating_add(self.expected.value.as_ref().map_or(0, Vec::capacity))
    }

    #[must_use]
    pub fn record(&self) -> &NamespaceRecord {
        &self.record
    }

    #[must_use]
    pub fn expectation(&self) -> ExpectedRow {
        self.expected.clone()
    }
}

/// Descriptive bounded page: callers authorize a tenant before loading, and bind
/// any public cursor to current actor/scope/view policy through the authority port.
#[derive(Debug)]
pub struct NamespacePage {
    pub records: Vec<NamespaceRecord>,
    pub next_after: Option<StateNamespaceId>,
}

pub struct NamespaceCatalog {
    lifecycle: super::lifecycle::NamespaceLifecycleRegistry,
}

impl Default for NamespaceCatalog {
    fn default() -> Self {
        Self::new()
    }
}

impl NamespaceCatalog {
    #[must_use]
    pub fn new() -> Self {
        Self {
            lifecycle: super::lifecycle::NamespaceLifecycleRegistry::new(
                super::lifecycle::NamespaceLifecycleLimits::default(),
            )
            .expect("valid finite defaults"),
        }
    }

    /// The actual resident metadata charge follows the same lifecycle owner
    /// through retained handles/completions, even after this catalog closes.
    pub fn with_retained_capacity(
        native: &latent_core::native_capacity::NativeCapacityOwner,
        original: std::sync::Arc<latent_core::native_capacity::NativeReservation>,
    ) -> Result<Self, NamespaceError> {
        Ok(Self {
            lifecycle: super::lifecycle::NamespaceLifecycleRegistry::with_retained_capacity(
                super::lifecycle::NamespaceLifecycleLimits::default(),
                native,
                original,
            )?,
        })
    }

    #[must_use]
    pub fn uses_native_capacity(
        &self,
        native: &latent_core::native_capacity::NativeCapacityOwner,
    ) -> bool {
        self.lifecycle.uses_native_capacity(native)
    }

    #[must_use]
    pub fn lifecycle(&self) -> &super::lifecycle::NamespaceLifecycleRegistry {
        &self.lifecycle
    }

    /// Register this bounded decoder with the protected owner's startup scan.
    /// Other families require their own decoder; unknown keys/formats fail closed.
    pub fn validate_row(key: &RowKey, bytes: &[u8]) -> Result<(), NamespaceError> {
        Self::row_scope(key, bytes).map(|_| ())
    }

    /// Original ownership from the same bounded namespace, operation-receipt or
    /// history decoder and canonical row key used at startup. This descriptive
    /// association grants no inspection, snapshot, migration or restore access.
    pub fn row_scope(
        key: &RowKey,
        bytes: &[u8],
    ) -> Result<(TenantId, StateNamespaceId, u64), NamespaceError> {
        if key.family != Family::Namespace {
            return Err(NamespaceError::UnsupportedFormat);
        }
        if key.key.starts_with(super::history::HISTORY_PREFIX) {
            super::history::NamespaceHistory::validate_row(key, bytes)?;
        }
        let (expected, scope) = if key.key.starts_with(super::history::HISTORY_PREFIX) {
            let history = super::history::NamespaceHistory::decode(bytes)?;
            let expected = super::history::history_key(
                &history.tenant,
                &history.namespace,
                history.incarnation,
            )?
            .key;
            (
                expected,
                (history.tenant, history.namespace, history.incarnation),
            )
        } else if key.key.starts_with(b"ns-v1\0") {
            let record = NamespaceRecord::decode(bytes)?;
            (
                namespace_record_key(&record.tenant, &record.id)?,
                (record.tenant, record.id, record.version.incarnation),
            )
        } else if key.key.starts_with(b"ns-op-v1\0") {
            let receipt = NamespaceOperationReceipt::decode(bytes)?;
            (
                namespace_operation_key(
                    &receipt.context.tenant,
                    &receipt.context.actor,
                    &receipt.context.operation_id,
                )?,
                (
                    receipt.record.tenant,
                    receipt.record.id,
                    receipt.record.version.incarnation,
                ),
            )
        } else {
            return Err(NamespaceError::UnsupportedFormat);
        };
        if key.key != expected {
            return Err(NamespaceError::Corrupt);
        }
        Ok(scope)
    }

    /// Descriptive startup ownership after the original closed key/codec check.
    pub fn tenant_for_row(key: &RowKey, bytes: &[u8]) -> Result<TenantId, NamespaceError> {
        Self::validate_row(key, bytes)?;
        if key.key.starts_with(super::history::HISTORY_PREFIX) {
            Ok(super::history::NamespaceHistory::decode(bytes)?.tenant)
        } else if key.key.starts_with(b"ns-v1\0") {
            Ok(NamespaceRecord::decode(bytes)?.tenant)
        } else {
            Ok(NamespaceOperationReceipt::decode(bytes)?.context.tenant)
        }
    }

    pub fn inspect(
        &self,
        store: &EmbeddedStore,
        tenant: &TenantId,
        id: &StateNamespaceId,
    ) -> Result<Option<NamespaceRecord>, NamespaceError> {
        let view = store.snapshot().map_err(storage)?;
        Ok(Self::read_in(&view, tenant, id)?.map(|read| read.record))
    }

    /// Read namespace metadata in the same view used for state/OCC inputs.
    /// A transaction must keep the returned expectation beside every state,
    /// outbox and outcome mutation in its single `AtomicBatch`.
    pub fn read_in(
        view: &ReadView,
        tenant: &TenantId,
        id: &StateNamespaceId,
    ) -> Result<Option<NamespaceRead>, NamespaceError> {
        let key = RowKey {
            family: Family::Namespace,
            key: namespace_record_key(tenant, id)?,
        };
        view.get(&key)
            .map_err(storage)?
            .map(|bytes| {
                let record = decode_scoped(&bytes, tenant, id)?;
                Ok(NamespaceRead {
                    record,
                    expected: ExpectedRow {
                        key,
                        value: Some(bytes),
                    },
                })
            })
            .transpose()
    }

    pub fn outcome(
        &self,
        store: &EmbeddedStore,
        context: &NamespaceOperationContext,
    ) -> Result<Option<NamespaceOperationReceipt>, NamespaceError> {
        Self::outcome_in(&store.snapshot().map_err(storage)?, context)
    }

    /// Read the original actor-scoped receipt from the same native view as the
    /// currently authorized namespace metadata. No lookup ID grants access.
    pub fn outcome_in(
        view: &ReadView,
        context: &NamespaceOperationContext,
    ) -> Result<Option<NamespaceOperationReceipt>, NamespaceError> {
        let key = RowKey {
            family: Family::Namespace,
            key: namespace_operation_key(&context.tenant, &context.actor, &context.operation_id)?,
        };
        let bytes = view.get(&key).map_err(storage)?;
        let receipt = bytes
            .map(|bytes| NamespaceOperationReceipt::decode(&bytes))
            .transpose()?;
        if receipt
            .as_ref()
            .is_some_and(|receipt| receipt.context != *context)
        {
            return Err(NamespaceError::Corrupt);
        }
        Ok(receipt)
    }

    fn mutation_batch(
        namespace_key: RowKey,
        operation_key: RowKey,
        previous: Option<Vec<u8>>,
        receipt: &NamespaceOperationReceipt,
    ) -> Result<AtomicBatch, NamespaceError> {
        let encoded_record = receipt.record.encode()?;
        let encoded_receipt = receipt.encode()?;
        Ok(AtomicBatch {
            expectations: vec![
                ExpectedRow {
                    key: namespace_key.clone(),
                    value: previous,
                },
                ExpectedRow {
                    key: operation_key.clone(),
                    value: None,
                },
            ],
            mutations: vec![
                RowMutation {
                    key: namespace_key,
                    value: Some(encoded_record),
                },
                RowMutation {
                    key: operation_key,
                    value: Some(encoded_receipt),
                },
            ],
        })
    }

    /// Preparation can perform bounded reads. Authorization/cancellation and
    /// active owner checks must be repeated in the store's actual commit callback.
    pub fn prepare(
        &self,
        store: &EmbeddedStore,
        context: NamespaceOperationContext,
        mutation: &NamespaceMutation,
        active_commits: u64,
    ) -> Result<PreparedNamespaceMutation, NamespaceError> {
        let namespace_key = RowKey {
            family: Family::Namespace,
            key: namespace_record_key(&context.tenant, mutation.id())?,
        };
        let operation_key = RowKey {
            family: Family::Namespace,
            key: namespace_operation_key(&context.tenant, &context.actor, &context.operation_id)?,
        };
        let request = mutation.canonical()?;
        let view = store.snapshot().map_err(storage)?;
        if let Some(bytes) = view.get(&operation_key).map_err(storage)? {
            let receipt = NamespaceOperationReceipt::decode(&bytes)?;
            if receipt.context != context || receipt.request != request {
                return Err(NamespaceError::Conflict);
            }
            return Ok(PreparedNamespaceMutation {
                batch: AtomicBatch::default(),
                receipt,
                replay: true,
                observed: Self::read_in(&view, &context.tenant, mutation.id())?,
            });
        }
        let previous = view.get(&namespace_key).map_err(storage)?;
        let observed = Self::read_in(&view, &context.tenant, mutation.id())?;
        let mut migration_history = None;
        let record = match mutation {
            NamespaceMutation::Create {
                id,
                state_schema,
                quota,
            } => {
                if previous.is_some() {
                    return Err(NamespaceError::Conflict);
                }
                NamespaceRecord::create(
                    context.tenant.clone(),
                    id.clone(),
                    state_schema.clone(),
                    *quota,
                )?
            }
            NamespaceMutation::Transition {
                id,
                expected,
                action,
            } => {
                let record = decode_scoped(
                    previous.as_deref().ok_or(NamespaceError::Conflict)?,
                    &context.tenant,
                    id,
                )?;
                crate::recovery::migration::require_no_incomplete(&view, &record)
                    .map_err(storage)?;
                let (_, value) =
                    super::history::NamespaceHistory::capture(&view, &record).map_err(storage)?;
                migration_history = Some(ExpectedRow {
                    key: super::history::history_key(
                        &record.tenant,
                        &record.id,
                        record.version.incarnation,
                    )?,
                    value,
                });
                record.transition(*expected, action, active_commits)?
            }
        };
        let receipt = NamespaceOperationReceipt {
            context,
            record,
            request,
        };
        let mut batch = Self::mutation_batch(namespace_key, operation_key, previous, &receipt)?;
        batch.expectations.extend(migration_history);
        crate::tenant::prepare_metadata_update(&view, &receipt.context.tenant, &batch)
            .and_then(|accounting| accounting.append_to(&mut batch))
            .map_err(storage)?;
        Ok(PreparedNamespaceMutation {
            batch,
            receipt,
            replay: false,
            observed,
        })
    }

    /// Internal scoped enumeration, not authorization or an external cursor.
    /// Fetch exactly one bounded tenant prefix; never compute global counts.
    pub fn page(
        &self,
        store: &EmbeddedStore,
        tenant: &TenantId,
        after: Option<&StateNamespaceId>,
        limit: usize,
    ) -> Result<NamespacePage, NamespaceError> {
        let view = store.snapshot().map_err(storage)?;
        Self::page_in(&view, tenant, after, limit)
    }

    /// An owned caller-scoped page resource retains this exact `ReadView` for
    /// every pull. The external authority binds its cursor before invoking us.
    pub fn page_in(
        view: &ReadView,
        tenant: &TenantId,
        after: Option<&StateNamespaceId>,
        limit: usize,
    ) -> Result<NamespacePage, NamespaceError> {
        if limit == 0 || limit > 128 {
            return Err(NamespaceError::Capacity);
        }
        let after_key = after
            .map(|id| namespace_record_key(tenant, id))
            .transpose()?;
        let page = view
            .scan_after(
                Family::Namespace,
                &namespace_tenant_prefix(tenant)?,
                after_key.as_deref(),
                limit,
                1024 * 1024,
            )
            .map_err(storage)?;
        let mut records = Vec::new();
        for (key, bytes) in page.rows {
            let record = NamespaceRecord::decode(&bytes)?;
            if record.tenant != *tenant || namespace_record_key(tenant, &record.id)? != key.key {
                return Err(NamespaceError::Corrupt);
            }
            records.push(record);
        }
        let next_after = page
            .resume
            .and_then(|_| records.last().map(|record| record.id.clone()));
        Ok(NamespacePage {
            records,
            next_after,
        })
    }
}

fn decode_scoped(
    bytes: &[u8],
    tenant: &TenantId,
    id: &StateNamespaceId,
) -> Result<NamespaceRecord, NamespaceError> {
    let record = NamespaceRecord::decode(bytes)?;
    if record.tenant != *tenant || record.id != *id {
        return Err(NamespaceError::Corrupt);
    }
    Ok(record)
}

fn storage(error: StoreError) -> NamespaceError {
    match error {
        StoreError::Invalid => NamespaceError::Invalid,
        StoreError::Capacity => NamespaceError::Capacity,
        StoreError::Conflict => NamespaceError::Conflict,
        StoreError::CommitUncertain => NamespaceError::RecoveryRequired,
        StoreError::Corrupt | StoreError::UnsupportedFormat => NamespaceError::Corrupt,
        StoreError::Unavailable | StoreError::SnapshotExpired => NamespaceError::Unavailable,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::embedded::StoreLimits;
    use std::fs::OpenOptions;
    use std::sync::Arc;

    fn context(operation_id: &str) -> NamespaceOperationContext {
        NamespaceOperationContext {
            tenant: TenantId("a".into()),
            actor: "alice".into(),
            operation_id: operation_id.into(),
        }
    }
    fn create(id: &str) -> NamespaceMutation {
        NamespaceMutation::Create {
            id: StateNamespaceId(id.into()),
            state_schema: format!("sha256:{}", "1".repeat(64)),
            quota: NamespaceQuota::default(),
        }
    }
    fn open(path: &std::path::Path) -> Arc<EmbeddedStore> {
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(path)
            .unwrap();
        Arc::new(EmbeddedStore::open_file(file, StoreLimits::default()).unwrap())
    }

    #[test]
    fn actual_engine_namespace_and_receipt_commit_atomically_and_recover_after_reopen() {
        let temporary = tempfile::tempdir().unwrap();
        let path = temporary.path().join("namespace.redb");
        let store = open(&path);
        let catalog = NamespaceCatalog::new();
        let prepared = catalog
            .prepare(&store, context("create"), &create("opaque"), 0)
            .unwrap();
        let receipt = prepared.receipt.clone();
        // Trusted fixture persists data only; this is not production authorization.
        store.apply(prepared.batch).unwrap();
        assert_eq!(
            catalog
                .inspect(
                    &store,
                    &TenantId("a".into()),
                    &StateNamespaceId("opaque".into())
                )
                .unwrap(),
            Some(receipt.record.clone())
        );
        drop(catalog);
        drop(store);
        let store = open(&path);
        let catalog = NamespaceCatalog::new();
        assert_eq!(
            catalog.outcome(&store, &context("create")).unwrap(),
            Some(receipt)
        );
        assert!(
            catalog
                .prepare(&store, context("create"), &create("opaque"), 0)
                .unwrap()
                .replay
        );
        assert!(catalog
            .inspect(
                &store,
                &TenantId("b".into()),
                &StateNamespaceId("opaque".into())
            )
            .unwrap()
            .is_none());
    }

    #[test]
    fn concurrent_lifecycle_candidates_have_one_cas_winner_and_changed_operation_is_rejected() {
        let temporary = tempfile::tempdir().unwrap();
        let store = open(&temporary.path().join("namespace.redb"));
        let catalog = NamespaceCatalog::new();
        let first = catalog
            .prepare(&store, context("create"), &create("opaque"), 0)
            .unwrap();
        let original = first.receipt.record;
        store.apply(first.batch).unwrap();
        let mutation = NamespaceMutation::Transition {
            id: original.id,
            expected: original.version,
            action: NamespaceTransition::Quiesce,
        };
        let left = catalog
            .prepare(&store, context("left"), &mutation, 0)
            .unwrap();
        let right = catalog
            .prepare(&store, context("right"), &mutation, 0)
            .unwrap();
        store.apply(left.batch).unwrap();
        assert_eq!(store.apply(right.batch), Err(StoreError::Conflict));
        assert!(catalog
            .outcome(&store, &context("right"))
            .unwrap()
            .is_none());
        assert!(
            catalog
                .prepare(&store, context("left"), &mutation, 0)
                .unwrap()
                .replay
        );
        assert!(matches!(
            catalog.prepare(&store, context("left"), &create("other"), 0),
            Err(NamespaceError::Conflict)
        ));
    }

    #[test]
    fn scoped_enumeration_is_bounded_and_does_not_include_operation_receipts() {
        let temporary = tempfile::tempdir().unwrap();
        let store = open(&temporary.path().join("namespace.redb"));
        let catalog = NamespaceCatalog::new();
        for id in ["aa", "bb", "cc"] {
            store
                .apply(
                    catalog
                        .prepare(&store, context(id), &create(id), 0)
                        .unwrap()
                        .batch,
                )
                .unwrap();
        }
        let first = catalog
            .page(&store, &TenantId("a".into()), None, 2)
            .unwrap();
        assert_eq!(first.records.len(), 2);
        let next = catalog
            .page(&store, &TenantId("a".into()), first.next_after.as_ref(), 2)
            .unwrap();
        assert_eq!(next.records.len(), 1);
        assert!(catalog
            .page(&store, &TenantId("b".into()), None, 2)
            .unwrap()
            .records
            .is_empty());
        assert!(matches!(
            catalog.page(&store, &TenantId("a".into()), None, 129),
            Err(NamespaceError::Capacity)
        ));
    }

    #[test]
    fn coherent_pages_cross_engine_limit_and_mixed_length_keys_without_omission() {
        let temporary = tempfile::tempdir().unwrap();
        let store = open(&temporary.path().join("namespace.redb"));
        let catalog = NamespaceCatalog::new();
        let mut batch = AtomicBatch::default();
        for index in 0..260 {
            let id = format!("{}-{index}", "n".repeat(index % 5 + 1));
            let prepared = catalog
                .prepare(&store, context(&id), &create(&id), 0)
                .unwrap();
            batch.expectations.extend(prepared.batch.expectations);
            batch.mutations.extend(prepared.batch.mutations);
            if batch.mutations.len() == 128 || index == 259 {
                store.apply(std::mem::take(&mut batch)).unwrap();
            }
        }
        let view = store.snapshot().unwrap();
        store
            .apply(
                catalog
                    .prepare(&store, context("new"), &create("new"), 0)
                    .unwrap()
                    .batch,
            )
            .unwrap();
        let mut cursor = None;
        let mut found = std::collections::BTreeSet::new();
        loop {
            let page = NamespaceCatalog::page_in(&view, &TenantId("a".into()), cursor.as_ref(), 7)
                .unwrap();
            assert!(page.records.len() <= 7);
            for record in page.records {
                assert!(found.insert(record.id));
            }
            cursor = page.next_after;
            if cursor.is_none() {
                break;
            }
        }
        assert_eq!(found.len(), 260);
        assert!(!found.contains(&StateNamespaceId("new".into())));
    }

    #[test]
    fn startup_decoder_rejects_wrong_scope_unknown_keys_and_malformed_historical_requests() {
        let temporary = tempfile::tempdir().unwrap();
        let store = open(&temporary.path().join("namespace.redb"));
        let catalog = NamespaceCatalog::new();
        let prepared = catalog
            .prepare(&store, context("create"), &create("orders"), 0)
            .unwrap();
        for mutation in &prepared.batch.mutations {
            let bytes = mutation.value.as_deref().unwrap();
            NamespaceCatalog::validate_row(&mutation.key, bytes).unwrap();
            let mut wrong_key = mutation.key.clone();
            wrong_key.key.push(0);
            assert_eq!(
                NamespaceCatalog::validate_row(&wrong_key, bytes),
                Err(NamespaceError::Corrupt)
            );
            wrong_key.family = Family::State;
            assert_eq!(
                NamespaceCatalog::validate_row(&wrong_key, bytes),
                Err(NamespaceError::UnsupportedFormat)
            );
            assert!(
                NamespaceCatalog::validate_row(&mutation.key, &bytes[..bytes.len() - 1]).is_err()
            );
        }
        let key = RowKey {
            family: Family::Namespace,
            key: namespace_operation_key(&TenantId("a".into()), "alice", "create").unwrap(),
        };
        let mut malformed = prepared.receipt.clone();
        malformed.request = vec![2];
        assert!(NamespaceCatalog::validate_row(&key, &malformed.encode().unwrap()).is_err());
        malformed = prepared.receipt;
        malformed.record.version.generation += 1;
        assert_eq!(
            NamespaceCatalog::validate_row(&key, &malformed.encode().unwrap()),
            Err(NamespaceError::Corrupt)
        );
        let unknown = RowKey {
            family: Family::Namespace,
            key: b"ns-v99\0".to_vec(),
        };
        assert_eq!(
            NamespaceCatalog::validate_row(&unknown, &[]),
            Err(NamespaceError::UnsupportedFormat)
        );
    }
}
