//! Host-internal atomic record storage. This is neither a guest API nor a
//! multi-backend abstraction. A caller supplies an already protected descriptor.
use latent_core::measurement::{Sample, Stage};
use redb::{
    Database, Durability, ReadOnlyTable, ReadableDatabase, ReadableTable, ReadableTableMetadata,
    StorageError, TableDefinition,
};
use std::{
    collections::BTreeSet,
    fs::File,
    io::ErrorKind,
    sync::{
        atomic::{AtomicBool, AtomicUsize, Ordering},
        Arc, Mutex, RwLock, RwLockReadGuard, TryLockError,
    },
    time::{Duration, Instant},
};

/// Logical records-v1 snapshot identity. Startup metadata is independently
/// upgraded through the bounded v1-to-v2 transition without changing these rows.
pub const STORE_FORMAT: &str = "latent.transaction-store.v1";
const META: TableDefinition<&str, &[u8]> = TableDefinition::new("format");
const ROWS: TableDefinition<&[u8], &[u8]> = TableDefinition::new("records-v1");
static NEXT_VIEW_ID: AtomicUsize = AtomicUsize::new(1);

fn next_view_identity() -> Result<usize, StoreError> {
    NEXT_VIEW_ID
        .fetch_update(Ordering::AcqRel, Ordering::Acquire, |value| {
            value.checked_add(1)
        })
        .map_err(|_| StoreError::Capacity)
}

mod bounded_file;
pub use bounded_file::{StoreFileActivity, StoreFileCapacity, StoreFileStatus};
mod charge;
use charge::Charge;
pub(crate) use charge::LogicalObserver;
pub use charge::StoreLogicalCapacity;
mod compaction;
mod format;
mod range;
pub use compaction::{CompactionLimits, CompactionReport, CompactionStop};
pub(crate) use range::StateRows;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StoreError {
    Invalid,
    Capacity,
    Conflict,
    Corrupt,
    UnsupportedFormat,
    Unavailable,
    CommitUncertain,
    SnapshotExpired,
}

/// A final host acceptance failure is a proven pre-commit failure, separate
/// from an engine failure or an uncertain durable completion.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FencedStoreError<E> {
    Store(StoreError),
    Fence(E),
}

impl<E> From<StoreError> for FencedStoreError<E> {
    fn from(error: StoreError) -> Self {
        Self::Store(error)
    }
}

#[derive(Debug, Clone, Copy)]
pub struct StoreLimits {
    pub cache_bytes: usize,
    pub maximum_rows: usize,
    pub maximum_logical_bytes: usize,
    pub maximum_key_bytes: usize,
    pub maximum_value_bytes: usize,
    pub maximum_batch_rows: usize,
    pub maximum_read_views: usize,
    pub maximum_view_age: Duration,
}
impl Default for StoreLimits {
    fn default() -> Self {
        Self {
            cache_bytes: 8 * 1024 * 1024,
            maximum_rows: 16_384,
            maximum_logical_bytes: 32 * 1024 * 1024,
            maximum_key_bytes: 1024,
            maximum_value_bytes: 1024 * 1024,
            maximum_batch_rows: 256,
            maximum_read_views: 8,
            maximum_view_age: Duration::from_secs(30),
        }
    }
}
impl StoreLimits {
    pub(crate) fn validate(self) -> Result<Self, StoreError> {
        if self.cache_bytes < 1024 * 1024
            || self.cache_bytes > 64 * 1024 * 1024
            || self.maximum_rows == 0
            || self.maximum_rows > 65_536
            || self.maximum_logical_bytes == 0
            || self.maximum_logical_bytes > 128 * 1024 * 1024
            || self.maximum_key_bytes == 0
            || self.maximum_key_bytes > 4096
            || self.maximum_value_bytes == 0
            || self.maximum_value_bytes > 4 * 1024 * 1024
            || self.maximum_batch_rows == 0
            || self.maximum_batch_rows > 1024
            || self.maximum_read_views == 0
            || self.maximum_read_views > 32
            || self.maximum_view_age.is_zero()
            || self.maximum_view_age > Duration::from_mins(1)
        {
            return Err(StoreError::Invalid);
        }
        Ok(self)
    }
}

/// Fixed families share one engine transaction. The first byte is a closed tag,
/// never an application-selected engine table name or filesystem path.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
#[repr(u8)]
pub enum Family {
    Namespace = 1,
    State = 2,
    Tombstone = 3,
    Command = 4,
    Result = 5,
    Outbox = 6,
    Attempt = 7,
    Inbox = 8,
    PayloadReference = 9,
    Maintenance = 10,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RowKey {
    pub family: Family,
    pub key: Vec<u8>,
}
impl RowKey {
    fn encoded(&self, limits: StoreLimits) -> Result<Vec<u8>, StoreError> {
        let mut out = Vec::new();
        self.encode_into(limits, &mut out)?;
        Ok(out)
    }

    fn encode_into(&self, limits: StoreLimits, out: &mut Vec<u8>) -> Result<(), StoreError> {
        if self.key.is_empty() || self.key.len() > limits.maximum_key_bytes {
            return Err(StoreError::Invalid);
        }
        out.clear();
        out.reserve_exact(self.key.len() + 1);
        out.push(self.family as u8);
        out.extend_from_slice(&self.key);
        Ok(())
    }
}
#[derive(Debug, Clone)]
pub struct ExpectedRow {
    pub key: RowKey,
    pub value: Option<Vec<u8>>,
}
#[derive(Debug, Clone)]
pub struct RowMutation {
    pub key: RowKey,
    pub value: Option<Vec<u8>>,
}
#[derive(Debug, Clone, Default)]
pub struct AtomicBatch {
    pub expectations: Vec<ExpectedRow>,
    pub mutations: Vec<RowMutation>,
}

pub struct EmbeddedStore {
    db: RwLock<Database>,
    charge: Arc<charge::WriterCharge>,
    file_status: Option<StoreFileStatus>,
    limits: StoreLimits,
    views: Arc<AtomicUsize>,
    reclamation: AtomicBool,
}
/// Opaque process-local engine identity. It grants no read or mutation access.
#[derive(Clone)]
pub struct StoreBinding(Arc<AtomicUsize>);

/// Process-local change marker for aggregate outbox statistics. Never
/// authorizes access or identifies a durable transaction or read view.
pub struct OutboxObservation {
    owner: StoreBinding,
    changes: u64,
}

impl PartialEq for OutboxObservation {
    fn eq(&self, other: &Self) -> bool {
        self.changes == other.changes && Arc::ptr_eq(&self.owner.0, &other.owner.0)
    }
}
impl Eq for OutboxObservation {}

impl EmbeddedStore {
    /// Observe the protected backing file's growth allowance on its existing
    /// I/O owner without opening another descriptor or reserving another view.
    pub fn file_capacity(&self) -> Result<StoreFileCapacity, StoreError> {
        self.file_status
            .as_ref()
            .ok_or(StoreError::UnsupportedFormat)?
            .capacity()
    }

    #[must_use]
    pub fn binding(&self) -> StoreBinding {
        StoreBinding(Arc::clone(&self.views))
    }

    #[must_use]
    pub fn is_bound_to(&self, binding: &StoreBinding) -> bool {
        Arc::ptr_eq(&self.views, &binding.0)
    }
    /// Compare before and after opening a view to check that no outbox
    /// mutation crossed the read boundary. The writer holds this lock from
    /// before the first change until the committed charge is published.
    /// No marker is available during a write, reclamation or quarantine.
    #[must_use]
    pub fn outbox_observation(&self) -> Option<OutboxObservation> {
        let charge = self.charge.committed.try_lock().ok()?;
        if self.requires_reopen() || self.reclamation.load(Ordering::SeqCst) {
            return None;
        }
        Some(OutboxObservation {
            owner: self.binding(),
            changes: charge.outbox_changes()?,
        })
    }

    pub(crate) fn limits(&self) -> StoreLimits {
        self.limits
    }
    /// A failed backing operation or uncertain commit has quarantined this
    /// handle. Owners must still propagate that failure to the physical store.
    #[must_use]
    pub fn requires_reopen(&self) -> bool {
        self.charge.quarantined.load(Ordering::Acquire)
    }

    fn staging_write_error(&self, error: StorageError) -> StoreError {
        match error {
            StorageError::Io(error)
                if matches!(
                    error.kind(),
                    ErrorKind::StorageFull | ErrorKind::QuotaExceeded
                ) =>
            {
                // A failed backend write/resize poisons redb's open handle even
                // though this request never reached its acceptance fence.
                self.charge.quarantined.store(true, Ordering::Release);
                StoreError::Capacity
            }
            _ => StoreError::Unavailable,
        }
    }

    /// Must run on the node's bounded physical I/O owner. Never truncate or reset
    /// an existing file on any error. redb owns the descriptor and exclusive lock.
    pub fn open_file(file: File, limits: StoreLimits) -> Result<Self, StoreError> {
        let limits = limits.validate()?;
        let was_empty = file.metadata().map_err(|_| StoreError::Unavailable)?.len() == 0;
        let mut builder = Database::builder();
        builder.set_cache_size(limits.cache_bytes);
        let db = builder
            .create_with_backend(redb::backends::FileBackend::new(file))
            .map_err(|_| StoreError::Corrupt)?;
        Self::open_database(db, limits, was_empty, None)
    }

    /// The production owner additionally caps every physical growth/write.
    /// Upstream `FileBackend` still owns descriptor locking and native I/O.
    pub fn open_bounded_file(
        file: File,
        limits: StoreLimits,
        maximum_file_bytes: u64,
    ) -> Result<(Self, StoreFileStatus), StoreError> {
        let limits = limits.validate()?;
        let was_empty = file.metadata().map_err(|_| StoreError::Unavailable)?.len() == 0;
        let (backend, status) = bounded_file::BoundedFile::new(file, maximum_file_bytes)?;
        let mut builder = Database::builder();
        builder.set_cache_size(limits.cache_bytes);
        let db = builder
            .create_with_backend(backend)
            .map_err(|_| StoreError::Corrupt)?;
        Ok((
            Self::open_database(db, limits, was_empty, Some(status.clone()))?,
            status,
        ))
    }

    fn open_database(
        db: Database,
        limits: StoreLimits,
        was_empty: bool,
        file_status: Option<StoreFileStatus>,
    ) -> Result<Self, StoreError> {
        Self::open_database_with_status_and_checkpoint(db, limits, was_empty, file_status, |_| {})
    }

    #[cfg(test)]
    fn open_database_with_checkpoint(
        db: Database,
        limits: StoreLimits,
        was_empty: bool,
        checkpoint: impl FnMut(format::Checkpoint),
    ) -> Result<Self, StoreError> {
        Self::open_database_with_status_and_checkpoint(db, limits, was_empty, None, checkpoint)
    }

    fn open_database_with_status_and_checkpoint(
        db: Database,
        limits: StoreLimits,
        was_empty: bool,
        file_status: Option<StoreFileStatus>,
        mut checkpoint: impl FnMut(format::Checkpoint),
    ) -> Result<Self, StoreError> {
        if was_empty {
            checkpoint(format::Checkpoint::NewEngineOpened);
            format::initialize(&db)?;
            checkpoint(format::Checkpoint::InitialSchemaDurable);
        }
        // Validate legacy row limits and reservation coverage before the
        // metadata-only promotion. The scan also seeds the writer's quota.
        let charge = Self::verify_initial_database(&db, limits)?;
        format::upgrade(&db, &mut checkpoint)?;
        if format::inspect(&db)? != format::State::Current {
            return Err(StoreError::UnsupportedFormat);
        }
        Ok(Self {
            db: RwLock::new(db),
            charge: Arc::new(charge::WriterCharge {
                committed: Mutex::new(charge),
                quarantined: AtomicBool::new(false),
            }),
            file_status,
            limits,
            views: Arc::new(AtomicUsize::new(0)),
            reclamation: AtomicBool::new(false),
        })
    }

    fn verify_initial_database(
        database: &Database,
        limits: StoreLimits,
    ) -> Result<Charge, StoreError> {
        format::inspect(database)?;
        let tx = database.begin_read().map_err(|_| StoreError::Unavailable)?;
        let table = tx.open_table(ROWS).map_err(|_| StoreError::Corrupt)?;
        let charge = Charge::scan(limits, &table, || Ok(()))?;
        drop(table);
        drop(tx);
        // Validate the selected 4096-byte page profile through the public
        // engine API, rather than assuming an imported file's private layout.
        let check = database
            .begin_write()
            .map_err(|_| StoreError::Unavailable)?;
        let page_size = check.stats().map_err(|_| StoreError::Corrupt)?.page_size();
        check.abort().map_err(|_| StoreError::Unavailable)?;
        if page_size != 4096 {
            return Err(StoreError::UnsupportedFormat);
        }
        Ok(charge)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(crate) fn check_retained(
        file: &File,
        limits: StoreLimits,
        check_live: impl FnMut() -> Result<(), StoreError>,
        validate: impl FnOnce(&ReadView) -> Result<(), StoreError>,
    ) -> Result<(), StoreError> {
        use std::os::fd::AsRawFd;

        let mut builder = Database::builder();
        builder.set_cache_size(limits.cache_bytes);
        // Open the already verified inode's descriptor as a read-only engine.
        // Creating a normal database handle could repair or promote the file.
        let db = builder
            .open_read_only(format!("/proc/self/fd/{}", file.as_raw_fd()))
            .map_err(|_| StoreError::Unavailable)?;
        format::inspect(&db)?;
        let tx = db.begin_read().map_err(|_| StoreError::Unavailable)?;
        let rows = tx.open_table(ROWS).map_err(|_| StoreError::Corrupt)?;
        Charge::scan(limits, &rows, check_live)?;
        let identity = next_view_identity()?;
        validate(&ReadView {
            rows: Some(rows),
            limits,
            views: Arc::new(AtomicUsize::new(1)),
            opened: Instant::now(),
            identity,
        })
    }
    pub fn snapshot(&self) -> Result<ReadView, StoreError> {
        if self.charge.quarantined.load(Ordering::Acquire) {
            return Err(StoreError::Unavailable);
        }
        if self.reclamation.load(Ordering::SeqCst) {
            return Err(StoreError::Capacity);
        }
        let identity = next_view_identity()?;
        self.views
            .fetch_update(Ordering::SeqCst, Ordering::SeqCst, |v| {
                (v < self.limits.maximum_read_views).then_some(v + 1)
            })
            .map_err(|_| StoreError::Capacity)?;
        // Admission can race with the short exclusive reclamation gate. Count
        // the prospective native view first, then refuse before opening it if
        // the gate won. Reclamation observes this same retained-owner count.
        if self.reclamation.load(Ordering::SeqCst) {
            self.views.fetch_sub(1, Ordering::AcqRel);
            return Err(StoreError::Capacity);
        }
        let opened = self
            .database()
            .and_then(|database| database.begin_read().map_err(|_| StoreError::Unavailable))
            .and_then(|tx| tx.open_table(ROWS).map_err(|_| StoreError::Corrupt));
        match opened {
            Ok(rows) => Ok(ReadView {
                rows: Some(rows),
                limits: self.limits,
                views: Arc::clone(&self.views),
                opened: Instant::now(),
                identity,
            }),
            Err(error) => {
                self.views.fetch_sub(1, Ordering::AcqRel);
                Err(error)
            }
        }
    }
    /// Checks and every family mutation commit together. Pre-commit failures
    /// abort; a commit I/O error is uncertain and requires original-key recovery.
    pub fn apply(&self, batch: AtomicBatch) -> Result<(), StoreError> {
        self.apply_with_checkpoint(batch, |_| {})
    }

    /// Recheck short host policy/publication/lifecycle/cancellation fences at
    /// the actual writer boundary, after all OCC, row and quota checks and
    /// staging, immediately before irreversible commit I/O. The callback must
    /// perform no I/O, guest work or waiting; it consumes the host's once-only
    /// commit acceptance. No policy lock is held over the engine flush.
    pub fn apply_fenced<E>(
        &self,
        batch: AtomicBatch,
        accept: impl FnOnce() -> Result<(), E>,
    ) -> Result<(), FencedStoreError<E>> {
        self.apply_inner(batch, None, accept, |_| {})
    }

    pub(crate) fn apply_global_control_fenced<E>(
        &self,
        batch: AtomicBatch,
        action: crate::tenant::GlobalControlAction,
        accept: impl FnOnce() -> Result<(), E>,
    ) -> Result<(), FencedStoreError<E>> {
        self.apply_inner(batch, Some(action), accept, |_| {})
    }

    /// Destructive maintenance uses the original native view owner. No read
    /// transaction may remain alive or be admitted through the actual durable
    /// writer fence. The caller drops its bounded planning view first; exact
    /// row expectations still protect that plan. Expired views count until
    /// their native transaction is physically destroyed. This never waits,
    /// cancels readers, refunds their permits or infers retirement from time.
    pub fn apply_reclamation_fenced<E>(
        &self,
        batch: AtomicBatch,
        accept: impl FnOnce() -> Result<(), E>,
    ) -> Result<(), FencedStoreError<E>> {
        if self
            .reclamation
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_err()
        {
            return Err(FencedStoreError::Store(StoreError::Capacity));
        }
        let _gate = ReclamationGate(&self.reclamation);
        if self.views.load(Ordering::SeqCst) != 0 {
            return Err(FencedStoreError::Store(StoreError::Capacity));
        }
        self.apply_fenced(batch, accept)
    }

    fn apply_with_checkpoint(
        &self,
        batch: AtomicBatch,
        checkpoint: impl FnMut(bool),
    ) -> Result<(), StoreError> {
        match self.apply_inner(
            batch,
            None,
            || Ok::<(), std::convert::Infallible>(()),
            checkpoint,
        ) {
            Ok(()) => Ok(()),
            Err(FencedStoreError::Store(error)) => Err(error),
            Err(FencedStoreError::Fence(never)) => match never {},
        }
    }

    fn apply_inner<E>(
        &self,
        mut batch: AtomicBatch,
        control: Option<crate::tenant::GlobalControlAction>,
        accept: impl FnOnce() -> Result<(), E>,
        mut checkpoint: impl FnMut(bool),
    ) -> Result<(), FencedStoreError<E>> {
        if self.charge.quarantined.load(Ordering::Acquire) {
            return Err(FencedStoreError::Store(StoreError::Unavailable));
        }
        let sample = Sample::current();
        let verifying = sample.span(Stage::StoreVerify);
        self.validate_batch(&mut batch)?;
        drop(verifying);
        let writer = sample.span(Stage::StoreWriter);
        let database = self.database()?;
        let mut tx = database
            .begin_write()
            .map_err(|_| StoreError::Unavailable)?;
        // A successor may acquire the engine writer as commit returns. It must
        // wait for that commit's charge to be published before checking quota.
        let mut charge = self
            .charge
            .committed
            .lock()
            .map_err(|_| StoreError::Unavailable)?;
        if self.requires_reopen() {
            return Err(FencedStoreError::Store(StoreError::Unavailable));
        }
        drop(writer);
        let applying = sample.span(Stage::StoreApply);
        tx.set_durability(Durability::Immediate)
            .map_err(|_| StoreError::Unavailable)?;
        let next_charge;
        {
            let mut table = tx.open_table(ROWS).map_err(|_| StoreError::Corrupt)?;
            let mut key = Vec::new();
            for check in batch.expectations {
                check.key.encode_into(self.limits, &mut key)?;
                let actual = table.get(key.as_slice()).map_err(|_| StoreError::Corrupt)?;
                if actual.as_ref().map(redb::AccessGuard::value) != check.value.as_deref() {
                    return Err(FencedStoreError::Store(StoreError::Conflict));
                }
            }
            next_charge = charge.after_changes(self.limits, &table, &batch.mutations, &mut key)?;
            next_charge.check_growth(*charge, self.limits, control)?;
            // redb stores the values uncompressed. Even with perfect page
            // reuse, these bytes must fit before any mutation can reach the
            // backend. The hard physical cap still covers indexes and COW.
            if let Some(file) = &self.file_status {
                file.require_value_bytes(next_charge.value_bytes())?;
            }
            for mutation in batch.mutations {
                mutation.key.encode_into(self.limits, &mut key)?;
                if let Some(value) = mutation.value {
                    table
                        .insert(key.as_slice(), value.as_slice())
                        .map_err(|error| self.staging_write_error(error))?;
                } else {
                    table
                        .remove(key.as_slice())
                        .map_err(|error| self.staging_write_error(error))?;
                }
            }
        }
        drop(applying);
        let fence = sample.span(Stage::StoreFence);
        accept().map_err(FencedStoreError::Fence)?;
        drop(fence);
        let checkpoint_start = sample.span(Stage::StoreCheckpoint);
        checkpoint(false);
        drop(checkpoint_start);
        let committing = sample.span(Stage::StoreCommit);
        if tx.commit().is_err() {
            self.charge.quarantined.store(true, Ordering::Release);
            return Err(FencedStoreError::Store(StoreError::CommitUncertain));
        }
        drop(committing);
        *charge = next_charge;
        drop(charge);
        let _checkpoint_end = sample.span(Stage::StoreCheckpoint);
        checkpoint(true);
        Ok(())
    }

    fn validate_batch(&self, batch: &mut AtomicBatch) -> Result<(), StoreError> {
        let maximum = self.limits.maximum_batch_rows;
        if batch.expectations.len() > maximum || batch.mutations.len() > maximum {
            return Err(StoreError::Capacity);
        }
        // Legacy catalog callers may compose independent creates. Their one
        // read-only installation-absence fence is shared; preserve that CAS
        // without admitting duplicate business keys or installation writes.
        let tenant_guard = crate::tenant::guard_key();
        if !batch.mutations.iter().any(|row| row.key == tenant_guard)
            && batch
                .expectations
                .iter()
                .filter(|row| row.key == tenant_guard)
                .all(|row| row.value.is_none())
        {
            let mut observed = false;
            batch.expectations.retain(|row| {
                if row.key != tenant_guard {
                    return true;
                }
                let first = !observed;
                observed = true;
                first
            });
        }
        let mut checks = BTreeSet::new();
        let mut mutations = BTreeSet::new();
        let mut bytes = 0usize;
        for check in &batch.expectations {
            self.validate_row(&check.key, check.value.as_deref(), &mut checks, &mut bytes)?;
        }
        for mutation in &batch.mutations {
            self.validate_row(
                &mutation.key,
                mutation.value.as_deref(),
                &mut mutations,
                &mut bytes,
            )?;
        }
        Sample::current().record(Stage::StoreBatchBytes, bytes as u64);
        Ok(())
    }

    fn validate_row<'key>(
        &self,
        key: &'key RowKey,
        value: Option<&[u8]>,
        seen: &mut BTreeSet<(Family, &'key [u8])>,
        bytes: &mut usize,
    ) -> Result<(), StoreError> {
        if key.key.is_empty()
            || key.key.len() > self.limits.maximum_key_bytes
            || !seen.insert((key.family, &key.key))
            || value.is_some_and(|v| v.len() > self.limits.maximum_value_bytes)
        {
            return Err(StoreError::Invalid);
        }
        *bytes = bytes
            .checked_add(key.key.len() + value.map_or(0, <[u8]>::len))
            .ok_or(StoreError::Capacity)?;
        if *bytes > self.limits.maximum_logical_bytes {
            return Err(StoreError::Capacity);
        }
        Ok(())
    }
    #[must_use]
    pub fn live_views(&self) -> usize {
        self.views.load(Ordering::Acquire)
    }
    pub fn compact(&mut self) -> Result<bool, StoreError> {
        // The bare qualification engine retains its historical helper. The
        // protected bounded backend requires explicit physical/scratch limits
        // and the host fence, including when it is not yet installed in a worker.
        if self.file_status.is_some() {
            return Err(StoreError::Invalid);
        }
        if self.charge.quarantined.load(Ordering::Acquire) {
            return Err(StoreError::Unavailable);
        }
        if self.live_views() != 0 {
            return Err(StoreError::Capacity);
        }
        self.db
            .get_mut()
            .map_err(|_| StoreError::Unavailable)?
            .compact(redb::CompactionMode::Balanced)
            .map_err(|_| StoreError::Unavailable)
    }

    fn database(&self) -> Result<RwLockReadGuard<'_, Database>, StoreError> {
        match self.db.try_read() {
            Ok(database) => Ok(database),
            Err(TryLockError::WouldBlock) => Err(StoreError::Capacity),
            Err(TryLockError::Poisoned(_)) => Err(StoreError::Unavailable),
        }
    }
}

struct ReclamationGate<'a>(&'a AtomicBool);
impl Drop for ReclamationGate<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}
pub struct ReadView {
    // redb's read handle owns its transaction guard. Resolve the records tree
    // once inside this view and drop it before releasing the view permit.
    rows: Option<ReadOnlyTable<&'static [u8], &'static [u8]>>,
    limits: StoreLimits,
    views: Arc<AtomicUsize>,
    opened: Instant,
    identity: usize,
}

/// Continuation is descriptive engine position. Higher layers bind it to an
/// authenticated query, tenant, incarnation, view and resource generation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReadPage {
    pub rows: Vec<(RowKey, Vec<u8>)>,
    /// Last emitted key, used as the next exclusive start. Present only when
    /// another matching physical row remains; not an unbounded snapshot token.
    pub resume: Option<Vec<u8>>,
}

impl ReadView {
    /// Preserve this view's process-local engine identity without retaining a
    /// database read transaction. The token itself confers no access.
    #[must_use]
    pub fn binding(&self) -> StoreBinding {
        StoreBinding(Arc::clone(&self.views))
    }

    #[must_use]
    pub fn is_bound_to(&self, binding: &StoreBinding) -> bool {
        Arc::ptr_eq(&self.views, &binding.0)
    }

    /// The actual shared records table contains no row in any fixed family.
    /// This observes engine state only and establishes no initialization grant.
    pub fn is_empty(&self) -> Result<bool, StoreError> {
        if self.opened.elapsed() > self.limits.maximum_view_age {
            return Err(StoreError::SnapshotExpired);
        }
        self.rows
            .as_ref()
            .expect("retained view")
            .is_empty()
            .map_err(|_| StoreError::Corrupt)
    }

    /// Process-local descriptive identity, never caller or namespace authority.
    /// Allocation does not wrap; external cursors also need activation/boot scope.
    #[must_use]
    pub fn identity(&self) -> usize {
        self.identity
    }

    pub fn get(&self, key: &RowKey) -> Result<Option<Vec<u8>>, StoreError> {
        self.get_at_age(key, self.opened.elapsed())
    }

    /// Refuse a hostile oversized value before copying it into the caller's
    /// finite typed buffer. This does not acquire another physical read view.
    pub fn get_bounded(
        &self,
        key: &RowKey,
        maximum_bytes: usize,
    ) -> Result<Option<Vec<u8>>, StoreError> {
        self.get_bounded_at_age(key, maximum_bytes, self.opened.elapsed())
    }

    /// A closed codec may impose a stricter bound than the engine. A smaller
    /// configured engine limit is already an equally strict physical bound.
    pub(crate) fn get_typed_bounded(
        &self,
        key: &RowKey,
        maximum_bytes: usize,
    ) -> Result<Option<Vec<u8>>, StoreError> {
        self.get_bounded(key, maximum_bytes.min(self.limits.maximum_value_bytes))
    }

    // The public entry always samples the original monotonic lifetime. Engine
    // tests can exercise the same boundary without timing a native disk flush.
    fn get_at_age(&self, key: &RowKey, age: Duration) -> Result<Option<Vec<u8>>, StoreError> {
        self.get_bounded_at_age(key, self.limits.maximum_value_bytes, age)
    }

    fn get_bounded_at_age(
        &self,
        key: &RowKey,
        maximum_bytes: usize,
        age: Duration,
    ) -> Result<Option<Vec<u8>>, StoreError> {
        self.decode_at_age(key, maximum_bytes, age, <[u8]>::to_vec)
    }

    /// Decode one bounded row in this snapshot without first copying its
    /// serialized form. Only the owned projection can leave the callback.
    /// No native table, transaction, guard or guest handle is transferred.
    pub fn decode_row<T>(
        &self,
        key: &RowKey,
        decode: impl FnOnce(&[u8]) -> T,
    ) -> Result<Option<T>, StoreError> {
        self.decode_at_age(
            key,
            self.limits.maximum_value_bytes,
            self.opened.elapsed(),
            decode,
        )
    }

    fn decode_at_age<T>(
        &self,
        key: &RowKey,
        maximum_bytes: usize,
        age: Duration,
        decode: impl FnOnce(&[u8]) -> T,
    ) -> Result<Option<T>, StoreError> {
        if maximum_bytes == 0 || maximum_bytes > self.limits.maximum_value_bytes {
            return Err(StoreError::Invalid);
        }
        if age > self.limits.maximum_view_age {
            return Err(StoreError::SnapshotExpired);
        }
        let key = key.encoded(self.limits)?;
        let table = self.rows.as_ref().expect("retained view");
        let value = table.get(key.as_slice()).map_err(|_| StoreError::Corrupt)?;
        if value
            .as_ref()
            .is_some_and(|v| v.value().len() > maximum_bytes)
        {
            return Err(StoreError::Corrupt);
        }
        Ok(value.map(|v| decode(v.value())))
    }

    /// Closed recovery readback comparison. The native row stays borrowed from
    /// this finite view, avoiding a second maximum-size owned value beside the
    /// authenticated stream row. No transaction/guard/native slice escapes.
    pub(crate) fn matches_row(&self, key: &RowKey, expected: &[u8]) -> Result<bool, StoreError> {
        if self.opened.elapsed() > self.limits.maximum_view_age {
            return Err(StoreError::SnapshotExpired);
        }
        if expected.len() > self.limits.maximum_value_bytes {
            return Err(StoreError::Capacity);
        }
        let key = key.encoded(self.limits)?;
        let table = self.rows.as_ref().expect("retained view");
        let value = table.get(key.as_slice()).map_err(|_| StoreError::Corrupt)?;
        if value
            .as_ref()
            .is_some_and(|row| row.value().len() > self.limits.maximum_value_bytes)
        {
            return Err(StoreError::Corrupt);
        }
        Ok(value.is_some_and(|row| row.value() == expected))
    }

    /// One indexed existence observation without copying an arbitrary stored
    /// value. Setup uses this to refuse legacy business rows under its fixed
    /// buffer reservation, rather than loading a whole first record.
    pub fn contains_prefix(&self, family: Family, prefix: &[u8]) -> Result<bool, StoreError> {
        if self.opened.elapsed() > self.limits.maximum_view_age {
            return Err(StoreError::SnapshotExpired);
        }
        if prefix.len() > self.limits.maximum_key_bytes {
            return Err(StoreError::Invalid);
        }
        let mut start = vec![family as u8];
        start.extend_from_slice(prefix);
        let table = self.rows.as_ref().expect("retained view");
        let mut range = table
            .range(start.as_slice()..)
            .map_err(|_| StoreError::Corrupt)?;
        let first = range.next().transpose().map_err(|_| StoreError::Corrupt)?;
        Ok(first.is_some_and(|(key, _)| key.value().starts_with(&start)))
    }
    pub fn scan(
        &self,
        family: Family,
        prefix: &[u8],
        maximum_rows: usize,
        maximum_bytes: usize,
    ) -> Result<Vec<(RowKey, Vec<u8>)>, StoreError> {
        Ok(self
            .scan_after(family, prefix, None, maximum_rows, maximum_bytes)?
            .rows)
    }

    pub fn scan_after(
        &self,
        family: Family,
        prefix: &[u8],
        exclusive_after: Option<&[u8]>,
        maximum_rows: usize,
        maximum_bytes: usize,
    ) -> Result<ReadPage, StoreError> {
        if self.opened.elapsed() > self.limits.maximum_view_age {
            return Err(StoreError::SnapshotExpired);
        }
        if prefix.len() > self.limits.maximum_key_bytes
            || maximum_rows == 0
            || maximum_rows > 256
            || maximum_bytes == 0
            || maximum_bytes > 4 * 1024 * 1024
        {
            return Err(StoreError::Invalid);
        }
        let mut range = self.prefix_rows(family, prefix, exclusive_after)?;
        let mut out = Vec::new();
        let mut bytes = 0usize;
        let mut more = false;
        while let Some((key, value)) = range.read()? {
            let amount = key
                .value()
                .len()
                .checked_add(value.value().len())
                .ok_or(StoreError::Capacity)?;
            if out.len() == maximum_rows || amount > maximum_bytes.saturating_sub(bytes) {
                if out.is_empty() {
                    return Err(StoreError::Capacity);
                }
                more = true;
                break;
            }
            bytes += amount;
            out.push((
                RowKey {
                    family,
                    key: key.value()[1..].to_vec(),
                },
                value.value().to_vec(),
            ));
        }
        let resume = if more {
            out.last().map(|(key, _)| key.key.clone())
        } else {
            None
        };
        Ok(ReadPage { rows: out, resume })
    }
}
impl Drop for ReadView {
    fn drop(&mut self) {
        drop(self.rows.take());
        self.views.fetch_sub(1, Ordering::AcqRel);
    }
}

#[cfg(test)]
mod tests;
