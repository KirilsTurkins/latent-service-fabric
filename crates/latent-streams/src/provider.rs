#[cfg(any(test, feature = "development-outbound"))]
use crate::StreamResolution;
use crate::{
    connection::{self, Socket},
    error, StreamError, StreamErrorCode, StreamProviderConfig,
};
use latent_capabilities::broker::{
    network::{OutboundStreamInvoker, StreamConnectRequest, StreamInvocation, StreamScope},
    pools::{InstalledProvider, PoolAdmission, ProviderClient, ProviderMetadata, ProviderPools},
    CapabilitySession, ProviderReference,
};
#[cfg(any(test, feature = "development-outbound"))]
use latent_capabilities::broker::{
    network::{STREAM_CAPABILITY, STREAM_PROFILE},
    pools::{DeferredProviderInstall, ProviderSetup},
    ProviderBudgetRequirement, ProviderConfiguration,
};
#[cfg(any(test, feature = "development-outbound"))]
use latent_core::BudgetDimension;
use latent_network::dns::Resolver;
#[cfg(any(test, feature = "development-outbound"))]
use sha2::{Digest, Sha256};
#[cfg(any(
    all(test, unix),
    all(target_os = "linux", feature = "development-outbound")
))]
use std::sync::Mutex;
use std::{
    future::Future,
    pin::Pin,
    sync::Arc,
    task::{Context, Poll},
    time::{Duration, Instant},
};

// Retirement may synchronously wake arbitrary waiters. Keep the first panic
// for the caller, but visit each remaining original owner before rethrowing it.
// A later panic payload is dropped here; if its own destructor panics, the
// walk can itself unwind. No double-panic or arbitrary payload guarantee.
pub(crate) fn attempt_retirement(
    first: &mut Option<Box<dyn std::any::Any + Send>>,
    action: impl FnOnce(),
) {
    if let Err(panic) = std::panic::catch_unwind(std::panic::AssertUnwindSafe(action)) {
        if first.is_none() {
            *first = Some(panic);
        }
    }
}

pub(crate) fn finish_retirement(first: Option<Box<dyn std::any::Any + Send>>) {
    if let Some(panic) = first {
        std::panic::resume_unwind(panic);
    }
}

pin_project_lite::pin_project! {
    /// The existing paid connect future plus its same original opening row.
    pub(crate) struct OpeningFuture<F> {
        #[pin]
        pub(crate) future: F,
        pub(crate) custody: crate::connection_registry::RetirementCustody,
    }
    impl<F> PinnedDrop for OpeningFuture<F> {
        fn drop(this: Pin<&mut Self>) {
            this.project().custody.begin_drop();
        }
    }
}
impl<F: Future> Future for OpeningFuture<F> {
    type Output = F::Output;
    fn poll(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Self::Output> {
        self.project().future.poll(cx)
    }
}

#[derive(Clone)]
pub struct StreamProvider {
    pub(crate) inner: Arc<Inner>,
}
pub(crate) struct Inner {
    pub config: StreamProviderConfig,
    pub kernel_mode: crate::kernel::Mode,
    pub installed: InstalledProvider,
    pub pools: Arc<ProviderPools>,
    pub resolvers: Vec<Option<Resolver>>,
    pub tls: Vec<Option<crate::tls::InstalledTlsOwner>>,
    pub connections: Arc<crate::connection_registry::Registry>,
    #[cfg(all(test, unix))]
    pub(crate) connect_audit_gate: Mutex<Option<ConnectAuditGate>>,
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    native: Mutex<Option<crate::kernel::native::NativeOwner>>,
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub(crate) native_bank: Option<Arc<crate::kernel::native::StreamBank>>,
    _configuration: ProviderMetadata,
}
#[cfg(all(test, unix))]
pub(crate) type ConnectAuditGate = (
    tokio::sync::oneshot::Sender<()>,
    tokio::sync::oneshot::Receiver<()>,
);
#[cfg(test)]
pub(crate) type ProviderInstaller = fn(
    Arc<ProviderPools>,
    &str,
    u64,
    u64,
    StreamProviderConfig,
) -> Result<StreamProvider, StreamError>;

#[cfg(any(test, feature = "development-outbound"))]
pub(crate) type DeferredProviderInstaller = for<'a, 'b> fn(
    Arc<ProviderPools>,
    &str,
    u64,
    u64,
    StreamProviderConfig,
    &'a mut DeferredProviderInstall<'b>,
) -> Result<StreamProvider, StreamError>;

#[cfg(any(test, feature = "development-outbound"))]
#[derive(Clone, Copy)]
enum TlsInstallMode {
    Qualified,
    #[cfg(test)]
    AccountingReference,
}
#[cfg(any(test, feature = "development-outbound"))]
impl TlsInstallMode {
    fn is_reference(self) -> bool {
        match self {
            Self::Qualified => false,
            #[cfg(test)]
            Self::AccountingReference => true,
        }
    }
}

/// Observed native preparation with its ORIGINAL affine owner still attached.
/// No NodeFunding/NodeRetired constructor or usable stream is returned.
#[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
pub struct NodeCapacityQualification {
    // Start original conservative close before releasing the provider handle.
    _node: crate::kernel::native::node_bootstrap::Owner,
    _provider: StreamProvider,
    facts: NodeCapacityFacts,
}

#[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
#[derive(Debug, Clone, Copy)]
pub struct NodeCapacityFacts {
    pub node_layout: [u64; 6],
    pub cpu_geometry: [u64; 9],
    pub accounting: [u64; 8],
    pub vectors: [u16; 8],
}

#[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
impl NodeCapacityQualification {
    pub fn facts(&self) -> NodeCapacityFacts {
        self.facts
    }
}

impl StreamProvider {
    /// Isolated, source-bound boot qualification only. The reviewed outer image
    /// owner must authenticate the kernel/configuration/compiler child and KVM
    /// invocation. Missing build-time image bindings refuse BEFORE admission.
    /// The original reservation is moved into the same worker before open;
    /// descriptor close never authorizes a native or Node quota refund.
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub async fn prepare_kernel_node_for_qualification(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        deadline: Instant,
    ) -> Result<NodeCapacityQualification, StreamError> {
        let profile = crate::kernel::native::node_bootstrap::qualification_capacity_profile()?;
        let provider = Self::install_with_modes(
            Arc::clone(&pools),
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
            crate::kernel::Mode::RetainUnproved,
        )?;
        let node = crate::kernel::native::node_bootstrap::start_capacity(
            pools,
            &provider.inner.installed,
            profile,
            deadline,
        )
        .await?;
        let prepared = node
            .capacity_prepared()
            .ok_or_else(|| error(StreamErrorCode::Unsupported))?;
        let facts = NodeCapacityFacts {
            node_layout: prepared.node_layout(),
            cpu_geometry: prepared.cpu_geometry(),
            accounting: prepared.accounting(),
            vectors: prepared.vectors(),
        };
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        Ok(NodeCapacityQualification {
            _node: node,
            _provider: provider,
            facts,
        })
    }

    /// Qualification-only selected PCI birth/return on the same original
    /// Node worker and descriptor. No funding or IRQ authority is returned.
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub async fn prepare_kernel_node_pci_prefix_for_qualification(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        deadline: Instant,
    ) -> Result<NodeCapacityQualification, StreamError> {
        let profile = crate::kernel::native::node_bootstrap::qualification_pci_prefix_profile()?;
        let provider = Self::install_with_modes(
            Arc::clone(&pools),
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
            crate::kernel::Mode::RetainUnproved,
        )?;
        let node = crate::kernel::native::node_bootstrap::start_pci_prefix(
            pools,
            &provider.inner.installed,
            profile,
            deadline,
        )
        .await?;
        let prepared = node
            .capacity_prepared()
            .ok_or_else(|| error(StreamErrorCode::Unsupported))?;
        let facts = NodeCapacityFacts {
            node_layout: prepared.node_layout(),
            cpu_geometry: prepared.cpu_geometry(),
            accounting: prepared.accounting(),
            vectors: prepared.vectors(),
        };
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        Ok(NodeCapacityQualification {
            _node: node,
            _provider: provider,
            facts,
        })
    }

    /// Actual descriptor/constructor experiment for an isolated candidate image.
    /// It retains unproved kernel retirement and cannot enable normal install.
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub async fn install_kernel_constructor_for_qualification(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        deadline: Instant,
    ) -> Result<Self, StreamError> {
        let provider = Self::install_with_modes(
            Arc::clone(&pools),
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
            crate::kernel::Mode::RetainUnproved,
        )?;
        let owner =
            crate::kernel::native::start(pools, &provider.inner.installed, deadline).await?;
        if Instant::now() >= deadline {
            drop(owner);
            return Err(error(StreamErrorCode::Timeout));
        }
        *provider
            .inner
            .native
            .try_lock()
            .map_err(crate::snapshot_lock_error)? = Some(owner);
        Ok(provider)
    }
    /// Explicit consumer for a NEW source-matched retirement-observation image.
    /// It cannot enable normal sockets or return any native capacity. The old
    /// constructor entry above never mints an observation descriptor.
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub async fn install_kernel_return_observation_for_qualification(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        deadline: Instant,
    ) -> Result<Self, StreamError> {
        let provider = Self::install_with_modes(
            Arc::clone(&pools),
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
            crate::kernel::Mode::RetainUnproved,
        )?;
        let owner = crate::kernel::native::start_with_retirement_observation(
            pools,
            &provider.inner.installed,
            deadline,
        )
        .await?;
        if Instant::now() >= deadline {
            drop(owner);
            return Err(error(StreamErrorCode::Timeout));
        }
        *provider
            .inner
            .native
            .try_lock()
            .map_err(crate::snapshot_lock_error)? = Some(owner);
        Ok(provider)
    }
    /// Fixed qualification-only consumption of the original 512 KiB bank.
    /// Connection, bootstrap/descriptor remainder and observer costs remain
    /// quarantined. This cannot select normal provider installation.
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub async fn install_kernel_bank_reclamation_for_qualification(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        deadline: Instant,
    ) -> Result<Self, StreamError> {
        let provider = Self::install_with_modes(
            Arc::clone(&pools),
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
            crate::kernel::Mode::RetainUnproved,
        )?;
        let owner = crate::kernel::native::start_with_bank_reclamation(
            pools,
            &provider.inner.installed,
            deadline,
        )
        .await?;
        if Instant::now() >= deadline {
            drop(owner);
            return Err(error(StreamErrorCode::Timeout));
        }
        *provider
            .inner
            .native
            .try_lock()
            .map_err(crate::snapshot_lock_error)? = Some(owner);
        Ok(provider)
    }
    /// Observe the same native close that ordinary retirement initiates. Its
    /// fixed result is not an affine native refund proof or full cost claim.
    /// Holding it keeps the original cleanup/result charge.
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub async fn retire_kernel_constructor_for_qualification(
        &self,
        deadline: Instant,
    ) -> Result<latent_capabilities::broker::pools::StreamKernelCloseReceipt, StreamError> {
        let owner = self
            .inner
            .native
            .try_lock()
            .map_err(crate::snapshot_lock_error)?
            .take()
            .ok_or_else(|| error(StreamErrorCode::Unsupported))?;
        // The native slot is already empty: normal retirement cannot submit a
        // duplicate close. It still retires all the original other resources.
        self.retire();
        let job = owner.close_before(deadline)?;
        tokio::select! {
            biased;
            () = tokio::time::sleep_until(deadline.into()) => Err(error(StreamErrorCode::Timeout)),
            result = job.wait() => {
                let receipt = result?;
                if Instant::now() >= deadline {
                    drop(receipt);
                    Err(error(StreamErrorCode::Timeout))
                } else {
                    Ok(receipt)
                }
            }
        }
    }
    /// Normal installation refuses before protected inputs, resolver/socket
    /// allocation or provider publication until an actual platform is qualified.
    pub fn install(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
    ) -> Result<Self, StreamError> {
        let input = (pools, logical_id, epoch, expected_epoch);
        let kernel_mode = crate::kernel::Mode::RetainUnproved;
        config.validate()?;
        crate::kernel::require_supported_profile()?;
        #[cfg(any(test, feature = "development-outbound"))]
        {
            let (pools, logical_id, epoch, expected_epoch) = input;
            Self::install_with_modes(
                pools,
                logical_id,
                epoch,
                expected_epoch,
                config,
                TlsInstallMode::Qualified,
                kernel_mode,
            )
        }
        #[cfg(not(any(test, feature = "development-outbound")))]
        {
            drop((input, kernel_mode));
            Err(error(StreamErrorCode::Unsupported))
        }
    }

    // Current-kernel ownership experiment; no normal or development binary can
    // select a passing kernel accounting certificate through this entry.
    #[cfg(test)]
    pub(crate) fn install_kernel_for_accounting_reference(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
    ) -> Result<Self, StreamError> {
        Self::install_with_modes(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
            crate::kernel::Mode::RetainUnproved,
        )
    }

    // Test-only combination for the loopback image. Both the TLS allowance
    // and the kernel lease must be retained for their respective lifetimes.
    #[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
    pub(crate) fn install_kernel_tls_reference(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
    ) -> Result<Self, StreamError> {
        Self::install_with_modes(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::AccountingReference,
            crate::kernel::Mode::RetainUnproved,
        )
    }

    /// Explicit nonproduction logical-library reference. FD/future destruction
    /// here is not final kernel retirement and grants no accounting qualification.
    /// Removing this feature gate requires the architecture/security and actual
    /// complete platform/provider gates; normal callers must use `install`.
    #[cfg(any(test, feature = "development-outbound"))]
    pub fn install_for_qualification(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
    ) -> Result<Self, StreamError> {
        Self::install_with_tls_mode(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
        )
    }

    #[cfg(any(test, feature = "development-outbound"))]
    pub(crate) fn install_for_rotation(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        completion: &mut DeferredProviderInstall<'_>,
    ) -> Result<Self, StreamError> {
        Self::install_with_modes_deferred(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::Qualified,
            crate::kernel::Mode::LogicalReference,
            Some(completion),
        )
    }

    // Only unit-test code can select this reference experiment. It does not
    // exist in a normal or development-outbound provider binary.
    #[cfg(test)]
    pub(crate) fn install_tls_for_accounting_reference(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
    ) -> Result<Self, StreamError> {
        Self::install_with_tls_mode(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::AccountingReference,
        )
    }

    #[cfg(test)]
    pub(crate) fn install_tls_for_rotation_reference(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        completion: &mut DeferredProviderInstall<'_>,
    ) -> Result<Self, StreamError> {
        Self::install_with_modes_deferred(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            TlsInstallMode::AccountingReference,
            crate::kernel::Mode::LogicalReference,
            Some(completion),
        )
    }

    #[cfg(any(test, feature = "development-outbound"))]
    fn install_with_tls_mode(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        tls_mode: TlsInstallMode,
    ) -> Result<Self, StreamError> {
        Self::install_with_modes(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            tls_mode,
            crate::kernel::Mode::LogicalReference,
        )
    }

    #[cfg(any(test, feature = "development-outbound"))]
    fn install_with_modes(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        tls_mode: TlsInstallMode,
        kernel_mode: crate::kernel::Mode,
    ) -> Result<Self, StreamError> {
        Self::install_with_modes_deferred(
            pools,
            logical_id,
            epoch,
            expected_epoch,
            config,
            tls_mode,
            kernel_mode,
            None,
        )
    }

    #[cfg(any(test, feature = "development-outbound"))]
    #[expect(
        clippy::too_many_arguments,
        reason = "retain the original profile and optional deferred publication"
    )]
    fn install_with_modes_deferred(
        pools: Arc<ProviderPools>,
        logical_id: &str,
        epoch: u64,
        expected_epoch: u64,
        config: StreamProviderConfig,
        tls_mode: TlsInstallMode,
        kernel_mode: crate::kernel::Mode,
        completion: Option<&mut DeferredProviderInstall<'_>>,
    ) -> Result<Self, StreamError> {
        config.validate()?;
        let limits = pools.limits()?;
        if limits.maximum_running_requests > 64
            || limits.maximum_running_per_tenant > 16
            || limits.maximum_running_per_provider > 32
            || limits.maximum_pending_requests > 128
            || limits.maximum_requests_per_tenant > 32
            || limits.maximum_requests_per_provider > 64
        {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        // Fixed owner table, all eight resolver caches and serialization are
        // prepaid before creating those retained allocations.
        let configuration = pools.reserve_protocol_metadata(128 * 1024)?;
        let encoded =
            serde_json::to_vec(&config).map_err(|_| error(StreamErrorCode::InvalidInput))?;
        if encoded.len() > 16 * 1024 {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        let mut hash = Sha256::new();
        hash.update(b"lsf-outbound-streams-v1\0");
        hash.update(&encoded);
        let digest = format!(
            "sha256:{:x}",
            latent_core::digest::HexDigest(hash.finalize())
        );
        let mut operations = vec![
            "connect",
            "read",
            "write",
            "ready",
            "inspect",
            "shutdown",
            "close",
            "chunk-bytes",
        ];
        let mut charges = vec![ProviderBudgetRequirement {
            operation: "connect",
            dimension: BudgetDimension::OutboundRequests,
            minimum: 1,
        }];
        if config.named_ipv4 {
            operations.push(latent_capabilities::broker::network::named_ipv4::RESOLVE);
            charges.push(ProviderBudgetRequirement {
                operation: latent_capabilities::broker::network::named_ipv4::RESOLVE,
                dimension: BudgetDimension::OutboundRequests,
                minimum: 1,
            });
        }
        let restriction = serde_json::to_vec(&serde_json::json!({
            "operations":operations,
            "resources":{"kind":"stream","endpoints":config.destinations.iter().map(|d| &d.endpoint).collect::<Vec<_>>()}
        })).map_err(|_| error(StreamErrorCode::InvalidInput))?;
        let mut resolvers = Vec::with_capacity(config.destinations.len());
        let mut tls = Vec::with_capacity(config.destinations.len());
        for destination in &config.destinations {
            tls.push(match &destination.tls {
                Some(input) => {
                    if !crate::tls::ACCOUNTING_QUALIFIED && !tls_mode.is_reference() {
                        return Err(error(StreamErrorCode::Unsupported));
                    }
                    let metadata = pools.reserve_protocol_metadata(crate::tls::ROOT_ALLOWANCE)?;
                    Some(crate::tls::InstalledTlsOwner::new(
                        crate::tls::InstalledTls {
                            config: crate::tls::configure(input)?,
                            _metadata: metadata,
                        },
                    ))
                }
                None => None,
            });
            resolvers.push(match &destination.resolution {
                StreamResolution::Static { .. } => None,
                StreamResolution::Dns {
                    server,
                    maximum_ttl_seconds,
                } => Some(
                    Resolver::new(
                        destination.endpoint.host.clone(),
                        *server,
                        *maximum_ttl_seconds,
                        destination.addresses.clone(),
                        32,
                    )
                    .map_err(connection::network_error)?,
                ),
            });
        }
        // Finish fallible local admission before publishing a replacement epoch.
        // A registry refusal must leave the original installed provider live.
        let connections = crate::connection_registry::Registry::new(
            &pools,
            config.limits.maximum_connections,
            config.limits.maximum_connections_per_tenant,
        )?;
        let setup = ProviderSetup {
            logical_id,
            credentials: &[],
            authority: ProviderConfiguration {
                capability: STREAM_CAPABILITY,
                profile: STREAM_PROFILE,
                configuration_digest: &digest,
                configuration_epoch: epoch,
                restriction_json: &restriction,
                minimum_call_charges: &charges,
            },
        };
        let installed = match completion {
            Some(completion) => pools.install_deferred(setup, expected_epoch, completion)?,
            None => pools.install(setup, expected_epoch)?,
        };
        Ok(Self {
            inner: Arc::new(Inner {
                config,
                kernel_mode,
                installed,
                pools,
                resolvers,
                tls,
                connections,
                #[cfg(all(test, unix))]
                connect_audit_gate: Mutex::new(None),
                #[cfg(target_os = "linux")]
                native: Mutex::new(None),
                #[cfg(target_os = "linux")]
                native_bank: None, // No normal/qualification consumer selects it yet.
                _configuration: configuration,
            }),
        })
    }
    #[must_use]
    pub fn reference(&self) -> ProviderReference {
        self.inner.installed.reference()
    }
    /// Admission retirement and physical abort are separate. The latter does
    /// not release charges held by a pending operation or retained chunk.
    pub fn retire(&self) {
        self.retire_before(None);
    }

    pub(crate) fn retire_before(&self, deadline: Option<Instant>) {
        #[cfg(not(all(target_os = "linux", any(test, feature = "development-outbound"))))]
        let _ = deadline;
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if let Some(bank) = &self.inner.native_bank {
            // Block new exchanges before walking the registry. Original
            // CLOSE/RETIRED exchanges still belong to their physical owners.
            bank.request_stop(deadline);
        }
        self.inner.installed.retire();
        // Close registration and capture all original owners atomically. A
        // pre-admitted connect cannot publish after this snapshot, and a
        // contended registry cannot make retirement silently skip an owner.
        let connections = self.inner.connections.close_and_snapshot();
        let mut first_panic = None;
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        {
            let owner = self
                .inner
                .native
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .take();
            attempt_retirement(&mut first_panic, || drop(owner));
        }
        for connection in connections.into_iter().flatten() {
            attempt_retirement(&mut first_panic, || {
                connection.abort(StreamErrorCode::Revoked)
            });
            // A last temporary owner may itself notify during Drop. Keep that
            // callback outside all locks and continue the remaining snapshot.
            attempt_retirement(&mut first_panic, || drop(connection));
        }
        for resolver in self.inner.resolvers.iter().flatten() {
            attempt_retirement(&mut first_panic, || {
                let _ = resolver.close();
            });
        }
        finish_retirement(first_panic);
    }
    pub fn usage(&self) -> Result<crate::StreamUsage, StreamError> {
        self.usage_with_quarantine().map(|(usage, _)| usage)
    }

    pub(crate) fn closed_and_empty_for_pruning(&self) -> bool {
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if self
            .inner
            .native_bank
            .as_ref()
            .is_some_and(|bank| bank.pending_handoff())
        {
            return false;
        }
        self.connections_drained()
    }

    fn connections_drained(&self) -> bool {
        self.inner.connections.closed_and_empty()
            && self.inner.installed.quarantined_connections() == 0
    }

    // Read quarantine once so the separate diagnostic and included totals use
    // the same observation. This changes no owner or capacity accounting.
    pub(crate) fn usage_with_quarantine(&self) -> Result<(crate::StreamUsage, usize), StreamError> {
        let mut result = crate::StreamUsage {
            retired: self.inner.installed.is_retired(),
            ..Default::default()
        };
        for index in 0..32 {
            let (connection, pending) = self.inner.connections.observe(index)?;
            if pending {
                // The same prepaid opening row is still held by its original
                // future or physical owner; this is not a new connection.
                result.owners += 1;
                result.opening_owners += 1;
            }
            if let Some(connection) = connection {
                let usage = connection.usage()?;
                result.owners += usage.owners;
                result.connections += usage.connections;
                result.pending_operations += usage.pending_operations;
                result.waiting_reads += usage.waiting_reads;
                result.retained_chunks += usage.retained_chunks;
                result.accepted_write_bytes += usage.accepted_write_bytes;
                #[cfg(any(test, feature = "development-outbound"))]
                {
                    result.input_budget_bytes += usage.input_budget_bytes;
                }
                #[cfg(feature = "development-read-witness")]
                {
                    result.read_admissions = result
                        .read_admissions
                        .saturating_add(usage.read_admissions)
                        .min(3);
                    result.pending_reads = result
                        .pending_reads
                        .saturating_add(usage.pending_reads)
                        .min(2);
                    result.retired_read_delivered_bytes = result
                        .retired_read_delivered_bytes
                        .saturating_add(usage.retired_read_delivered_bytes);
                }
                result.delivered_read_bytes += usage.delivered_read_bytes;
            }
        }
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if let Some(bank) = &self.inner.native_bank {
            result.owners += usize::from(bank.pending_handoff());
        }
        let quarantined = self.inner.installed.quarantined_connections();
        result.owners += quarantined;
        result.connections += quarantined;
        Ok((result, quarantined))
    }

    pub(crate) fn maintenance_step(&self, now: Instant) {
        // Same existing paid maintenance turn, including failed predials that
        // have not entered the 32-slot connection registry. No new executor.
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if let Some(bank) = &self.inner.native_bank {
            if !bank.accepting() && !self.inner.installed.is_retired() {
                self.retire();
            }
            self.inner
                .pools
                .maintain_stream_quarantine(&self.inner.installed, now);
        }
        for index in 0..32 {
            let connection = match self.inner.connections.snapshot(index) {
                Ok(connection) => connection,
                Err(_) => continue, // Existing bounded next turn; no owner dropped.
            };
            if let Some(connection) = connection {
                connection.maintenance_step(now);
            }
        }
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if let Some(bank) = &self.inner.native_bank {
            if bank.pending_handoff() {
                bank.maintain_stop(self.connections_drained());
            }
        }
    }
}
impl OutboundStreamInvoker for StreamProvider {
    fn supports_nonblocking(&self) -> bool {
        cfg!(all(
            target_os = "linux",
            any(test, feature = "development-outbound")
        ))
    }

    fn supports_named_ipv4(&self) -> bool {
        // A retained kernel loan is supported only with its original
        // protected resolver. Never fall back to another DNS transport.
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if self.inner.native_bank.is_some() {
            return self.inner.config.named_ipv4 && self.inner.kernel_mode.retains_unproved();
        }
        self.inner.config.named_ipv4
            && self.supports_nonblocking()
            && !self.inner.kernel_mode.retains_unproved()
    }

    fn resolve_ipv4(
        &self,
        session: &CapabilitySession,
        endpoint: &latent_policy::capability::StreamEndpoint,
    ) -> latent_capabilities::broker::network::StreamOperation<
        Box<dyn latent_capabilities::broker::network::named_ipv4::ResolvedAddress>,
    > {
        connection::named_ipv4::resolve(self, session, endpoint)
    }

    fn observe(
        &self,
        session: &CapabilitySession,
        watches: &[latent_capabilities::broker::network::nonblocking::Watch<'_>],
        started: Instant,
        timeout: Option<u32>,
    ) -> latent_capabilities::broker::network::StreamOperation<
        latent_capabilities::broker::network::nonblocking::Observation,
    > {
        if self.inner.installed.is_retired() || !session.uses_provider(&self.reference())? {
            return Err(error(StreamErrorCode::Denied));
        }
        connection::observation::start(session, watches, started, timeout)
    }

    fn inspect_node_usage(
        &self,
    ) -> Result<
        Option<latent_capabilities::broker::network::StreamNodeUsage>,
        latent_core::PlatformError,
    > {
        let (usage, quarantined_connections) = self
            .usage_with_quarantine()
            .map_err(crate::inspection_unavailable)?;
        let slots = self
            .inner
            .connections
            .slot_counts()
            .map_err(crate::inspection_unavailable)?;
        Ok(Some(
            latent_capabilities::broker::network::StreamNodeUsage {
                configuration_epoch: self.reference().configuration_epoch(),
                stopped: usage.retired,
                owners: usage.owners,
                opening_owners: Some(usage.opening_owners),
                connections: usage.connections,
                quarantined_connections: Some(quarantined_connections),
                pending_operations: usage.pending_operations,
                waiting_reads: Some(usage.waiting_reads),
                available_connection_slots: Some(
                    if usage.retired || self.check_opening().is_err() {
                        0
                    } else {
                        slots.available
                    },
                ),
                admission: Some(latent_capabilities::broker::network::StreamAdmissionUsage {
                    maximum: self.inner.config.limits.maximum_connections,
                    occupied: slots.occupied,
                    peak: slots.peak_occupied,
                    retired: 0,
                    capacity_refusals: slots.capacity_refusals,
                    tenant_refusals: slots.tenant_refusals,
                }),
                retained_chunks: usage.retained_chunks,
                live_accepted_write_bytes: usage.accepted_write_bytes,
                live_delivered_read_bytes: usage.delivered_read_bytes,
                ..Default::default()
            },
        ))
    }

    fn start(
        &self,
        session: &CapabilitySession,
        request: StreamConnectRequest,
    ) -> Result<StreamInvocation, StreamError> {
        self.start_opening(session, request, None, None)
    }

    fn begin_connect(
        &self,
        session: &CapabilitySession,
        request: StreamConnectRequest,
    ) -> latent_capabilities::broker::network::StreamOperation<
        Box<dyn latent_capabilities::broker::network::nonblocking::ConnectAttempt>,
    > {
        connection::attempt::begin(self, session, request, None)
    }
}
impl StreamProvider {
    // Admission can race a lost reply. The serialized exchange performs the
    // final check again. After loss, no fresh DNS or TCP slot should be spent.
    pub(crate) fn check_opening(&self) -> Result<(), StreamError> {
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if self
            .inner
            .native_bank
            .as_ref()
            .is_some_and(|bank| !bank.accepting())
        {
            return Err(error(StreamErrorCode::Revoked));
        }
        Ok(())
    }

    pub(crate) fn start_opening(
        &self,
        session: &CapabilitySession,
        request: StreamConnectRequest,
        notice: Option<connection::attempt::Notice>,
        pinned: Option<connection::named_ipv4::Pinned>,
    ) -> Result<StreamInvocation, StreamError> {
        request.endpoint.validate()?;
        if self.inner.installed.is_retired() || !session.uses_provider(&self.reference())? {
            return Err(error(StreamErrorCode::Denied));
        }
        let index = self
            .inner
            .config
            .destinations
            .iter()
            .position(|d| d.endpoint == request.endpoint)
            .ok_or_else(|| error(StreamErrorCode::Denied))?;
        let original = session.deadline()?;
        let now = Instant::now();
        let mut deadline = original.min(
            now + Duration::from_millis(u64::from(
                self.inner.config.limits.absolute_timeout_millis,
            )),
        );
        if let Some(timeout) = request.timeout_millis {
            if timeout == 0 || timeout > 10_000 {
                return Err(error(StreamErrorCode::InvalidInput));
            }
            deadline = deadline.min(now + Duration::from_millis(u64::from(timeout)));
        }
        // Claim the existing fixed registry row before creating any admission,
        // future or physical owner. Retirement closes this same gate.
        self.check_opening()?;
        let opening = self
            .inner
            .connections
            .reserve_for_tenant(session.stream_tenant_key())?;
        let custody = opening.try_clone_custody()?;
        let outer_custody = opening.try_clone_custody()?.into_stream_guard();
        let inner = Arc::clone(&self.inner);
        let prepared = session.prepare_stream_io_future_with(
            &self.reference(),
            move |(scope, client, admission, opening, custody, outer_custody): (
                StreamScope,
                Arc<ProviderClient<Socket>>,
                PoolAdmission,
                crate::connection_registry::OpeningTicket,
                crate::connection_registry::RetirementCustody,
                latent_capabilities::broker::io::StreamRetirementGuard,
            )| {
                (
                    OpeningFuture {
                        future: connection::connect(
                            inner,
                            scope,
                            index,
                            client,
                            admission,
                            deadline,
                            connection::attempt::Opening {
                                ticket: opening,
                                notice,
                                pinned,
                            },
                        ),
                        custody,
                    },
                    outer_custody,
                )
            },
        )?;
        let scope = session.reserve_stream_with_limit(
            self.inner.config.limits.maximum_connections_per_activation,
        )?;
        let client: Arc<ProviderClient<Socket>> = self.inner.pools.client(
            &self.inner.installed,
            u16::try_from(index).map_err(|_| error(StreamErrorCode::InvalidInput))?,
        )?;
        let admission = self.inner.pools.admit_until(&client, session, deadline)?;
        Ok(prepared.finish((scope, client, admission, opening, custody, outer_custody)))
    }
}
impl Drop for Inner {
    fn drop(&mut self) {
        self.installed.retire();
        let connections = self.connections.close_and_snapshot();
        for connection in connections.into_iter().flatten() {
            connection.abort(StreamErrorCode::Revoked);
        }
        for resolver in self.resolvers.iter().flatten() {
            let _ = resolver.close();
        }
    }
}

#[cfg(all(test, unix))]
mod opening_future_tests {
    use super::*;
    use crate::{
        connection_registry::OpeningTicket,
        tests::{config, fixture::Fixture},
        StreamLifecycle,
    };

    struct PanicDuringDrop {
        _opening: OpeningTicket,
    }
    impl Future for PanicDuringDrop {
        type Output = ();
        fn poll(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<()> {
            Poll::Pending
        }
    }
    impl Drop for PanicDuringDrop {
        fn drop(&mut self) {
            panic!("simulated inner future destructor failure");
        }
    }

    #[tokio::test]
    async fn new_inner_destructor_panic_keeps_row_without_leaking_marker() {
        let fixture = Fixture::new(config());
        let lifecycle =
            StreamLifecycle::from_installed_for_qualification("streams", fixture.provider.clone())
                .unwrap();
        let opening = fixture
            .provider
            .inner
            .connections
            .reserve_opening()
            .unwrap();
        let marker = opening.marker_weak_for_test();
        let custody = opening.try_clone_custody().unwrap();
        let future = Box::pin(OpeningFuture {
            future: PanicDuringDrop { _opening: opening },
            custody,
        });
        assert!(std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| drop(future))).is_err());
        assert_eq!(lifecycle.status().unwrap().usage.owners, 1);
        drop(lifecycle);
        fixture.clean().await;
        drop(fixture);
        assert!(marker.upgrade().is_none());
    }
}
