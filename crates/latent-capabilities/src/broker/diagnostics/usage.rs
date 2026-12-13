use super::{busy, PlatformError};
use crate::broker::{ActivationCapabilityBroker, Kind};
use latent_core::TenantId;
use std::sync::atomic::Ordering;

/// Instantaneous ownership counters, not a transactionally consistent snapshot
/// or process RSS. Retained results survive the activation's session core.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct TenantUsage {
    pub sessions: usize,
    /// Includes original ledgers retained after the session core disappears.
    /// Absent if disabled or the bounded index could not attribute every owner.
    pub outstanding_ledgers: Option<usize>,
    /// Occupancy includes retained owners, even after the session core retired.
    pub occupied_session_slots: usize,
    pub session_limit: Option<usize>,
    /// Sum of direct charges on live session ledgers, only when every sample succeeded.
    pub session_memory: Option<latent_core::budget::SessionMemoryUsage>,
    /// Counts only roots owned by this tenant. Descendants share their root.
    pub runtime_roots: usize,
    pub runtime_reservations: [u64; 7],
    /// Independent root limits. Unused slots cannot move between trees.
    pub runtime_limit_sums: [u64; 7],
    /// Roots at their ceiling, including profiles that disable a bucket.
    pub runtime_full_roots: [u64; 7],
    /// Largest per-root high-water mark, never a sum of unrelated peaks.
    pub runtime_max_root_peaks: [u32; 7],
    pub runtime_refused_roots: [u64; 7],
    /// Roots still in this tenant's registry that have observed each lifecycle
    /// event. These flags overlap and disappear with the final session core.
    pub runtime_lifecycle: [u64; 5],
    pub retired_sessions_with_resources: usize,
    pub handles: usize,
    pub calls: usize,
    pub waiting: usize,
    pub results: usize,
    pub reserved_buffer_bytes: usize,
    pub live_children: usize,
    pub delegated_memory_bytes: u64,
    pub ledgers_without_delegation: usize,
}
#[derive(Debug)]
pub struct NodeUsage {
    pub broker: crate::broker::CapabilityBrokerSnapshot,
    /// Configured session slots and the subset still open to admission.
    pub session_capacity: Option<(usize, usize)>,
    pub tenant_session_refusals: Option<u64>,
    /// Cumulative post-Store decisions (reusable, quarantine), independent
    /// of the invocation result and any subsequent cell retirement.
    pub store_cleanup_reports: Option<(u64, u64)>,
    /// Closed root session cores that observed a capacity refusal, once
    /// per owner kind regardless of retries. No retained tenant identities.
    pub closed_runtime_refusals: Option<[u64; 7]>,
    /// Sum of each retired root's high water mark per reservation kind.
    /// A delta isolates a peak only when exactly one root retired.
    pub closed_runtime_peak_sums: Option<[u64; 7]>,
    /// Roots observing each event by final session release, in the order
    /// returned by ActivationBudget::root_runtime_lifecycle.
    pub closed_runtime_lifecycle: Option<[u64; 5]>,
    /// Closed ledgers, final releases and local memory peak sums in
    /// RetiredMemoryMetrics::snapshot order.
    pub retired_memory: Option<[u64; 4]>,
    /// Guarded stack mappings, mapped bytes, successful unmaps and unmapped bytes.
    pub native_stacks: Option<[u64; 4]>,
    /// Live, profiled session roots and their seven tree-wide owner counts.
    pub runtime_roots: Option<(usize, [u64; 7])>,
    pub pools: Option<crate::broker::pools::ProviderPoolSnapshot>,
    pub io: Option<crate::broker::io::IoSnapshot>,
    /// Installation is distinct from retaining a live physical observer. An
    /// HTTP-only node has no stream observation to report as unavailable.
    pub streams_configured: bool,
    pub streams: Option<crate::broker::network::StreamNodeUsage>,
    pub audit_capture_dropped: u64,
    pub audit: Option<latent_audit::AuditSnapshot>,
}
impl ActivationCapabilityBroker {
    pub fn inspect_tenant_usage(&self, tenant: &TenantId) -> Result<TenantUsage, PlatformError> {
        let _metadata = self.inner.counters.acquire(
            Kind::Metadata,
            self.inner.limits.maximum_sessions
                * std::mem::size_of::<crate::broker::session::RegistryEntry>(),
        )?;
        let registry = self.inner.sessions.try_lock().map_err(|_| busy())?;
        let outstanding_ledgers = if let Some(ledgers) = &self.inner.tenant_ledgers {
            use sha2::{Digest, Sha256};
            let key = Sha256::digest(tenant.0.as_bytes()).into();
            ledgers.try_lock().map_err(|_| busy())?.outstanding(key)
        } else {
            None
        };
        let entries = registry.clone();
        drop(registry);
        let mut total = TenantUsage {
            outstanding_ledgers,
            session_limit: self.inner.limits.maximum_sessions_per_tenant,
            session_memory: self
                .inner
                .limits
                .maximum_sessions_per_tenant
                .map(|_| Default::default()),
            occupied_session_slots: entries.iter().filter(|entry| entry.held_by(tenant)).count(),
            ..Default::default()
        };
        for entry in entries {
            let Some(stats) = entry.stats.upgrade() else {
                continue;
            };
            if stats.tenant != *tenant {
                continue;
            }
            let handles = stats.handles.load(Ordering::Acquire);
            let calls = stats.calls.load(Ordering::Acquire);
            let results = stats.results.load(Ordering::Acquire);
            let bytes = stats.buffer_bytes.load(Ordering::Acquire);
            total.handles += handles;
            total.calls += calls;
            total.results += results;
            total.waiting += stats.waiting.load(Ordering::Acquire);
            total.reserved_buffer_bytes += bytes;
            if stats.closed.load(Ordering::Acquire) && handles + calls + results + bytes != 0 {
                total.retired_sessions_with_resources += 1;
            }
            if let Some(core) = entry.core.upgrade() {
                total.sessions += 1;
                if total.session_limit.is_some() {
                    total.session_memory = total
                        .session_memory
                        .and_then(|sum| sum.checked_add(core.budget.try_session_memory()?));
                    if let Some(samples) = core.budget.root_runtime_pressure() {
                        total.runtime_roots += 1;
                        if let Some(events) = core.budget.root_runtime_lifecycle() {
                            for (count, seen) in total.runtime_lifecycle.iter_mut().zip(events) {
                                *count += u64::from(seen);
                            }
                        }
                        for (i, (current, peak, refused, limit)) in samples.into_iter().enumerate()
                        {
                            total.runtime_limit_sums[i] += u64::from(limit);
                            total.runtime_full_roots[i] += u64::from(current == limit);
                            total.runtime_reservations[i] += u64::from(current);
                            total.runtime_refused_roots[i] += u64::from(refused);
                            total.runtime_max_root_peaks[i] =
                                total.runtime_max_root_peaks[i].max(peak);
                        }
                    }
                }
                if let Some(snapshot) = core.budget.try_descendant_snapshot().map_err(|_| busy())? {
                    total.live_children += snapshot.live_children;
                    total.delegated_memory_bytes = total
                        .delegated_memory_bytes
                        .saturating_add(snapshot.reserved_memory_bytes);
                } else {
                    total.ledgers_without_delegation += 1;
                }
            }
        }
        Ok(total)
    }
    /// Expose only to a trusted node operator; shared owners span tenants.
    pub fn inspect_node_usage(&self) -> Result<NodeUsage, PlatformError> {
        let runtime = self
            .inner
            .limits
            .maximum_sessions_per_tenant
            .map(|_| self.inspect_runtime_roots())
            .transpose()?;
        let owner = self
            .inner
            .pool_diagnostics
            .get()
            .cloned()
            .unwrap_or_default();
        let (pools, io) = crate::broker::pools::diagnostic_snapshot(&owner)?
            .map_or((None, None), |(pools, io)| (Some(pools), Some(io)));
        let streams = self
            .inner
            .stream_diagnostics
            .get()
            .and_then(std::sync::Weak::upgrade)
            .map_or(Ok(None), |owner| owner.inspect_node_usage())?;
        Ok(NodeUsage {
            session_capacity: runtime
                .as_ref()
                .map(|sample| (self.inner.limits.maximum_sessions, sample.reusable)),
            closed_runtime_refusals: runtime.as_ref().map(|_| {
                self.inner
                    .closed_runtime_refusals
                    .each_ref()
                    .map(|count| count.load(Ordering::Relaxed))
            }),
            closed_runtime_lifecycle: runtime.as_ref().map(|_| {
                self.inner
                    .closed_runtime_lifecycle
                    .each_ref()
                    .map(|count| count.load(Ordering::Relaxed))
            }),
            closed_runtime_peak_sums: runtime.as_ref().map(|_| {
                self.inner
                    .closed_runtime_peak_sums
                    .each_ref()
                    .map(|count| count.load(Ordering::Relaxed))
            }),
            broker: self.snapshot(),
            retired_memory: runtime
                .as_ref()
                .map(|_| self.inner.retired_memory.snapshot()),
            native_stacks: self
                .inner
                .native_stacks
                .as_ref()
                .map(super::super::NativeStackMetrics::snapshot),
            runtime_roots: runtime.map(|sample| (sample.roots, sample.totals)),
            tenant_session_refusals: self
                .inner
                .limits
                .maximum_sessions_per_tenant
                .map(|_| self.inner.tenant_session_refusals.load(Ordering::Relaxed)),
            store_cleanup_reports: self.inner.limits.maximum_sessions_per_tenant.map(|_| {
                (
                    self.inner.store_reuse_reports.load(Ordering::Relaxed),
                    self.inner.store_quarantine_reports.load(Ordering::Relaxed),
                )
            }),
            pools,
            io,
            streams_configured: self.inner.stream_diagnostics.get().is_some(),
            streams,
            audit_capture_dropped: self
                .inner
                .audit
                .as_ref()
                .map_or(0, |a| a.dropped.load(Ordering::Acquire)),
            audit: self
                .inner
                .audit
                .as_ref()
                .map(|audit| audit.handle.snapshot()),
        })
    }

    fn inspect_runtime_roots(&self) -> Result<RuntimeSample, PlatformError> {
        // Release the registry lock before upgrading any weak reference. A
        // final temporary reference can be the one that retires the session.
        let _metadata = self.inner.counters.acquire(
            Kind::Metadata,
            self.inner.limits.maximum_sessions
                * std::mem::size_of::<crate::broker::session::RegistryEntry>(),
        )?;
        let (entries, reusable) = {
            let live = self.inner.live.try_read().map_err(|_| busy())?;
            let registry = self.inner.sessions.try_lock().map_err(|_| busy())?;
            let slots = if *live {
                self.reusable_session_slots(&registry)
            } else {
                0
            };
            (registry.clone(), slots)
        };
        let mut roots = 0;
        let mut totals = [0; 7];
        for entry in entries {
            let Some(core) = entry.core.upgrade() else {
                continue;
            };
            if let Some(owners) = core.budget.root_runtime_reservations() {
                roots += 1;
                for (total, count) in totals.iter_mut().zip(owners) {
                    *total += u64::from(count);
                }
            }
        }
        Ok(RuntimeSample {
            roots,
            totals,
            reusable,
        })
    }
}

struct RuntimeSample {
    roots: usize,
    totals: [u64; 7],
    reusable: usize,
}
