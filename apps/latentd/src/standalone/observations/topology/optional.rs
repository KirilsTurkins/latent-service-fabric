use super::{capacity, count, row, ResourceOwnership, Row};

pub(super) fn policy_rows(
    maximum_jobs: usize,
    active_jobs: usize,
    maximum_read_owners: usize,
    retained_read_owners: usize,
) -> [Row; capacity::POLICY_ROWS] {
    [
        row(
            "capability-policy-control-jobs",
            "command",
            ResourceOwnership::NodeFixed,
            count(maximum_jobs),
            Some(count(active_jobs)),
        ),
        row(
            "capability-policy-read-owners",
            "response-or-snapshot",
            ResourceOwnership::NodeFixed,
            count(maximum_read_owners + 4),
            Some(count(retained_read_owners)),
        ),
    ]
}

pub(super) fn http_rows(s: crate::standalone::http::HttpSnapshot) -> [Row; capacity::HTTP_ROWS] {
    [
        row(
            "http-listener",
            "listener",
            ResourceOwnership::NodeFixed,
            1,
            Some(u64::from(s.listener_alive)),
        ),
        row(
            "http-owner",
            "task",
            ResourceOwnership::NodeFixed,
            1,
            Some(u64::from(s.owner_alive)),
        ),
        row(
            "http-connections",
            "connection",
            ResourceOwnership::NodeFixed,
            count(s.maximum_connections),
            Some(count(s.connections)),
        ),
        row(
            "http-exchanges",
            "exchange",
            ResourceOwnership::NodeFixed,
            count(s.maximum_exchanges),
            Some(count(s.exchanges)),
        ),
        row(
            "http-buffer-reservations",
            "byte",
            ResourceOwnership::NodeFixed,
            count(s.maximum_buffer_bytes),
            Some(count(s.reserved_buffer_bytes)),
        ),
    ]
}

pub(super) fn state_storage_rows(
    limits: &latent_state::store_io::StoreIoLimits,
    observed: Option<latent_state::store_io::StoreIoSnapshot>,
    maximum_file_bytes: u64,
    file_bytes: Option<u64>,
    engine: &latent_state::embedded::StoreLimits,
    logical: Option<latent_state::embedded::StoreLogicalCapacity>,
) -> [Row; capacity::STATE_STORAGE_ROWS] {
    let recovery_queued = count(limits.recovery.map_or(0, |limit| limit.queued_jobs));
    let recovery_accepted = count(limits.recovery.map_or(0, |limit| limit.accepted_jobs));
    let recovery_bytes = limits.recovery.map_or(0, |limit| limit.retained_bytes);
    let ordinary_bytes = limits.retained_bytes - recovery_bytes;
    let owner = ResourceOwnership::NodeFixed;
    [
        row(
            "state-store-backing-file",
            "byte",
            owner,
            maximum_file_bytes,
            file_bytes,
        ),
        row(
            "state-store-logical-rows",
            "row",
            owner,
            count(engine.maximum_rows),
            logical.map(|s| count(s.rows)),
        ),
        row(
            "state-store-logical-bytes",
            "byte",
            owner,
            count(engine.maximum_logical_bytes),
            logical.map(|s| count(s.charged_bytes)),
        ),
        // The ordinary budget also includes the margin held back for pause.
        // Count occupied margin only once, including on legacy stores over
        // the ordinary threshold. Subtract active from configured for free space.
        row(
            "state-store-ordinary-row-budget",
            "row",
            owner,
            count(engine.maximum_rows),
            logical.map(|s| count(s.row_limit - s.ordinary_row_limit.saturating_sub(s.rows))),
        ),
        row(
            "state-store-ordinary-byte-budget",
            "byte",
            owner,
            count(engine.maximum_logical_bytes),
            logical.map(|s| {
                count(s.byte_limit - s.ordinary_byte_limit.saturating_sub(s.charged_bytes))
            }),
        ),
        row(
            "state-store-workers",
            "worker",
            owner,
            count(limits.workers),
            observed.map(|s| count(s.live_workers)),
        ),
        row(
            "state-store-ordinary-queue",
            "job",
            owner,
            count(limits.queued_jobs),
            observed.map(|s| count(s.queued - s.recovery_queued)),
        ),
        row(
            "state-store-recovery-queue",
            "job",
            owner,
            recovery_queued,
            observed.map(|s| count(s.recovery_queued)),
        ),
        row(
            "state-store-ordinary-accepted",
            "job",
            owner,
            count(limits.accepted_jobs),
            observed.map(|s| count(s.accepted - s.recovery_accepted)),
        ),
        row(
            "state-store-recovery-accepted",
            "job",
            owner,
            recovery_accepted,
            observed.map(|s| count(s.recovery_accepted)),
        ),
        row(
            "state-store-ordinary-retained-bytes",
            "byte",
            owner,
            ordinary_bytes,
            observed.map(|s| s.retained_bytes - s.recovery_retained_bytes),
        ),
        row(
            "state-store-recovery-retained-bytes",
            "byte",
            owner,
            recovery_bytes,
            observed.map(|s| s.recovery_retained_bytes),
        ),
    ]
}

pub(super) fn rollout_rows(
    maximum_queued_commands: usize,
    snapshot: latent_rollout::CoordinatorSnapshot,
) -> [Row; capacity::ROLLOUT_ROWS] {
    [
        row(
            "rollout-coordinator",
            "blocking-task",
            ResourceOwnership::NodeFixed,
            1,
            Some(u64::from(snapshot.worker_live)),
        ),
        row(
            "rollout-control-commands",
            "command",
            ResourceOwnership::NodeFixed,
            count(maximum_queued_commands.saturating_add(1)),
            Some(count(snapshot.queued_commands + snapshot.active_commands)),
        ),
    ]
}

pub(super) fn canary_rows(
    limits: latent_telemetry::Phase2CanaryOutcomeWindowConfig,
    snapshot: latent_telemetry::Phase2CanaryWindowSnapshot,
) -> [Row; capacity::CANARY_ROWS] {
    [
        row(
            "canary-observation-windows",
            "window",
            ResourceOwnership::NodeFixed,
            count(limits.maximum_series),
            Some(count(snapshot.tracked_series)),
        ),
        row(
            "canary-retained-samples",
            "sample",
            ResourceOwnership::NodeFixed,
            count(limits.maximum_total_samples),
            Some(count(snapshot.total_samples)),
        ),
        row(
            "canary-live-samples",
            "sample",
            ResourceOwnership::NodeFixed,
            count(limits.maximum_live_samples),
            Some(count(snapshot.live_samples)),
        ),
        row(
            "canary-snapshot-owners",
            "snapshot",
            ResourceOwnership::NodeFixed,
            count(limits.maximum_snapshot_owners),
            Some(count(snapshot.snapshot_owners)),
        ),
    ]
}
