use super::super::proto;
use latent_capabilities::broker::diagnostics as domain;
use std::collections::HashMap;

pub(super) fn revision(value: &domain::InspectionPlan) -> proto::CapabilityInspectionRevision {
    proto::CapabilityInspectionRevision {
        deployment_id: value.deployment.0.clone(),
        revision_id: value.revision.0.clone(),
        component_digest: value.component.0.clone(),
        publication_id: value.publication.as_ref().map(ToString::to_string),
        route_generation: value.generation.0,
        catalog_transaction: value.catalog_transaction,
    }
}
fn policy(value: domain::Revision) -> proto::CapabilityInspectionPolicy {
    proto::CapabilityInspectionPolicy {
        id: value.id,
        revision: value.revision,
        digest: value.digest,
    }
}
fn binding(value: domain::BindingInspection) -> proto::CapabilityBindingInspection {
    proto::CapabilityBindingInspection {
        definition_digest: value.definition_digest,
        provider_binding: Some(policy(value.binding)),
        policies: value.policies.into_iter().map(policy).collect(),
        provider_profile: value.provider_profile,
        provider_configuration_digest: value.configuration_digest,
        provider_configuration_epoch: value.configuration_epoch,
        state: value.state.code().into(),
    }
}
pub(super) fn descriptor(value: domain::BindingInspection) -> proto::CapabilityDescriptor {
    proto::CapabilityDescriptor {
        id: value.capability.clone(),
        contract: value.capability.clone(),
        provider: value.provider_profile.clone(),
        operations: value.operations.clone(),
        attributes: HashMap::new(),
        inspection: Some(binding(value)),
    }
}
pub(super) fn explanation(
    selected: &domain::InspectionPlan,
    value: Option<domain::GrantExplanation>,
) -> proto::ExplainCapabilityGrantResponse {
    let mut result = proto::ExplainCapabilityGrantResponse {
        revision: Some(revision(selected)),
        reasons: vec!["binding-plan-unavailable".into()],
        obligations: HashMap::from([
            ("live-admission-required".into(), "true".into()),
            ("activation-budget-reserved".into(), "false".into()),
            ("descriptive-only".into(), "true".into()),
        ]),
        ..Default::default()
    };
    if let Some(value) = value {
        result.allowed = value.allowed;
        result.reasons = vec![value.reason.into()];
        result.inspection = value.binding.map(binding);
        result.requires_audit = value.requires_audit;
        result.ceiling = value.ceiling.map(|c| proto::CapabilityInspectionCeiling {
            operations: c.operations,
            input_bytes: c.input_bytes,
            output_bytes: c.output_bytes,
            wall_time_millis: c.wall_time_millis,
        });
        // Legacy singular digest remains empty; the complete policy set is typed.
    }
    result
}
const SESSION_EVENTS: [&str; 5] = [
    "session_draining_roots",
    "session_cancelling_roots",
    "session_stale_wake_roots",
    "session_retire_blocked_roots",
    "session_retired_roots",
];

const LIFECYCLE_KEYS: [&str; 5] = [
    "closed_runtime_draining_roots",
    "closed_runtime_cancelling_roots",
    "closed_runtime_stale_wake_roots",
    "closed_runtime_retire_blocked_roots",
    "closed_runtime_retired_roots",
];

const RUNTIME_KEYS: [&str; 7] = [
    "runtime_tasks",
    "runtime_executors",
    "runtime_queued_work",
    "runtime_waits",
    "runtime_timers",
    "runtime_results",
    "runtime_native_owners",
];

pub(super) fn tenant_usage(value: domain::TenantUsage) -> proto::CapabilityResourceUsage {
    let mut result = proto::CapabilityResourceUsage {
        scope: "tenant".into(),
        unavailable: Vec::new(),
        stream_quarantined_connections: None,
        stream_waiting_reads: None,
        stream_available_connection_slots: None,
        counters: HashMap::from([
            ("sessions".into(), value.sessions as u64),
            (
                "retired_sessions_with_resources".into(),
                value.retired_sessions_with_resources as u64,
            ),
            ("handles".into(), value.handles as u64),
            ("calls".into(), value.calls as u64),
            ("waiting".into(), value.waiting as u64),
            ("results".into(), value.results as u64),
            (
                "reserved_buffer_bytes".into(),
                value.reserved_buffer_bytes as u64,
            ),
            ("live_children".into(), value.live_children as u64),
            (
                "delegated_memory_bytes".into(),
                value.delegated_memory_bytes,
            ),
            (
                "ledgers_without_delegation".into(),
                value.ledgers_without_delegation as u64,
            ),
        ]),
    };
    if let Some(limit) = value.session_limit {
        result.counters.insert("session_limit".into(), limit as u64);
        if let Some(count) = value.outstanding_ledgers {
            result
                .counters
                .insert("outstanding_ledgers".into(), count as u64);
        }
        result.counters.insert(
            "session_memory_available".into(),
            u64::from(value.session_memory.is_some()),
        );
        if let Some(memory) = value.session_memory {
            for (name, bytes) in [
                (
                    "session_native_reserved_bytes",
                    memory.native_reserved_bytes,
                ),
                (
                    "session_native_confirmed_bytes",
                    memory.native_confirmed_bytes,
                ),
                ("session_runtime_peak_sum_bytes", memory.runtime_peak_bytes),
                ("session_pending_growth_bytes", memory.pending_growth_bytes),
            ] {
                result.counters.insert(name.into(), bytes);
            }
        }
        result.counters.insert(
            "occupied_session_slots".into(),
            value.occupied_session_slots as u64,
        );
        result
            .counters
            .insert("runtime_roots".into(), value.runtime_roots as u64);
        for (name, count) in SESSION_EVENTS.into_iter().zip(value.runtime_lifecycle) {
            result.counters.insert(name.into(), count);
        }
        for (i, name) in RUNTIME_KEYS.into_iter().enumerate() {
            result
                .counters
                .insert(name.into(), value.runtime_reservations[i]);
            result.counters.insert(
                format!("{name}_max_root_peak"),
                u64::from(value.runtime_max_root_peaks[i]),
            );
            result.counters.insert(
                format!("{name}_refused_roots"),
                value.runtime_refused_roots[i],
            );
            result
                .counters
                .insert(format!("{name}_limit_sum"), value.runtime_limit_sums[i]);
            result
                .counters
                .insert(format!("{name}_full_roots"), value.runtime_full_roots[i]);
        }
    }
    result
}
pub(super) fn node_usage(value: &domain::NodeUsage) -> proto::CapabilityResourceUsage {
    let mut result = proto::CapabilityResourceUsage {
        scope: "node".into(),
        ..Default::default()
    };
    macro_rules! counts { ($prefix:literal, $value:expr, $($field:ident),+ $(,)?) => { $(
        result.counters.insert(concat!($prefix, stringify!($field)).into(), $value.$field as u64);
    )+ }; }
    counts!(
        "broker_",
        value.broker,
        providers,
        plans,
        sessions,
        handles,
        calls,
        results,
        metadata_bytes,
        buffer_bytes
    );
    if let Some(stacks) = value.native_stacks {
        let names = ["maps", "mapped_bytes", "unmaps", "unmapped_bytes"];
        for (name, count) in names.into_iter().zip(stacks) {
            result
                .counters
                .insert(format!("broker_stack_{name}"), count);
        }
    }
    if let Some((limit, available)) = value.session_capacity {
        result
            .counters
            .insert("broker_session_limit".into(), limit as u64);
        result
            .counters
            .insert("broker_reusable_session_slots".into(), available as u64);
    }
    if let Some(refusals) = value.tenant_session_refusals {
        result
            .counters
            .insert("broker_tenant_session_refusals".into(), refusals);
    }
    if let Some((reuse, quarantine)) = value.store_cleanup_reports {
        result
            .counters
            .insert("broker_store_reuse_reports".into(), reuse);
        result
            .counters
            .insert("broker_store_quarantine_reports".into(), quarantine);
    }
    if let Some(totals) = value.retired_memory {
        let keys = [
            "broker_memory_registered",
            "broker_memory_released",
            "broker_native_reserved_peak_sum",
            "broker_native_confirmed_peak_sum",
        ];
        for (key, total) in keys.into_iter().zip(totals) {
            result.counters.insert(key.into(), total);
        }
    }
    if let Some(events) = value.closed_runtime_lifecycle {
        for (name, count) in LIFECYCLE_KEYS.into_iter().zip(events) {
            result.counters.insert(name.into(), count);
        }
    }
    for (suffix, counts) in [
        ("refused_roots", value.closed_runtime_refusals),
        ("peak_sum", value.closed_runtime_peak_sums),
    ] {
        if let Some(counts) = counts {
            for (name, count) in RUNTIME_KEYS.into_iter().zip(counts) {
                result
                    .counters
                    .insert(format!("closed_{name}_{suffix}"), count);
            }
        }
    }
    if let Some((roots, slots)) = value.runtime_roots {
        result.counters.insert("runtime_roots".into(), roots as u64);
        for (name, count) in RUNTIME_KEYS.into_iter().zip(slots) {
            result.counters.insert(name.into(), count);
        }
    }
    if let Some(pools) = value.pools {
        result
            .counters
            .insert("pool_closed".into(), u64::from(pools.closed));
        result.counters.insert(
            "pool_control_failed".into(),
            u64::from(pools.control_failed),
        );
        counts!(
            "pool_",
            pools,
            configurations,
            retained_configurations,
            clients,
            connections,
            active_connections,
            connecting_connections,
            retired_connections,
            idle_connections,
            pending_requests,
            running_requests,
            workers,
            cleanup_jobs,
            failed_cleanup,
            metadata_bytes,
            control_owners
        );
    } else {
        result
            .unavailable
            .push("provider-pools-no-retained-owner".into());
    }
    if let Some(io) = value.io {
        counts!(
            "io_",
            io,
            calls,
            occupied_running_slots,
            queued_calls,
            staged_bytes,
            result_bytes,
            buffers,
            streams,
            metadata_bytes
        );
    } else {
        result
            .unavailable
            .push("provider-io-no-retained-pool-owner".into());
    }
    result
        .counters
        .insert("audit_capture_dropped".into(), value.audit_capture_dropped);
    if value.streams_configured {
        stream_usage(&mut result, value.streams);
    }
    if let Some(audit) = value.audit {
        result.counters.insert(
            "audit_previous_session_loss_unknown".into(),
            u64::from(audit.previous_session_loss_unknown),
        );
        result
            .counters
            .insert("audit_closed".into(), u64::from(audit.closed));
        result.counters.insert(
            "audit_recovery_pending".into(),
            u64::from(audit.recovery_pending),
        );
        counts!(
            "audit_",
            audit,
            retained_records,
            retained_bytes,
            unknown_outcomes,
            dropped_observations,
            unavailable_events,
            pending_attempts,
            queued_operations,
            queued_bytes,
            reserved_records,
            reserved_bytes,
            query_owners,
            query_bytes,
            stage_bytes,
            node_metadata_maximum_bytes,
            node_metadata_reserved_bytes,
            node_metadata_fixed_reserved_bytes,
            node_metadata_transient_reserved_bytes,
            node_metadata_quarantined_reserved_bytes
        );
    } else {
        result.unavailable.push("audit-owner-not-configured".into());
    }
    result
}

fn stream_usage(
    result: &mut proto::CapabilityResourceUsage,
    usage: Option<latent_capabilities::broker::network::StreamNodeUsage>,
) {
    let Some(usage) = usage else {
        result
            .unavailable
            .push("outbound-streams-no-retained-observation".into());
        return;
    };
    // The final management counter slot belongs to opening reservations
    // while running and to the drain outcome after stop.
    if let Some(openings) = usage.opening_owners.filter(|&count| {
        !usage.stopped && {
            usage
                .owners
                .checked_sub(usage.connections)
                .is_some_and(|unconnected| count <= unconnected)
        }
    }) {
        result
            .counters
            .insert("stream_opening_owners".into(), openings as u64);
    }
    // This optional protobuf field is deliberately outside the fixed counter
    // map: older clients can ignore its tag, and missing observations stay absent.
    result.stream_quarantined_connections = usage
        .quarantined_connections
        .filter(|&count| count <= usage.owners && count <= usage.connections)
        .and_then(|count| u64::try_from(count).ok());
    result.stream_waiting_reads = usage
        .waiting_reads
        .filter(|&count| count <= usage.pending_operations && count <= usage.connections)
        .and_then(|count| u64::try_from(count).ok());
    result.stream_available_connection_slots = usage
        .available_connection_slots
        .filter(|&count| usage.configuration_epoch != 0 && (!usage.stopped || count == 0))
        .and_then(|count| u64::try_from(count).ok());
    if let Some(slots) = usage.admission.filter(|s| {
        (1..=32).contains(&s.maximum)
            && s.occupied <= s.peak
            && s.peak <= s.maximum
            && usage.retired_generations <= 8
            && s.retired <= usage.retired_generations * 32
            && result
                .stream_available_connection_slots
                .is_some_and(|n| n <= (s.maximum - s.occupied) as u64)
    }) {
        for (name, count) in [
            ("stream_connection_limit", slots.maximum as u64),
            ("stream_occupied_slots", slots.occupied as u64),
            ("stream_peak_slots", slots.peak as u64),
            ("stream_retired_slots", slots.retired as u64),
            ("stream_capacity_refusals", slots.capacity_refusals),
            ("stream_tenant_refusals", slots.tenant_refusals),
        ] {
            result.counters.insert(name.into(), count);
        }
        // A running provider with no connections has not drained. Do not
        // synthesize a positive result from occupancy or a missing registry.
        if let (true, Some(drained)) = (usage.stopped, usage.tracked_owners_drained) {
            if !drained
                || (slots.occupied == 0
                    && slots.retired == 0
                    && usage.owners == 0
                    && usage.connections == 0
                    && usage.pending_operations == 0
                    && usage.retained_chunks == 0
                    && usage.live_accepted_write_bytes == 0
                    && usage.live_delivered_read_bytes == 0
                    && result.stream_quarantined_connections == Some(0)
                    && result.stream_waiting_reads == Some(0))
            {
                result
                    .counters
                    .insert("stream_tracked_owners_drained".into(), u64::from(drained));
            }
        }
    }
    for (name, count) in [
        ("stream_configuration_epoch", usage.configuration_epoch),
        (
            "stream_retired_generations",
            usage.retired_generations as u64,
        ),
        ("stream_stopped", u64::from(usage.stopped)),
        ("stream_owners", usage.owners as u64),
        ("stream_connections", usage.connections as u64),
        ("stream_pending_operations", usage.pending_operations as u64),
        ("stream_retained_chunks", usage.retained_chunks as u64),
        ("stream_maintenance_owners", usage.maintenance_owners as u64),
        (
            "stream_live_accepted_write_bytes",
            usage.live_accepted_write_bytes,
        ),
        (
            "stream_live_delivered_read_bytes",
            usage.live_delivered_read_bytes,
        ),
    ] {
        result.counters.insert(name.into(), count);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tenant_memory_distinguishes_unavailable_from_idle_and_disabled() {
        let mut usage = domain::TenantUsage::default();
        assert!(!tenant_usage(usage)
            .counters
            .contains_key("session_memory_available"));
        usage.session_limit = Some(2);
        usage.runtime_roots = 1;
        usage.runtime_lifecycle = [1, 0, 1, 1, 0];
        let busy = tenant_usage(usage);
        assert_eq!(busy.counters["session_draining_roots"], 1);
        assert_eq!(busy.counters["session_stale_wake_roots"], 1);
        assert_eq!(busy.counters["session_retired_roots"], 0);
        assert_eq!(busy.counters["session_memory_available"], 0);
        assert!(!busy.counters.contains_key("session_native_reserved_bytes"));
        usage.session_memory = Some(Default::default());
        usage.outstanding_ledgers = Some(2);
        let idle = tenant_usage(usage);
        assert_eq!(idle.counters["outstanding_ledgers"], 2);
        assert_eq!(idle.counters["session_memory_available"], 1);
        assert_eq!(idle.counters["session_native_confirmed_bytes"], 0);
        assert_eq!(idle.counters["session_runtime_peak_sum_bytes"], 0);
        assert_eq!(idle.counters["session_pending_growth_bytes"], 0);
    }

    #[test]
    fn full_stream_observation_fits_the_existing_management_counter_limit() {
        use latent_capabilities::broker::network::{StreamAdmissionUsage, StreamNodeUsage};
        let mut current = domain::NodeUsage {
            broker: Default::default(),
            tenant_session_refusals: Some(0),
            session_capacity: Some((128, 127)),
            store_cleanup_reports: Some((u64::MAX, 1)),
            closed_runtime_refusals: Some([u64::MAX, 0, 0, 0, 2, 0, 0]),
            closed_runtime_peak_sums: Some([u64::MAX, 0, 0, 0, 4, 0, 8]),
            closed_runtime_lifecycle: Some([7, 5, 3, 1, u64::MAX]),
            retired_memory: Some([3, 2, 8192, 4096]),
            native_stacks: Some([2, 8192, 1, 4096]),
            runtime_roots: Some((0, [0; 7])),
            pools: Some(Default::default()),
            io: Some(Default::default()),
            streams_configured: true,
            streams: Some(StreamNodeUsage {
                configuration_epoch: 1,
                opening_owners: Some(0),
                available_connection_slots: Some(2),
                admission: Some(StreamAdmissionUsage {
                    maximum: 2,
                    occupied: 0,
                    peak: 2,
                    retired: 0,
                    capacity_refusals: 1,
                    tenant_refusals: 4,
                }),
                ..Default::default()
            }),
            audit_capture_dropped: 0,
            audit: Some(Default::default()),
        };
        let full = node_usage(&current);
        assert!(full.unavailable.is_empty());
        assert_eq!(full.counters["stream_peak_slots"], 2);
        assert_eq!(full.counters["stream_opening_owners"], 0);
        assert_eq!(full.counters["broker_store_reuse_reports"], u64::MAX);
        assert_eq!(full.counters["broker_store_quarantine_reports"], 1);
        assert_eq!(
            full.counters["closed_runtime_tasks_refused_roots"],
            u64::MAX
        );
        assert_eq!(full.counters["closed_runtime_timers_refused_roots"], 2);
        assert_eq!(full.counters["broker_session_limit"], 128);
        assert_eq!(full.counters["broker_reusable_session_slots"], 127);
        assert_eq!(full.counters["closed_runtime_tasks_peak_sum"], u64::MAX);
        assert_eq!(full.counters["closed_runtime_timers_peak_sum"], 4);
        assert_eq!(full.counters["closed_runtime_native_owners_peak_sum"], 8);
        assert_eq!(full.counters["broker_stack_maps"], 2);
        assert_eq!(full.counters["broker_stack_mapped_bytes"], 8192);
        assert_eq!(full.counters["broker_stack_unmaps"], 1);
        assert_eq!(full.counters["broker_stack_unmapped_bytes"], 4096);
        assert_eq!(full.counters["closed_runtime_stale_wake_roots"], 3);
        assert_eq!(full.counters["closed_runtime_retire_blocked_roots"], 1);
        assert_eq!(full.counters["closed_runtime_retired_roots"], u64::MAX);
        assert_eq!(full.counters["broker_memory_registered"], 3);
        assert_eq!(full.counters["broker_memory_released"], 2);
        assert_eq!(full.counters["broker_native_reserved_peak_sum"], 8192);
        assert_eq!(full.counters["broker_native_confirmed_peak_sum"], 4096);
        assert_eq!(full.counters.len(), 112);
        assert!(full.counters.capacity() <= 112);
        assert!(!full.counters.contains_key("stream_tracked_owners_drained"));
        let streams = current.streams.as_mut().unwrap();
        streams.stopped = true;
        streams.available_connection_slots = Some(0);
        streams.tracked_owners_drained = Some(false);
        let stopped = node_usage(&current);
        assert_eq!(stopped.counters.len(), 112);
        assert!(stopped.counters.capacity() <= 112);
        assert_eq!(stopped.counters["stream_tracked_owners_drained"], 0);
        assert!(!stopped.counters.contains_key("stream_opening_owners"));
        current.streams.as_mut().unwrap().tracked_owners_drained = None;
        assert_eq!(node_usage(&current).counters.len(), 111);
    }

    #[test]
    fn audit_byte_ownership_and_recovery_remain_visible_after_record_refund() {
        let mut usage = domain::NodeUsage {
            broker: Default::default(),
            tenant_session_refusals: None,
            session_capacity: None,
            store_cleanup_reports: None,
            closed_runtime_refusals: None,
            closed_runtime_peak_sums: None,
            closed_runtime_lifecycle: None,
            retired_memory: None,
            native_stacks: None,
            runtime_roots: Some((1, [1, 2, 3, 4, 5, 6, 7])),
            pools: None,
            io: None,
            streams_configured: false,
            streams: None,
            audit_capture_dropped: 0,
            audit: Some(latent_audit::AuditSnapshot {
                retained_records: 4096,
                retained_bytes: 4_299_161,
                unknown_outcomes: 2,
                previous_session_loss_unknown: true,
                queued_bytes: 16 * 1024,
                stage_bytes: 68 * 1024,
                node_metadata_maximum_bytes: 8 * 1024 * 1024,
                node_metadata_reserved_bytes: 10 * 1024,
                node_metadata_fixed_reserved_bytes: 8 * 1024,
                node_metadata_transient_reserved_bytes: 2 * 1024,
                node_metadata_quarantined_reserved_bytes: 4 * 1024,
                recovery_pending: true,
                ..Default::default()
            }),
        };
        let encoded = node_usage(&usage);
        assert_eq!(encoded.counters["runtime_roots"], 1);
        assert_eq!(encoded.counters["runtime_timers"], 5);
        assert_eq!(encoded.counters["runtime_native_owners"], 7);
        assert!(!encoded
            .unavailable
            .contains(&"outbound-streams-no-retained-observation".into()));
        assert!(!encoded
            .counters
            .keys()
            .any(|key| key.starts_with("stream_")));
        assert_eq!(encoded.counters["audit_retained_records"], 4096);
        assert_eq!(encoded.counters["audit_retained_bytes"], 4_299_161);
        assert_eq!(encoded.counters["audit_unknown_outcomes"], 2);
        assert_eq!(encoded.counters["audit_previous_session_loss_unknown"], 1);
        assert_eq!(encoded.counters["audit_queued_operations"], 0);
        assert_eq!(encoded.counters["audit_reserved_records"], 0);
        assert_eq!(encoded.counters["audit_reserved_bytes"], 0);
        assert_eq!(encoded.counters["audit_queued_bytes"], 16 * 1024);
        assert_eq!(encoded.counters["audit_stage_bytes"], 68 * 1024);
        assert_eq!(encoded.counters["audit_recovery_pending"], 1);
        assert_eq!(encoded.counters["broker_metadata_bytes"], 0);
        assert_eq!(
            encoded.counters["audit_node_metadata_maximum_bytes"],
            8 * 1024 * 1024
        );
        assert_eq!(
            encoded.counters["audit_node_metadata_reserved_bytes"],
            10 * 1024
        );
        assert_eq!(
            encoded.counters["audit_node_metadata_fixed_reserved_bytes"],
            8 * 1024
        );
        assert_eq!(
            encoded.counters["audit_node_metadata_transient_reserved_bytes"],
            2 * 1024
        );
        assert_eq!(
            encoded.counters["audit_node_metadata_quarantined_reserved_bytes"],
            4 * 1024
        );
        usage.audit = Some(latent_audit::AuditSnapshot::default());
        let idle = node_usage(&usage);
        for name in [
            "audit_queued_bytes",
            "audit_stage_bytes",
            "audit_recovery_pending",
            "audit_node_metadata_reserved_bytes",
            "audit_node_metadata_fixed_reserved_bytes",
            "audit_node_metadata_transient_reserved_bytes",
            "audit_node_metadata_quarantined_reserved_bytes",
        ] {
            assert_eq!(idle.counters[name], 0);
        }
        usage.audit = None;
        let unavailable = node_usage(&usage);
        assert!(unavailable
            .unavailable
            .contains(&"audit-owner-not-configured".into()));
        assert!(!unavailable.counters.contains_key("audit_queued_bytes"));
        usage.streams_configured = true;
        let retired = node_usage(&usage);
        assert!(retired
            .unavailable
            .contains(&"outbound-streams-no-retained-observation".into()));
        assert!(!retired
            .counters
            .keys()
            .any(|key| key.starts_with("stream_")));
        assert!(retired.stream_quarantined_connections.is_none());
        assert!(retired.stream_waiting_reads.is_none());
        // A custom or older invoker may provide aggregate usage without a
        // quarantine observation; the wire must not fabricate zero for it.
        usage.streams = Some(Default::default());
        let partial = node_usage(&usage);
        assert!(partial.stream_quarantined_connections.is_none());
        assert!(partial.stream_waiting_reads.is_none());
        assert!(partial.stream_available_connection_slots.is_none());
        usage.streams = Some(latent_capabilities::broker::network::StreamNodeUsage {
            configuration_epoch: 2,
            available_connection_slots: Some(0),
            owners: 4,
            connections: 3,
            waiting_reads: Some(1),
            pending_operations: 1,
            quarantined_connections: Some(2),
            ..Default::default()
        });
        let observed = node_usage(&usage);
        assert_eq!(observed.stream_quarantined_connections, Some(2));
        assert_eq!(observed.counters["stream_owners"], 4);
        assert_eq!(observed.counters["stream_connections"], 3);
        assert_eq!(observed.stream_waiting_reads, Some(1));
        assert_eq!(observed.stream_available_connection_slots, Some(0));
        assert!(!observed.counters.contains_key("stream_connection_limit"));
        let slots = latent_capabilities::broker::network::StreamAdmissionUsage {
            maximum: 3,
            occupied: 2,
            peak: 3,
            retired: 0,
            capacity_refusals: u64::MAX,
            tenant_refusals: 1,
        };
        usage.streams.as_mut().unwrap().admission = Some(slots);
        let full = node_usage(&usage);
        assert_eq!(full.counters.len(), observed.counters.len() + 6);
        assert_eq!(full.counters["stream_capacity_refusals"], u64::MAX);
        assert_eq!(full.counters["stream_tenant_refusals"], 1);
        usage.streams.as_mut().unwrap().admission =
            Some(latent_capabilities::broker::network::StreamAdmissionUsage { peak: 1, ..slots });
        assert_eq!(node_usage(&usage).counters, observed.counters);
        // A custom invoker's inconsistent observation is omitted rather than
        // projected as zero or allowed to change the original totals.
        for (owners, connections) in [(1, 3), (4, 1)] {
            usage.streams = Some(latent_capabilities::broker::network::StreamNodeUsage {
                owners,
                connections,
                opening_owners: Some(4),
                quarantined_connections: Some(2),
                waiting_reads: Some(2),
                configuration_epoch: 2,
                stopped: true,
                available_connection_slots: Some(2),
                pending_operations: 1,
                ..Default::default()
            });
            let inconsistent = node_usage(&usage);
            assert!(!inconsistent.counters.contains_key("stream_opening_owners"));
            assert!(inconsistent.stream_quarantined_connections.is_none());
            assert!(inconsistent.stream_waiting_reads.is_none());
            assert!(inconsistent.stream_available_connection_slots.is_none());
            assert_eq!(inconsistent.counters["stream_owners"], owners as u64);
            assert_eq!(
                inconsistent.counters["stream_connections"],
                connections as u64
            );
        }
    }
}
