use super::*;
use crate::standalone::observations::tests::reporter;
use latent_node::EmptyCacheInventorySource;

struct FixedRows(u64);
impl NodeTopologySource for FixedRows {
    fn snapshot(&self, writer: &mut NodeTopologyWriter<'_>) -> Result<bool, PlatformError> {
        write_rows(writer, fixture(self.0))
    }
}

fn fixture(compiler_workers_live: u64) -> impl Iterator<Item = Row> {
    rows(
        Limits {
            invocation_threads: 3,
            control_threads: 2,
            invocation_stack_bytes: 3 * count(crate::worker_stacks::THREAD_MAPPING_ALLOWANCE),
            control_stack_bytes: 2 * count(crate::worker_stacks::THREAD_MAPPING_ALLOWANCE),
            connections: 10,
            rpcs: 11,
            control_jobs: 2,
            cells: 4,
            instances: 4,
            cleanup_slots: 68,
            canary: None,
        },
        Observed {
            invocation_threads: 2,
            control_threads: 1,
            transport: TransportSnapshot {
                accepting: false,
                active_connections: 3,
                active_rpcs: 5,
                active_control_jobs: 1,
                ..TransportSnapshot::default()
            },
            resources: RuntimeResourceSnapshot {
                active_invocations: 2,
                live_stores: 1,
                live_host_states: 1,
                live_component_instances: 1,
                live_temporary_buffers: 2,
                live_cancellation_probes: 2,
                stores_created: 100_000,
            },
            compiler_maximum_workers: 4,
            compiler_workers_live,
            cell_leases: 3,
            instances: 4,
            cleanup_driver_alive: 1,
            cleanup_slots: 6,
        },
    )
}

#[test]
fn fixed_topology_distinguishes_measurements_unknowns_and_architectural_zeros() {
    let reporter = reporter(
        Arc::new(EmptyCacheInventorySource),
        Arc::new(FixedRows(2)),
        24,
    );
    let inventory = reporter.snapshot_now().expect("fixed topology");
    assert!(inventory.topology.available && inventory.topology.complete);
    assert_eq!(inventory.topology.entries.len(), 24);
    let lookup = |name: &str| {
        inventory
            .topology
            .entries
            .iter()
            .find(|row| row.name == name)
            .expect("named row")
    };
    assert_eq!(
        (
            lookup("standalone-node").configured_count,
            lookup("standalone-node").active_count
        ),
        (1, Some(1))
    );
    assert_eq!(
        (
            lookup("invocation-runtime").configured_count,
            lookup("invocation-runtime").active_count
        ),
        (3, Some(2))
    );
    assert_eq!(
        (
            lookup("control-runtime").configured_count,
            lookup("control-runtime").active_count
        ),
        (2, Some(1))
    );
    let stack = lookup("control-runtime-stack");
    assert_eq!(stack.kind, "byte");
    assert_eq!(stack.ownership, ResourceOwnership::NodeFixed);
    assert_eq!(
        (stack.configured_count, stack.active_count),
        (
            2 * count(crate::worker_stacks::THREAD_MAPPING_ALLOWANCE),
            Some(count(crate::worker_stacks::THREAD_MAPPING_ALLOWANCE))
        )
    );
    assert_eq!(
        lookup("grpc-listener").active_count,
        None,
        "gated is not an observed dead listener"
    );
    assert_eq!(lookup("wasmtime-epoch").active_count, None);
    let compiler = lookup("wasmtime-compiler");
    assert_eq!(compiler.kind, "thread");
    assert_eq!(compiler.ownership, ResourceOwnership::NodeFixed);
    assert_eq!(
        (compiler.configured_count, compiler.active_count),
        (4, Some(2)),
        "idle live workers count independently of compiler jobs"
    );
    assert_eq!(lookup("accepted-connections").active_count, Some(3));
    assert_eq!(lookup("in-flight-rpcs").active_count, Some(5));
    assert_eq!(lookup("control-jobs").active_count, Some(1));
    assert_eq!(lookup("invocation-cleanup-driver").active_count, Some(1));
    assert_eq!(lookup("invocation-cleanup-slots").configured_count, 68);
    assert_eq!(lookup("invocation-cleanup-slots").active_count, Some(6));
    assert_eq!(lookup("execution-cell-leases").active_count, Some(3));
    assert_eq!(
        lookup("prepared-instance-reservations").active_count,
        Some(4)
    );
    assert_eq!(
        lookup("guest-stores").active_count,
        Some(1),
        "lifetime stores-created is not current occupancy"
    );
    for row in inventory
        .topology
        .entries
        .iter()
        .filter(|row| row.ownership == ResourceOwnership::ServiceResident)
    {
        assert_eq!((row.configured_count, row.active_count), (0, Some(0)));
    }
    assert!(inventory.retained_bytes <= 256 * 1024);
}

#[test]
fn short_topology_selection_is_bounded_and_explicitly_incomplete() {
    for maximum_rows in [2, 21] {
        let reporter = reporter(
            Arc::new(EmptyCacheInventorySource),
            Arc::new(FixedRows(2)),
            maximum_rows,
        );
        let inventory = reporter.snapshot_now().expect("bounded partial topology");
        assert_eq!(inventory.topology.entries.len(), maximum_rows);
        assert!(inventory.topology.available);
        assert!(!inventory.topology.complete);
        assert!(inventory
            .health
            .reasons
            .iter()
            .any(|reason| reason == "topology-incomplete"));
    }
}

#[test]
fn retired_compiler_workers_report_observed_zero_with_configuration_retained() {
    let reporter = reporter(
        Arc::new(EmptyCacheInventorySource),
        Arc::new(FixedRows(0)),
        24,
    );
    let inventory = reporter.snapshot_now().expect("retired worker topology");
    let compiler = inventory
        .topology
        .entries
        .iter()
        .find(|row| row.name == "wasmtime-compiler")
        .expect("compiler topology");
    assert_eq!(
        (compiler.configured_count, compiler.active_count),
        (4, Some(0)),
        "retired workers leave an observed zero, not an unavailable count"
    );
    assert!(inventory.topology.available && inventory.topology.complete);
}

fn audit_fixture() -> NodeTopologyEntry {
    let mut row = audit::entry(None);
    assert_eq!(row.configured_count, 0);
    assert_eq!(row.active_count, None);
    assert_eq!(row.attributes["measurementStatus"], "not-configured");
    assert!(!row.attributes.contains_key("audit_retained_records"));
    let limits = latent_audit::AuditLimits {
        maximum_records: 64,
        ..latent_audit::AuditLimits::default()
    };
    let snapshot = latent_audit::AuditSnapshot {
        retained_records: 62,
        reserved_records: 2,
        retained_bytes: 4096,
        reserved_bytes: 32 * 1024,
        queued_bytes: 16 * 1024,
        node_metadata_maximum_bytes: 8 * 1024 * 1024,
        node_metadata_reserved_bytes: 64 * 1024,
        node_metadata_quarantined_reserved_bytes: 4096,
        next_sequence: u64::MAX,
        unknown_outcomes: u64::MAX,
        previous_session_loss_unknown: true,
        pending_attempts: 1,
        ..latent_audit::AuditSnapshot::default()
    };
    row.configured_count = 1;
    row.attributes = audit::measurements(limits, snapshot);
    assert_eq!(row.attributes.len(), 28);
    assert_eq!(row.attributes["maximumRecords"], "64");
    assert_eq!(row.attributes["audit_retained_records"], "62");
    assert_eq!(row.attributes["audit_reserved_records"], "2");
    assert_eq!(row.attributes["audit_reserved_bytes"], "32768");
    assert_eq!(row.attributes["audit_pending_attempts"], "1");
    assert_eq!(
        row.attributes["audit_unknown_outcomes"],
        u64::MAX.to_string()
    );
    assert_eq!(row.attributes["audit_next_sequence"], u64::MAX.to_string());
    assert_eq!(row.attributes["audit_previous_session_loss_unknown"], "1");
    assert_eq!(
        row.attributes["audit_node_metadata_quarantined_reserved_bytes"],
        "4096"
    );
    row
}

struct AllOptionalRows {
    catalog: Arc<latent_artifacts::DirectoryArtifactRepository>,
    http: bool,
}

impl NodeTopologySource for AllOptionalRows {
    fn snapshot(&self, writer: &mut NodeTopologyWriter<'_>) -> Result<bool, PlatformError> {
        let entries: [NodeTopologyEntry; capacity::CATALOG_ROWS] = [catalog::entry(&self.catalog)];
        for entry in entries {
            if !writer.push(&entry)? {
                return Ok(false);
            }
        }
        let entries: [NodeTopologyEntry; capacity::AUDIT_ROWS] = [audit_fixture()];
        for entry in entries {
            if !writer.push(&entry)? {
                return Ok(false);
            }
        }
        if self.http && !write_rows(writer, optional::http_rows(http_snapshot()))? {
            return Ok(false);
        }
        if !write_rows(writer, fixture(2))?
            || !write_rows(writer, optional::policy_rows(2, 1, 8, 3))?
            || !write_rows(
                writer,
                optional::rollout_rows(
                    4,
                    latent_rollout::CoordinatorSnapshot {
                        worker_live: true,
                        queued_commands: 2,
                        active_commands: 1,
                        ..latent_rollout::CoordinatorSnapshot::default()
                    },
                ),
            )?
        {
            return Ok(false);
        }
        write_rows(
            writer,
            optional::canary_rows(
                latent_telemetry::Phase2CanaryOutcomeWindowConfig::default(),
                latent_telemetry::Phase2CanaryWindowSnapshot {
                    tracked_series: 2,
                    total_samples: 3,
                    live_samples: 1,
                    snapshot_owners: 1,
                    ..latent_telemetry::Phase2CanaryWindowSnapshot::default()
                },
            ),
        )
    }
}

fn http_snapshot() -> crate::standalone::http::HttpSnapshot {
    crate::standalone::http::HttpSnapshot {
        listener_alive: true,
        owner_alive: true,
        joined: false,
        failed: false,
        accepting: true,
        maximum_connections: 4,
        connections: 1,
        maximum_exchanges: 8,
        exchanges: 2,
        maximum_buffer_bytes: 4096,
        reserved_buffer_bytes: 128,
        assets: None,
        response_cache_entries: 0,
        response_cache_owners: 0,
        response_cache_reserved_bytes: 0,
    }
}

#[test]
fn standalone_capacity_covers_every_optional_topology_row() {
    let directory = tempfile::TempDir::new().expect("owned empty catalog");
    let catalog = latent_artifacts::DirectoryArtifactRepository::open(
        directory.path().join("catalog"),
        latent_artifacts::DirectoryArtifactRepositoryConfig::default(),
    )
    .expect("bounded catalog");
    let catalog = Arc::new(catalog);
    for (http, expected) in [(false, 34), (true, 39)] {
        let source = Arc::new(AllOptionalRows {
            catalog: catalog.clone(),
            http,
        });
        let old = reporter(
            Arc::new(EmptyCacheInventorySource),
            source.clone(),
            latent_node::StandaloneInventoryConfig::default().maximum_topology_entries,
        )
        .snapshot_now()
        .expect("bounded old selection");
        assert_eq!(old.topology.entries.len(), 32);
        assert!(old.topology.available && !old.topology.complete);
        assert!(!old
            .topology
            .entries
            .iter()
            .any(|entry| entry.name == "canary-snapshot-owners"));
        assert!(old
            .health
            .reasons
            .iter()
            .any(|v| v == "topology-incomplete"));

        let current = reporter(
            Arc::new(EmptyCacheInventorySource),
            source,
            capacity::MAXIMUM_ENTRIES,
        )
        .snapshot_now()
        .expect("all fixed standalone rows");
        assert_eq!(capacity::MAXIMUM_ENTRIES, 39);
        assert!(current.topology.available && current.topology.complete);
        assert_eq!(current.topology.entries.len(), expected);
        let names: std::collections::BTreeSet<_> = current
            .topology
            .entries
            .iter()
            .map(|entry| entry.name.as_str())
            .collect();
        assert_eq!(names.len(), expected, "every fixed row is distinct");
        assert!(names.contains("publication-catalog"));
        assert!(names.contains("audit-journal"));
        assert_eq!(names.contains("http-buffer-reservations"), http);
        assert!(names.contains("invocation-runtime-stack"));
        assert!(names.contains("control-runtime-stack"));
        assert!(names.contains("capability-policy-read-owners"));
        assert!(names.contains("rollout-control-commands"));
        let last = current.topology.entries.last().expect("last optional row");
        assert_eq!(last.name, "canary-snapshot-owners");
        assert_eq!((last.configured_count, last.active_count), (4, Some(1)));
        assert!(current.retained_bytes <= 256 * 1024);
        assert!(!current
            .health
            .reasons
            .iter()
            .any(|v| v == "topology-incomplete"));
        println!(
            "TOPOLOGY_CAPACITY http={http} old=32 old_complete=false selected=39 rows={expected} complete=true retained={} cap=262144",
            current.retained_bytes
        );
    }
}

#[test]
fn phase4_storage_rows_keep_ordinary_and_recovery_pressure_separate() {
    use latent_state::store_io::{StoreIoLimits, StoreIoRecoveryLimits, StoreIoSnapshot};
    let limits = StoreIoLimits {
        recovery: Some(StoreIoRecoveryLimits {
            workers: 1,
            queued_jobs: 2,
            accepted_jobs: 3,
            retained_bytes: 4096,
            job_bytes: 2048,
        }),
        workers: 3,
        queued_jobs: 4,
        accepted_jobs: 8,
        active_reads: 1,
        active_writes: 1,
        retained_bytes: 16384,
        job_bytes: 4096,
        resident_bytes: 512,
    };
    let observed = StoreIoSnapshot {
        live_workers: 3,
        queued: 5,
        recovery_queued: 2,
        accepted: 9,
        recovery_accepted: 3,
        retained_bytes: 9216,
        recovery_retained_bytes: 2048,
        ..StoreIoSnapshot::default()
    };
    let engine = latent_state::embedded::StoreLimits {
        maximum_rows: 20,
        maximum_logical_bytes: 25_000,
        ..Default::default()
    };
    let logical = latent_state::embedded::StoreLogicalCapacity {
        row_limit: engine.maximum_rows,
        rows: 11,
        ordinary_row_limit: 18,
        byte_limit: engine.maximum_logical_bytes,
        charged_bytes: 12_000,
        ordinary_byte_limit: 16_726,
        value_bytes: 2000,
    };
    let rows = optional::state_storage_rows(
        &limits,
        Some(observed),
        100_000,
        Some(40_960),
        &engine,
        Some(logical),
    )
    .map(|row| (row.name, row.configured, row.active));
    assert_eq!(
        rows,
        [
            ("state-store-backing-file", 100_000, Some(40_960)),
            ("state-store-logical-rows", 20, Some(11)),
            ("state-store-logical-bytes", 25_000, Some(12_000)),
            ("state-store-ordinary-row-budget", 20, Some(13)),
            ("state-store-ordinary-byte-budget", 25_000, Some(20_274)),
            ("state-store-workers", 3, Some(3)),
            ("state-store-ordinary-queue", 4, Some(3)),
            ("state-store-recovery-queue", 2, Some(2)),
            ("state-store-ordinary-accepted", 8, Some(6)),
            ("state-store-recovery-accepted", 3, Some(3)),
            ("state-store-ordinary-retained-bytes", 12288, Some(7168)),
            ("state-store-recovery-retained-bytes", 4096, Some(2048)),
        ]
    );
    let occupied = latent_state::embedded::StoreLogicalCapacity {
        rows: 19,
        charged_bytes: 18_000,
        ..logical
    };
    let paused =
        optional::state_storage_rows(&limits, None, 100_000, None, &engine, Some(occupied));
    assert_eq!(
        (paused[1].active, paused[2].active),
        (Some(19), Some(18_000))
    );
    assert_eq!(
        (paused[3].active, paused[4].active),
        (Some(20), Some(25_000))
    );
    assert!(
        optional::state_storage_rows(&limits, None, 100_000, None, &engine, None)
            .iter()
            .all(|row| row.active.is_none())
    );
    assert_eq!(
        capacity::PHASE4_MAXIMUM_ENTRIES,
        capacity::MAXIMUM_ENTRIES + rows.len()
    );
}

#[test]
fn standalone_topology_precharges_exact_selected_vec_capacity() {
    let snapshot = |maximum_rows| {
        reporter(
            Arc::new(EmptyCacheInventorySource),
            Arc::new(latent_node::EmptyNodeTopologySource),
            maximum_rows,
        )
        .snapshot_now()
        .expect("empty source still prepays all selected row slots")
    };
    let old = snapshot(32);
    let current = snapshot(capacity::MAXIMUM_ENTRIES);
    // The empty source explicitly declines completeness; capacity is prepaid
    // independently of whether that source can describe the actual topology.
    assert!(old.topology.available && !old.topology.complete);
    assert!(current.topology.available && !current.topology.complete);
    assert!(old.topology.entries.is_empty() && current.topology.entries.is_empty());
    assert_eq!(old.topology.entries.capacity(), 32);
    assert_eq!(current.topology.entries.capacity(), 39);
    let extra = 7 * std::mem::size_of::<NodeTopologyEntry>();
    assert_eq!(current.retained_bytes - old.retained_bytes, extra);
    assert!(current.retained_bytes <= 256 * 1024);
    println!(
        "TOPOLOGY_PRECHARGE extra_slots=7 slot_bytes={} extra_bytes={extra} cap=262144",
        std::mem::size_of::<NodeTopologyEntry>()
    );
}
