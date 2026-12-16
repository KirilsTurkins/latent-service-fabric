//! A finite engine control, separate from the installed signed guest workload.
//! The caller supplies the test scope. This exercises the catalog, session
//! codec and scheduler, with no attempt to impersonate an installed operator.
use latent_core::{transaction_contract::Value, EntityKey, StateNamespaceId, TenantId};
use latent_state::{
    embedded::{AtomicBatch, EmbeddedStore, StoreLimits},
    entity_lanes::{
        EntityCallKind, EntityDispatch, EntityLaneLimits, EntityLaneRequest, EntityLaneSnapshot,
        EntityLanes, EntityScope,
    },
    namespace::{
        catalog::{NamespaceCatalog, NamespaceMutation, NamespaceOperationContext},
        NamespaceQuota,
    },
    session::{SessionLimits, StateAccess, StateError, StateMode, StateScope, StateSession},
};
use serde::Serialize;
use std::{
    fmt::Debug,
    fs::OpenOptions,
    io,
    path::Path,
    time::{Duration, Instant},
};

const FILE_BYTES: u64 = 64 * 1024 * 1024;
const NAMESPACES: usize = 64;
const ENTITIES: usize = 1024;
const SIZE: usize = 128;

fn failure(error: impl Debug) -> io::Error {
    io::Error::other(format!("dormancy control failed: {error:?}"))
}

fn ensure(condition: bool, message: &str) -> io::Result<()> {
    if condition {
        Ok(())
    } else {
        Err(failure(message))
    }
}

fn open(path: &Path, create: bool) -> io::Result<EmbeddedStore> {
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(create)
        .open(path)?;
    EmbeddedStore::open_bounded_file(file, StoreLimits::default(), FILE_BYTES)
        .map(|pair| pair.0)
        .map_err(failure)
}

fn tenant() -> TenantId {
    TenantId("measure".into())
}

fn namespace(index: usize) -> StateNamespaceId {
    StateNamespaceId(format!("orders-{index}"))
}

fn schema() -> String {
    format!("sha256:{}", "a".repeat(64))
}

fn create(store: &EmbeddedStore, catalog: &NamespaceCatalog, index: usize) -> io::Result<()> {
    let command = NamespaceMutation::Create {
        id: namespace(index),
        state_schema: schema(),
        quota: NamespaceQuota::default(),
    };
    let context = NamespaceOperationContext {
        tenant: tenant(),
        actor: "catalog-control".into(),
        operation_id: format!("create-{index}"),
    };
    let prepared = catalog
        .prepare(store, context, &command, 0)
        .map_err(failure)?;
    ensure(!prepared.replay, "duplicate namespace")?;
    store.apply(prepared.batch).map_err(failure)
}

fn scope(index: usize, mode: StateMode) -> StateScope {
    StateScope {
        tenant: tenant(),
        namespace: namespace(index % NAMESPACES),
        entity: Some(format!("order-{index}")),
        state_schema: schema(),
        incarnation: 1,
        mode,
    }
}

fn allow(scope: &StateScope, _: StateAccess) -> Result<(), StateError> {
    if scope.tenant == tenant() && scope.incarnation == 1 && scope.entity.is_some() {
        Ok(())
    } else {
        Err(StateError::PermissionDenied)
    }
}

fn payload(index: usize) -> Vec<u8> {
    let mut bytes = vec![0x41; SIZE];
    let id = index.to_le_bytes();
    bytes[..id.len()].copy_from_slice(&id);
    bytes
}

fn limits() -> EntityLaneLimits {
    EntityLaneLimits {
        global_queued: 16,
        tenant_queued: 8,
        entity_queued: 4,
        global_keys: 8,
        tenant_keys: 4,
        global_active: 4,
        tenant_active: 2,
        global_bytes: 1_048_576,
        tenant_bytes: 524_288,
        entity_bytes: 65_536,
        scope_bytes: 256,
        command_identity_bytes: 128,
        maximum_wait_age: Duration::from_secs(10),
    }
}

fn write_entity(store: &EmbeddedStore, lanes: &EntityLanes<usize>, index: usize) -> io::Result<()> {
    let now = Instant::now();
    let state = scope(index, StateMode::Command);
    let entity = EntityScope::new(
        tenant(),
        state.namespace.clone(),
        1,
        EntityKey(format!("order-{index}")),
    )
    .map_err(failure)?;
    let ticket = lanes
        .enqueue(
            EntityLaneRequest::new(
                entity,
                index.to_be_bytes().to_vec(),
                index,
                4096,
                now + Duration::from_secs(10),
                EntityCallKind::Root,
            ),
            now,
        )
        .map_err(failure)?;
    let Some(EntityDispatch::Ready(running)) = lanes
        .try_start_next(Instant::now(), |_, selected| *selected == index)
        .map_err(failure)?
    else {
        return Err(failure("unexpected entity dispatch"));
    };
    let owner = running.retain_physical_owner();
    drop((running, ticket));
    let view = store.snapshot().map_err(failure)?;
    let mut session =
        StateSession::open(&view, state, SessionLimits::default(), allow).map_err(failure)?;
    let value = Value {
        bytes: payload(index),
        media_type: "application/octet-stream".into(),
        metadata: vec![],
    };
    session
        .put(&view, b"order".to_vec(), value, allow)
        .map_err(failure)?;
    let plan = session.seal(&view, allow).map_err(failure)?;
    let pins = plan.pins();
    let mut batch = AtomicBatch::default();
    plan.append_to(&mut batch, pins).map_err(failure)?;
    store
        .apply_fenced(batch, || Ok::<(), StateError>(()))
        .map_err(failure)?;
    drop(view);
    owner.begin_cleanup().map_err(failure)?;
    let held = lanes.snapshot().map_err(failure)?;
    ensure(
        held.keys == 1 && held.cleanup == 1 && held.retained_bytes() >= 4096,
        "premature entity retirement",
    )?;
    drop(owner);
    ensure(
        lanes.snapshot().map_err(failure)? == EntityLaneSnapshot::default(),
        "idle entity retained",
    )
}

fn audit(
    store: &EmbeddedStore,
    catalog: &NamespaceCatalog,
    count: usize,
    entities: usize,
) -> io::Result<()> {
    let view = store.snapshot().map_err(failure)?;
    for index in 0..count {
        let found = catalog
            .inspect(store, &tenant(), &namespace(index))
            .map_err(failure)?;
        ensure(found.is_some(), "namespace missing")?;
    }
    for index in 0..entities {
        let mut session = StateSession::open(
            &view,
            scope(index, StateMode::Query),
            SessionLimits::default(),
            allow,
        )
        .map_err(failure)?;
        let read = session.get(&view, b"order", allow).map_err(failure)?;
        ensure(
            read.is_some_and(|v| v.value.bytes == payload(index)),
            "entity mismatch",
        )?;
        session.close().map_err(failure)?;
    }
    Ok(())
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Point {
    namespaces: usize,
    entities: usize,
    logical_payload_bytes: usize,
    rows: usize,
    charged_bytes: usize,
    value_bytes: usize,
    file_bytes: u64,
    active_lanes: usize,
    retained_lane_bytes: u64,
    growth_nanos: u64,
    verification_nanos: u64,
    process_threads: Option<usize>,
    process_rss_kib: Option<u64>,
}

fn rss() -> Option<u64> {
    let status = std::fs::read_to_string("/proc/self/status").ok()?;
    status
        .lines()
        .find(|line| line.starts_with("VmRSS:"))?
        .split_whitespace()
        .nth(1)?
        .parse()
        .ok()
}

fn nanos(started: Instant) -> io::Result<u64> {
    u64::try_from(started.elapsed().as_nanos()).map_err(failure)
}

fn point(
    store: &EmbeddedStore,
    catalog: &NamespaceCatalog,
    lanes: &EntityLanes<usize>,
    namespaces: usize,
    entities: usize,
    growth_nanos: u64,
) -> io::Result<Point> {
    let start = Instant::now();
    audit(store, catalog, namespaces, entities)?;
    let verification_nanos = nanos(start)?;
    let snapshot = lanes.snapshot().map_err(failure)?;
    ensure(
        snapshot == EntityLaneSnapshot::default(),
        "work has not retired",
    )?;
    let logical = store.logical_capacity().map_err(failure)?;
    ensure(
        logical.rows <= logical.row_limit
            && logical.charged_bytes <= logical.byte_limit
            && logical.charged_bytes >= logical.value_bytes
            && logical.value_bytes >= entities * SIZE,
        "inconsistent store charge",
    )?;
    let file = store.file_capacity().map_err(failure)?;
    ensure(
        file.observed_bytes <= FILE_BYTES && !file.compaction_active,
        "unexpected file capacity",
    )?;
    Ok(Point {
        namespaces,
        entities,
        logical_payload_bytes: entities * SIZE,
        rows: logical.rows,
        charged_bytes: logical.charged_bytes,
        value_bytes: logical.value_bytes,
        file_bytes: file.observed_bytes,
        active_lanes: snapshot.keys,
        retained_lane_bytes: snapshot.retained_bytes(),
        growth_nanos,
        verification_nanos,
        process_threads: std::fs::read_dir("/proc/self/task")
            .ok()
            .map(Iterator::count),
        process_rss_kib: rss(),
    })
}

fn main() -> io::Result<()> {
    let root = tempfile::tempdir()?;
    let path = root.path().join("idle.redb");
    let store = open(&path, true)?;
    let catalog = NamespaceCatalog::new();
    let lanes = EntityLanes::new(limits()).map_err(failure)?;
    let mut samples = Vec::new();
    let (mut count, mut entities) = (0, 0);
    for (ns, keys) in [
        (1, 0),
        (8, 0),
        (NAMESPACES, 0),
        (NAMESPACES, 64),
        (NAMESPACES, 256),
        (NAMESPACES, ENTITIES),
    ] {
        let start = Instant::now();
        for index in count..ns {
            create(&store, &catalog, index)?;
        }
        for index in entities..keys {
            write_entity(&store, &lanes, index)?;
        }
        count = ns;
        entities = keys;
        samples.push(point(
            &store,
            &catalog,
            &lanes,
            count,
            entities,
            nanos(start)?,
        )?);
    }
    drop((store, catalog, lanes));
    let start = Instant::now();
    let reopened = open(&path, false)?;
    let open_nanos = nanos(start)?;
    let after = point(
        &reopened,
        &NamespaceCatalog::new(),
        &EntityLanes::new(limits()).map_err(failure)?,
        count,
        entities,
        0,
    )?;
    ensure(
        samples
            .iter()
            .all(|sample| sample.process_threads == after.process_threads),
        "process thread count changed with dormant data",
    )?;
    let report = serde_json::json!({
        "schemaVersion": "latent.state-dormancy.v1",
        "scope": "catalog-session-and-entity-lane-control",
        "fileLimitBytes": FILE_BYTES, "cacheBytes": StoreLimits::default().cache_bytes,
        "maxLaneKeys": limits().global_keys, "valueBytes": SIZE, "steps": samples,
        "reopenNanos": open_nanos, "afterReopen": after,
    });
    println!("{report}");
    Ok(())
}
