use super::{invalid_response, json, proto, Failure, Project, Tree, Value};
use crate::management::canonical_digest;
use std::collections::BTreeSet;

fn digest(value: &String, tree: &mut Tree) -> Result<(), Failure> {
    tree.text(value, 71)?;
    if !canonical_digest(value) {
        return Err(invalid_response());
    }
    Ok(())
}

fn identity(value: &String, tree: &mut Tree, maximum: usize) -> Result<(), Failure> {
    tree.text(value, maximum)?;
    if value.is_empty() || !value.is_ascii() {
        return Err(invalid_response());
    }
    Ok(())
}

fn state(value: &str) -> bool {
    matches!(
        value,
        "configured-current"
            | "policy-changed-or-revoked"
            | "provider-unavailable"
            | "publication-unavailable"
            | "route-changed-or-unavailable"
            | "inspection-indeterminate"
    )
}

impl Project for proto::CapabilityInspectionRevision {
    fn validate(&self, tree: &mut Tree) -> Result<(), Failure> {
        tree.message::<Self>()?;
        identity(&self.deployment_id, tree, 256)?;
        identity(&self.revision_id, tree, 128)?;
        digest(&self.component_digest, tree)?;
        if let Some(publication) = &self.publication_id {
            identity(publication, tree, 83)?;
            publication
                .parse::<latent_core::PublicationId>()
                .map_err(|_| invalid_response())?;
        }
        if !self
            .revision_id
            .strip_prefix("revision-v1:")
            .is_some_and(canonical_digest)
        {
            return Err(invalid_response());
        }
        Ok(())
    }
    fn project(self) -> Value {
        json!({"deploymentId":self.deployment_id,"revisionId":self.revision_id,
            "componentDigest":self.component_digest,"publicationId":self.publication_id,
            "routeGeneration":self.route_generation.to_string(),"catalogTransaction":self.catalog_transaction.to_string()})
    }
}

impl Project for proto::CapabilityInspectionPolicy {
    fn validate(&self, tree: &mut Tree) -> Result<(), Failure> {
        tree.message::<Self>()?;
        identity(&self.id, tree, 256)?;
        digest(&self.digest, tree)?;
        if self.revision == 0 {
            return Err(invalid_response());
        }
        Ok(())
    }
    fn project(self) -> Value {
        json!({"id":self.id,"revision":self.revision.to_string(),"digest":self.digest})
    }
}

impl Project for proto::CapabilityBindingInspection {
    fn validate(&self, tree: &mut Tree) -> Result<(), Failure> {
        tree.message::<Self>()?;
        if let Some(value) = &self.definition_digest {
            digest(value, tree)?;
        }
        self.provider_binding
            .as_ref()
            .ok_or_else(invalid_response)?
            .validate(tree)?;
        tree.sequence(&self.policies, 8)?;
        let mut ids = BTreeSet::new();
        for policy in &self.policies {
            policy.validate(tree)?;
            if !ids.insert(&policy.id) {
                return Err(invalid_response());
            }
        }
        identity(&self.provider_profile, tree, 128)?;
        digest(&self.provider_configuration_digest, tree)?;
        tree.text(&self.state, 64)?;
        if self.provider_configuration_epoch == 0 || !state(&self.state) {
            return Err(invalid_response());
        }
        Ok(())
    }
    fn project(self) -> Value {
        json!({"definitionDigest":self.definition_digest,"providerBinding":self.provider_binding.map(Project::project),
            "policies":self.policies.into_iter().map(Project::project).collect::<Vec<_>>(),
            "providerProfile":self.provider_profile,"providerConfigurationDigest":self.provider_configuration_digest,
            "providerConfigurationEpoch":self.provider_configuration_epoch.to_string(),"state":self.state})
    }
}

impl Project for proto::CapabilityDescriptor {
    fn validate(&self, tree: &mut Tree) -> Result<(), Failure> {
        tree.message::<Self>()?;
        identity(&self.id, tree, 128)?;
        identity(&self.contract, tree, 128)?;
        identity(&self.provider, tree, 128)?;
        tree.sequence(&self.operations, 128)?;
        let mut operations = BTreeSet::new();
        for operation in &self.operations {
            identity(operation, tree, 64)?;
            if !operations.insert(operation) {
                return Err(invalid_response());
            }
        }
        let inspection = self.inspection.as_ref().ok_or_else(invalid_response)?;
        inspection.validate(tree)?;
        if self.id != self.contract
            || self.provider != inspection.provider_profile
            || !self.attributes.is_empty()
        {
            return Err(invalid_response());
        }
        Ok(())
    }
    fn project(self) -> Value {
        json!({"id":self.id,"contract":self.contract,"provider":self.provider,"operations":self.operations,
            "inspection":self.inspection.map(Project::project)})
    }
}

fn validate_stream_status(usage: &proto::CapabilityResourceUsage) -> Result<(), Failure> {
    if let Some(&count) = usage.counters.get("stream_opening_owners") {
        let unconnected = usage
            .counters
            .get("stream_owners")
            .and_then(|owners| owners.checked_sub(*usage.counters.get("stream_connections")?));
        if usage.scope != "node"
            || usage.counters.get("stream_stopped") != Some(&0)
            || unconnected.is_none_or(|limit| count > limit)
        {
            return Err(invalid_response());
        }
    }
    if let Some(&drained) = usage.counters.get("stream_tracked_owners_drained") {
        if usage.scope != "node"
            || drained > 1
            || usage.counters.get("stream_stopped") != Some(&1)
            || usage.stream_available_connection_slots != Some(0)
            || !usage.counters.contains_key("stream_connection_limit")
            || drained == 1
                && (usage.stream_quarantined_connections != Some(0)
                    || usage.stream_waiting_reads != Some(0)
                    || [
                        "stream_occupied_slots",
                        "stream_retired_slots",
                        "stream_owners",
                        "stream_connections",
                        "stream_pending_operations",
                        "stream_retained_chunks",
                        "stream_live_accepted_write_bytes",
                        "stream_live_delivered_read_bytes",
                    ]
                    .iter()
                    .any(|key| usage.counters.get(*key) != Some(&0)))
        {
            return Err(invalid_response());
        }
    }
    if let Some(slots) = usage.stream_available_connection_slots {
        if usage.scope != "node"
            || usage
                .counters
                .get("stream_configuration_epoch")
                .is_none_or(|epoch| *epoch == 0)
            || !matches!(
                (usage.counters.get("stream_stopped"), slots),
                (Some(0), _) | (Some(1), 0)
            )
            || usage
                .unavailable
                .iter()
                .any(|value| value == "outbound-streams-no-retained-observation")
        {
            return Err(invalid_response());
        }
    }
    for (observed, limit) in [
        (usage.stream_quarantined_connections, "stream_owners"),
        (usage.stream_waiting_reads, "stream_pending_operations"),
    ] {
        let Some(count) = observed else { continue };
        if usage.scope != "node"
            || usage
                .unavailable
                .iter()
                .any(|value| value == "outbound-streams-no-retained-observation")
            || usage
                .counters
                .get(limit)
                .is_none_or(|maximum| count > *maximum)
            || usage
                .counters
                .get("stream_connections")
                .is_none_or(|connections| count > *connections)
        {
            return Err(invalid_response());
        }
    }
    Ok(())
}

impl Project for proto::CapabilityResourceUsage {
    fn validate(&self, tree: &mut Tree) -> Result<(), Failure> {
        tree.message::<Self>()?;
        if !matches!(self.scope.as_str(), "tenant" | "node")
            || self.counters.len() > 112
            || self.counters.contains_key("broker_store_reuse_reports")
                != self
                    .counters
                    .contains_key("broker_store_quarantine_reports")
            || self.counters.capacity() > 112
        {
            return Err(invalid_response());
        }
        validate_broker_counters(self)?;
        tree.charge(
            self.counters.len(),
            self.counters.capacity().saturating_mul(64),
        )?;
        for key in self.counters.keys() {
            identity(key, tree, 64)?;
            if !usage_key(&self.scope, key) {
                return Err(invalid_response());
            }
        }
        tree.sequence(&self.unavailable, 4)?;
        for value in &self.unavailable {
            identity(value, tree, 64)?;
            if !matches!(
                value.as_str(),
                "provider-pools-no-retained-owner"
                    | "provider-io-no-retained-pool-owner"
                    | "audit-owner-not-configured"
                    | "outbound-streams-no-retained-observation"
            ) {
                return Err(invalid_response());
            }
        }
        validate_stream_admission(self)?;
        validate_stream_status(self)?;
        if self.scope == "tenant" {
            let expected = match (
                self.counters.get("session_limit"),
                self.counters.get("occupied_session_slots"),
            ) {
                (None, None) => 10,
                (Some(limit), Some(held)) if (1..=128).contains(limit) && held <= limit => {
                    12 + usize::from(self.counters.contains_key("outstanding_ledgers"))
                }
                _ => return Err(invalid_response()),
            };
            let runtime = tenant_runtime_fields(&self.counters)?;
            let memory = tenant_memory_fields(&self.counters)?;
            if self.counters.len() != expected + runtime + memory
                || !self.unavailable.is_empty()
                || self.stream_quarantined_connections.is_some()
            {
                return Err(invalid_response());
            }
        }
        Ok(())
    }
    fn project(self) -> Value {
        let mut result = json!({"scope":self.scope,"counters":self.counters.into_iter()
            .map(|(key,value)| (key,value.to_string())).collect::<std::collections::BTreeMap<_,_>>(),
            "unavailable":self.unavailable});
        if let Some(count) = self.stream_quarantined_connections {
            result["streamQuarantinedConnections"] = json!(count.to_string());
        }
        if let Some(count) = self.stream_waiting_reads {
            result["streamWaitingReads"] = json!(count.to_string());
        }
        if let Some(count) = self.stream_available_connection_slots {
            result["streamAvailableConnectionSlots"] = json!(count.to_string());
        }
        result
    }
}

const STREAM_ADMISSION: [&str; 6] = [
    "stream_connection_limit",
    "stream_occupied_slots",
    "stream_peak_slots",
    "stream_retired_slots",
    "stream_capacity_refusals",
    "stream_tenant_refusals",
];

fn validate_stream_admission(usage: &proto::CapabilityResourceUsage) -> Result<(), Failure> {
    let fields = STREAM_ADMISSION.map(|key| usage.counters.get(key).copied());
    if fields.iter().all(Option::is_none) {
        return Ok(());
    }
    let [Some(max), Some(held), Some(peak), Some(retired), Some(_), Some(_)] = fields else {
        return Err(invalid_response());
    };
    let generations = *usage
        .counters
        .get("stream_retired_generations")
        .ok_or_else(invalid_response)?;
    let available = usage
        .stream_available_connection_slots
        .ok_or_else(invalid_response)?;
    if !(1..=32).contains(&max)
        || held > peak
        || peak > max
        || available > max - held
        || generations > 8
        || retired > generations * 32
    {
        return Err(invalid_response());
    }
    Ok(())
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

const SESSION_BYTES: [&str; 4] = [
    "session_native_reserved_bytes",
    "session_native_confirmed_bytes",
    "session_runtime_peak_sum_bytes",
    "session_pending_growth_bytes",
];

fn tenant_memory_fields(
    counters: &std::collections::HashMap<String, u64>,
) -> Result<usize, Failure> {
    let fields = SESSION_BYTES
        .iter()
        .filter(|&&key| counters.contains_key(key))
        .count();
    // Older nodes omit the entire group. A busy ledger reports only availability.
    match counters.get("session_memory_available") {
        None if fields == 0 => Ok(0),
        _ if !counters.contains_key("session_limit") => Err(invalid_response()),
        Some(0) if fields == 0 => Ok(1),
        Some(1)
            if fields == SESSION_BYTES.len()
                && counters["session_native_confirmed_bytes"]
                    <= counters["session_native_reserved_bytes"] =>
        {
            Ok(1 + fields)
        }
        _ => Err(invalid_response()),
    }
}

fn tenant_runtime_fields(
    counters: &std::collections::HashMap<String, u64>,
) -> Result<usize, Failure> {
    let Some(&roots) = counters.get("runtime_roots") else {
        return if counters.keys().any(|key| key.starts_with("runtime_")) {
            Err(invalid_response())
        } else {
            Ok(0)
        };
    };
    if roots > 128
        || roots > *counters.get("sessions").ok_or_else(invalid_response)?
        || !counters.contains_key("session_limit")
    {
        return Err(invalid_response());
    }
    let mut sum = 0;
    let mut refusals = 0;
    for key in RUNTIME_KEYS {
        if let Some(&refused) = counters.get(&format!("{key}_refused_roots")) {
            if refused > roots {
                return Err(invalid_response());
            }
            refusals += 1;
        }
        let current = *counters.get(key).ok_or_else(invalid_response)?;
        let peak = *counters
            .get(&format!("{key}_max_root_peak"))
            .ok_or_else(invalid_response)?;
        // A bucket's current count and peak come from one atomic read.
        // Separate buckets can change between reads.
        if peak > 8192 || (roots == 0 && peak != 0) || current > peak * roots {
            return Err(invalid_response());
        }
        sum += peak;
    }
    if sum > 8192 * roots || (refusals != 0 && refusals != RUNTIME_KEYS.len()) {
        return Err(invalid_response());
    }
    let mut events = 0;
    for key in SESSION_EVENTS {
        if let Some(&count) = counters.get(key) {
            if count > roots {
                return Err(invalid_response());
            }
            events += 1;
        }
    }
    if events != 0 && events != SESSION_EVENTS.len() {
        return Err(invalid_response());
    }
    let pressure = tenant_pressure_fields(counters, roots)?;
    Ok(1 + 2 * RUNTIME_KEYS.len() + refusals + events + pressure)
}

fn tenant_pressure_fields(
    counters: &std::collections::HashMap<String, u64>,
    roots: u64,
) -> Result<usize, Failure> {
    let mut fields = 0;
    let mut limits = 0;
    for key in RUNTIME_KEYS {
        let pair = (
            counters.get(&format!("{key}_limit_sum")),
            counters.get(&format!("{key}_full_roots")),
        );
        let (limit, full) = match pair {
            (None, None) => continue,
            (Some(&limit), Some(&full)) => (limit, full),
            _ => return Err(invalid_response()),
        };
        let current = counters[key];
        let peak = counters[&format!("{key}_max_root_peak")];
        // Every non-full tree leaves at least one unused slot in this bucket.
        if limit > roots * 8192
            || full > roots
            || limit < peak
            || limit < current
            || limit - current < roots - full
            || (full == roots && limit != current)
        {
            return Err(invalid_response());
        }
        fields += 2;
        limits += limit;
    }
    if fields != 0 && (fields != 2 * RUNTIME_KEYS.len() || limits < roots || limits > roots * 8192)
    {
        return Err(invalid_response());
    }
    Ok(fields)
}

fn validate_broker_counters(usage: &proto::CapabilityResourceUsage) -> Result<(), Failure> {
    let c = &usage.counters;
    match (
        c.get("broker_memory_registered"),
        c.get("broker_memory_released"),
        c.get("broker_native_reserved_peak_sum"),
        c.get("broker_native_confirmed_peak_sum"),
    ) {
        (None, None, None, None) => {}
        (Some(registered), Some(released), Some(reserved), Some(confirmed))
            if released <= registered && confirmed <= reserved => {}
        _ => return Err(invalid_response()),
    }
    match (
        c.get("broker_stack_maps"),
        c.get("broker_stack_mapped_bytes"),
        c.get("broker_stack_unmaps"),
        c.get("broker_stack_unmapped_bytes"),
    ) {
        (None, None, None, None) => {}
        (Some(maps), Some(bytes), Some(unmaps), Some(released))
            if unmaps <= maps && released <= bytes => {}
        _ => return Err(invalid_response()),
    }
    match (
        usage.counters.get("broker_session_limit"),
        usage.counters.get("broker_reusable_session_slots"),
    ) {
        (None, None) => {}
        (Some(limit), Some(slots)) if (1..=4096).contains(limit) && slots <= limit => {}
        _ => return Err(invalid_response()),
    }
    let events = LIFECYCLE_KEYS
        .iter()
        .filter(|key| c.contains_key(**key))
        .count();
    if events != 0 && (events != LIFECYCLE_KEYS.len() || !c.contains_key("runtime_roots")) {
        return Err(invalid_response());
    }
    for suffix in ["_refused_roots", "_peak_sum"] {
        let closed = usage
            .counters
            .keys()
            .filter(|key| key.starts_with("closed_runtime_") && key.ends_with(suffix))
            .count();
        if closed != 0
            && (closed != RUNTIME_KEYS.len() || !usage.counters.contains_key("runtime_roots"))
        {
            return Err(invalid_response());
        }
    }
    Ok(())
}

fn usage_key(scope: &str, key: &str) -> bool {
    if SESSION_EVENTS.contains(&key) {
        return scope == "tenant";
    }
    if LIFECYCLE_KEYS.contains(&key) {
        return scope == "node";
    }
    if let Some(kind) = key.strip_prefix("closed_").and_then(|k| {
        k.strip_suffix("_refused_roots")
            .or_else(|| k.strip_suffix("_peak_sum"))
    }) {
        return scope == "node" && RUNTIME_KEYS.contains(&kind);
    }
    if key.starts_with("runtime_") {
        return key == "runtime_roots"
            || RUNTIME_KEYS.contains(&key)
            || (scope == "tenant"
                && key
                    .strip_suffix("_max_root_peak")
                    .or_else(|| key.strip_suffix("_full_roots"))
                    .or_else(|| key.strip_suffix("_limit_sum"))
                    .or_else(|| key.strip_suffix("_refused_roots"))
                    .is_some_and(|base| RUNTIME_KEYS.contains(&base)));
    }
    if scope == "tenant" {
        return SESSION_BYTES.contains(&key)
            || matches!(
                key,
                "sessions"
                    | "session_memory_available"
                    | "outstanding_ledgers"
                    | "retired_sessions_with_resources"
                    | "session_limit"
                    | "occupied_session_slots"
                    | "handles"
                    | "calls"
                    | "waiting"
                    | "results"
                    | "reserved_buffer_bytes"
                    | "live_children"
                    | "delegated_memory_bytes"
                    | "ledgers_without_delegation"
            );
    }
    node_usage_key(key)
}

fn node_usage_key(key: &str) -> bool {
    if let Some(suffix) = key.strip_prefix("broker_") {
        return matches!(
            suffix,
            "providers"
                | "plans"
                | "tenant_session_refusals"
                | "session_limit"
                | "reusable_session_slots"
                | "store_reuse_reports"
                | "store_quarantine_reports"
                | "stack_maps"
                | "memory_registered"
                | "memory_released"
                | "native_reserved_peak_sum"
                | "native_confirmed_peak_sum"
                | "stack_mapped_bytes"
                | "stack_unmaps"
                | "stack_unmapped_bytes"
                | "sessions"
                | "handles"
                | "calls"
                | "results"
                | "metadata_bytes"
                | "buffer_bytes"
        );
    }
    if let Some(suffix) = key.strip_prefix("pool_") {
        return matches!(
            suffix,
            "closed"
                | "control_failed"
                | "configurations"
                | "retained_configurations"
                | "clients"
                | "connections"
                | "active_connections"
                | "connecting_connections"
                | "retired_connections"
                | "idle_connections"
                | "pending_requests"
                | "running_requests"
                | "workers"
                | "cleanup_jobs"
                | "failed_cleanup"
                | "metadata_bytes"
                | "control_owners"
        );
    }
    if let Some(suffix) = key.strip_prefix("io_") {
        return matches!(
            suffix,
            "calls"
                | "occupied_running_slots"
                | "queued_calls"
                | "staged_bytes"
                | "result_bytes"
                | "buffers"
                | "streams"
                | "metadata_bytes"
        );
    }
    if let Some(suffix) = key.strip_prefix("audit_") {
        return audit_usage_key(suffix);
    }
    if let Some(suffix) = key.strip_prefix("stream_") {
        return STREAM_ADMISSION.contains(&key)
            || matches!(
                suffix,
                "configuration_epoch"
                    | "retired_generations"
                    | "stopped"
                    | "tracked_owners_drained"
                    | "owners"
                    | "opening_owners"
                    | "connections"
                    | "pending_operations"
                    | "retained_chunks"
                    | "maintenance_owners"
                    | "live_accepted_write_bytes"
                    | "live_delivered_read_bytes"
            );
    }
    false
}

fn audit_usage_key(suffix: &str) -> bool {
    matches!(
        suffix,
        "capture_dropped"
            | "retained_records"
            | "retained_bytes"
            | "unknown_outcomes"
            | "previous_session_loss_unknown"
            | "closed"
            | "dropped_observations"
            | "unavailable_events"
            | "pending_attempts"
            | "queued_operations"
            | "queued_bytes"
            | "reserved_records"
            | "reserved_bytes"
            | "query_owners"
            | "query_bytes"
            | "recovery_pending"
            | "stage_bytes"
            | "node_metadata_maximum_bytes"
            | "node_metadata_reserved_bytes"
            | "node_metadata_fixed_reserved_bytes"
            | "node_metadata_transient_reserved_bytes"
            | "node_metadata_quarantined_reserved_bytes"
    )
}

impl Project for proto::ListCapabilitiesResponse {
    fn validate(&self, tree: &mut Tree) -> Result<(), Failure> {
        tree.message::<Self>()?;
        tree.sequence(&self.capabilities, 128)?;
        let mut ids = BTreeSet::new();
        for entry in &self.capabilities {
            entry.validate(tree)?;
            if !ids.insert(&entry.id) {
                return Err(invalid_response());
            }
        }
        self.revision
            .as_ref()
            .ok_or_else(invalid_response)?
            .validate(tree)?;
        self.page
            .as_ref()
            .ok_or_else(invalid_response)?
            .validate(tree)?;
        let tenant = self.tenant_usage.as_ref().ok_or_else(invalid_response)?;
        tenant.validate(tree)?;
        if tenant.scope != "tenant"
            || !matches!(
                self.state.as_str(),
                "compiled-plan" | "binding-plan-unavailable"
            )
            || (self.state == "binding-plan-unavailable" && !self.capabilities.is_empty())
        {
            return Err(invalid_response());
        }
        if let Some(node) = &self.node_usage {
            node.validate(tree)?;
            if node.scope != "node" {
                return Err(invalid_response());
            }
        }
        Ok(())
    }
    fn project(self) -> Value {
        json!({"capabilities":self.capabilities.into_iter().map(Project::project).collect::<Vec<_>>(),
            "revision":self.revision.map(Project::project),"nextPageToken":self.page.and_then(|value| value.next_page_token),
            "tenantUsage":self.tenant_usage.map(Project::project),"nodeUsage":self.node_usage.map(Project::project),
            "state":self.state,"executionPermission":false})
    }
}

impl Project for proto::ExplainCapabilityGrantResponse {
    fn validate(&self, tree: &mut Tree) -> Result<(), Failure> {
        tree.message::<Self>()?;
        tree.sequence(&self.reasons, 1)?;
        let reason = self.reasons.first().ok_or_else(invalid_response)?;
        tree.text(reason, 64)?;
        if self.allowed != (reason == "policy-allows-subject-to-live-admission")
            || !(state(reason)
                || matches!(
                    reason.as_str(),
                    "policy-allows-subject-to-live-admission"
                        | "binding-plan-unavailable"
                        | "capability-not-imported"
                        | "policy-denied"
                ))
            || !self.policy_digest.is_empty()
            || self.obligations.len() != 3
            || self
                .obligations
                .get("live-admission-required")
                .map(String::as_str)
                != Some("true")
            || self
                .obligations
                .get("activation-budget-reserved")
                .map(String::as_str)
                != Some("false")
            || self.obligations.get("descriptive-only").map(String::as_str) != Some("true")
        {
            return Err(invalid_response());
        }
        self.revision
            .as_ref()
            .ok_or_else(invalid_response)?
            .validate(tree)?;
        if let Some(inspection) = &self.inspection {
            inspection.validate(tree)?;
        }
        if self.allowed && (self.inspection.is_none() || self.ceiling.is_none()) {
            return Err(invalid_response());
        }
        if !self.allowed && (self.requires_audit || self.ceiling.is_some()) {
            return Err(invalid_response());
        }
        if let Some(ceiling) = &self.ceiling {
            if ceiling.operations == 0
                || ceiling.operations > 1_000_000
                || ceiling.input_bytes > 64 * 1024 * 1024
                || ceiling.output_bytes > 64 * 1024 * 1024
                || ceiling.wall_time_millis == 0
                || ceiling.wall_time_millis > 300_000
            {
                return Err(invalid_response());
            }
        }
        Ok(())
    }
    fn project(self) -> Value {
        json!({"allowed":self.allowed,"reasons":self.reasons,"executionPermission":false,
            "revision":self.revision.map(Project::project),"inspection":self.inspection.map(Project::project),
            "requiresAudit":self.requires_audit,"ceiling":self.ceiling.map(|value| json!({
                "operations":value.operations,"inputBytes":value.input_bytes.to_string(),
                "outputBytes":value.output_bytes.to_string(),"wallTimeMillis":value.wall_time_millis.to_string()}))})
    }
}

#[cfg(test)]
mod tests {
    use super::{
        proto, usage_key, validate_stream_status, Project, Tree, LIFECYCLE_KEYS, RUNTIME_KEYS,
    };

    #[test]
    fn closed_runtime_refusals_are_a_complete_operator_sample() {
        let mut usage = proto::CapabilityResourceUsage {
            scope: "node".into(),
            ..Default::default()
        };
        let valid = |row: &proto::CapabilityResourceUsage| {
            row.validate(&mut Tree {
                nodes: 100,
                bytes: 65_536,
            })
            .is_ok()
        };
        usage.counters.insert("runtime_roots".into(), 0);
        for name in RUNTIME_KEYS {
            usage.counters.insert(name.into(), 0);
            if name != RUNTIME_KEYS[0] {
                assert!(!valid(&usage));
            }
            usage
                .counters
                .insert(format!("closed_{name}_refused_roots"), u64::MAX);
        }
        assert!(valid(&usage));
        for name in RUNTIME_KEYS {
            usage
                .counters
                .insert(format!("closed_{name}_peak_sum"), u64::MAX);
            assert_eq!(valid(&usage), name == RUNTIME_KEYS[RUNTIME_KEYS.len() - 1]);
        }
        assert!(!usage_key(
            "tenant",
            "closed_runtime_native_owners_peak_sum"
        ));
        for (index, key) in LIFECYCLE_KEYS.into_iter().enumerate() {
            assert!(!usage_key("tenant", key));
            usage.counters.insert(key.into(), u64::MAX);
            assert_eq!(valid(&usage), index + 1 == LIFECYCLE_KEYS.len());
        }
        usage.counters.remove("runtime_roots");
        assert!(!valid(&usage));
        assert!(!usage_key("tenant", "closed_runtime_tasks_refused_roots"));
        assert!(!usage_key("node", "closed_runtime_unknown_refused_roots"));
    }

    #[test]
    fn store_cleanup_reports_are_optional_paired_and_operator_only() {
        let mut usage = proto::CapabilityResourceUsage {
            scope: "node".into(),
            ..Default::default()
        };
        let valid = |row: &proto::CapabilityResourceUsage| {
            row.validate(&mut Tree {
                nodes: 100,
                bytes: 65_536,
            })
            .is_ok()
        };
        assert!(valid(&usage));
        usage
            .counters
            .insert("broker_store_reuse_reports".into(), u64::MAX);
        assert!(!valid(&usage));
        usage
            .counters
            .insert("broker_store_quarantine_reports".into(), 1);
        assert!(valid(&usage));
        usage.scope = "tenant".into();
        assert!(!valid(&usage));
    }

    #[test]
    fn operator_native_peaks_are_node_only_and_require_both_counts() {
        let mut usage = proto::CapabilityResourceUsage {
            scope: "node".into(),
            ..Default::default()
        };
        for (key, value) in [
            ("broker_memory_registered", 2),
            ("broker_memory_released", 1),
            ("broker_native_reserved_peak_sum", 8192),
            ("broker_native_confirmed_peak_sum", 4096),
        ] {
            assert!(!usage_key("tenant", key));
            assert!(usage_key("node", key));
            usage.counters.insert(key.into(), value);
            assert_eq!(
                super::validate_broker_counters(&usage).is_ok(),
                usage.counters.len() == 4
            );
        }
        usage.counters.insert("broker_memory_released".into(), 3);
        assert!(super::validate_broker_counters(&usage).is_err());
        usage.counters.insert("broker_memory_released".into(), 2);
        usage
            .counters
            .insert("broker_native_reserved_peak_sum".into(), 4095);
        assert!(super::validate_broker_counters(&usage).is_err());
    }

    #[test]
    fn operator_native_stack_metrics_require_the_whole_group() {
        let mut usage = proto::CapabilityResourceUsage {
            scope: "node".into(),
            ..Default::default()
        };
        let valid = |row: &proto::CapabilityResourceUsage| {
            row.validate(&mut Tree {
                nodes: 100,
                bytes: 65_536,
            })
            .is_ok()
        };
        for (key, value) in [
            ("broker_stack_maps", 2),
            ("broker_stack_mapped_bytes", 8192),
            ("broker_stack_unmaps", 1),
            ("broker_stack_unmapped_bytes", 4096),
        ] {
            assert!(!usage_key("tenant", key));
            usage.counters.insert(key.into(), value);
            assert_eq!(valid(&usage), usage.counters.len() == 4);
        }
        usage.counters.insert("broker_stack_unmaps".into(), 3);
        assert!(!valid(&usage));
        usage.counters.insert("broker_stack_unmaps".into(), 2);
        usage
            .counters
            .insert("broker_stack_unmapped_bytes".into(), 8193);
        assert!(!valid(&usage));
    }

    #[test]
    fn stream_openings_are_disjoint_from_connections_and_node_only() {
        let mut usage = proto::CapabilityResourceUsage {
            scope: "node".into(),
            ..Default::default()
        };
        let name = "stream_opening_owners";
        usage.counters.insert("stream_stopped".into(), 0);
        assert!(usage_key("node", name));
        assert!(!usage_key("tenant", name));
        usage.counters.insert(name.into(), 1);
        assert!(validate_stream_status(&usage).is_err());
        usage.counters.insert("stream_owners".into(), 3);
        usage.counters.insert("stream_connections".into(), 2);
        assert!(validate_stream_status(&usage).is_ok());
        usage.counters.insert("stream_stopped".into(), 1);
        assert!(validate_stream_status(&usage).is_err());
        usage.counters.insert("stream_stopped".into(), 0);
        usage.counters.insert(name.into(), 2);
        assert!(validate_stream_status(&usage).is_err());
        usage.counters.insert("stream_connections".into(), 4);
        assert!(validate_stream_status(&usage).is_err());
    }

    #[test]
    fn operator_session_capacity_is_paired_and_cannot_exceed_the_node_limit() {
        let mut usage = proto::CapabilityResourceUsage {
            scope: "node".into(),
            ..Default::default()
        };
        let valid = |row: &proto::CapabilityResourceUsage| {
            row.validate(&mut Tree {
                nodes: 100,
                bytes: 65_536,
            })
            .is_ok()
        };
        usage.counters.insert("broker_session_limit".into(), 2);
        assert!(!valid(&usage));
        for slots in [0, 1, 2, 3] {
            usage
                .counters
                .insert("broker_reusable_session_slots".into(), slots);
            assert_eq!(valid(&usage), slots <= 2);
        }
        usage.counters.remove("broker_session_limit");
        assert!(!valid(&usage));
        assert!(!usage_key("tenant", "broker_reusable_session_slots"));
    }

    fn tenant_base() -> proto::CapabilityResourceUsage {
        let mut usage = proto::CapabilityResourceUsage {
            scope: "tenant".into(),
            ..Default::default()
        };
        for key in [
            "sessions",
            "retired_sessions_with_resources",
            "handles",
            "calls",
            "waiting",
            "results",
            "reserved_buffer_bytes",
            "live_children",
            "delegated_memory_bytes",
            "ledgers_without_delegation",
        ] {
            usage.counters.insert(key.into(), 0);
        }
        usage
    }

    fn valid(row: &proto::CapabilityResourceUsage) -> bool {
        row.validate(&mut Tree {
            nodes: 100,
            bytes: 65_536,
        })
        .is_ok()
    }

    #[test]
    fn tenant_session_counters_are_optional_but_paired_and_bounded() {
        let mut usage = tenant_base();
        assert!(valid(&usage));
        usage.counters.insert("session_limit".into(), 1);
        assert!(!valid(&usage));
        usage.counters.insert("occupied_session_slots".into(), 1);
        assert!(valid(&usage));
        let mut sample = usage.clone();
        sample.counters.insert("outstanding_ledgers".into(), 2);
        assert!(valid(&sample));
        let mut legacy = tenant_base();
        legacy.counters.insert("outstanding_ledgers".into(), 1);
        assert!(!valid(&legacy));
        assert!(!super::usage_key("node", "outstanding_ledgers"));
        let memory = "session_memory_available";
        sample.counters.insert(memory.into(), 0);
        assert!(valid(&sample));
        sample.counters.insert(memory.into(), 1);
        assert!(!valid(&sample));
        for key in super::SESSION_BYTES {
            sample.counters.insert(key.into(), 8);
        }
        assert!(valid(&sample));
        sample
            .counters
            .insert("session_native_confirmed_bytes".into(), 9);
        assert!(!valid(&sample));
        sample
            .counters
            .insert("session_native_reserved_bytes".into(), 10);
        assert!(valid(&sample));
        sample.counters.insert(memory.into(), 0);
        assert!(!valid(&sample));
        sample.counters.remove(memory);
        assert!(!valid(&sample));
        assert!(!super::usage_key("node", memory));
    }

    fn tenant_root() -> proto::CapabilityResourceUsage {
        let mut usage = tenant_base();
        usage.counters.insert("session_limit".into(), 1);
        usage.counters.insert("occupied_session_slots".into(), 1);
        usage.counters.insert("sessions".into(), 1);
        usage.counters.insert("runtime_roots".into(), 1);
        assert!(!valid(&usage));
        for name in super::RUNTIME_KEYS {
            usage.counters.insert(name.into(), 0);
            usage.counters.insert(format!("{name}_max_root_peak"), 0);
        }
        usage.counters.insert("runtime_tasks".into(), 1);
        assert!(!valid(&usage));
        usage
            .counters
            .insert("runtime_tasks_max_root_peak".into(), 2);
        assert!(valid(&usage));
        usage
    }

    #[test]
    fn tenant_saturation_requires_complete_and_consistent_limits() {
        let mut pressure = tenant_root();
        for name in super::RUNTIME_KEYS {
            pressure.counters.insert(format!("{name}_limit_sum"), 0);
            pressure.counters.insert(format!("{name}_full_roots"), 1);
        }
        assert!(!valid(&pressure));
        pressure
            .counters
            .insert("runtime_tasks_limit_sum".into(), 2);
        assert!(!valid(&pressure));
        pressure
            .counters
            .insert("runtime_tasks_full_roots".into(), 0);
        assert!(valid(&pressure));
        pressure
            .counters
            .insert("runtime_tasks_limit_sum".into(), u64::MAX);
        assert!(!valid(&pressure));
        pressure
            .counters
            .insert("runtime_tasks_limit_sum".into(), 2);
        pressure.counters.remove("runtime_waits_full_roots");
        assert!(!valid(&pressure));
        assert!(!super::usage_key("node", "runtime_tasks_limit_sum"));
    }

    #[test]
    fn tenant_events_and_refusals_are_scoped_to_live_roots() {
        let mut usage = tenant_root();
        let mut events = usage.clone();
        for (index, key) in super::SESSION_EVENTS.into_iter().enumerate() {
            assert!(!super::usage_key("node", key));
            events.counters.insert(key.into(), 1);
            assert_eq!(valid(&events), index + 1 == super::SESSION_EVENTS.len());
        }
        events.counters.insert("session_draining_roots".into(), 2);
        assert!(!valid(&events));
        events.counters.remove("runtime_roots");
        assert!(!valid(&events));
        usage
            .counters
            .insert("runtime_timers_refused_roots".into(), 1);
        assert!(!valid(&usage));
        for name in super::RUNTIME_KEYS {
            usage.counters.insert(format!("{name}_refused_roots"), 1);
        }
        assert!(valid(&usage));
        usage
            .counters
            .insert("runtime_tasks_refused_roots".into(), 2);
        assert!(!valid(&usage));
        usage
            .counters
            .insert("runtime_tasks_refused_roots".into(), 0);
        usage
            .counters
            .insert("runtime_timers_max_root_peak".into(), 8192);
        assert!(!valid(&usage));
        usage
            .counters
            .insert("runtime_timers_max_root_peak".into(), 0);
        assert!(valid(&usage));
        usage.counters.insert("occupied_session_slots".into(), 2);
        assert!(!valid(&usage));
        usage.counters.insert("session_limit".into(), 129);
        assert!(!valid(&usage));
    }
}
