//! Issue IPv4 records only after a separately budgeted, audited lookup. A
//! subsequent connect uses the same immutable provider/session and dials the
//! recorded address without consulting the resolver again.
use super::{attempt, network_error, wait_current, Socket};
use crate::{error, StreamError, StreamErrorCode, StreamProvider, StreamResolution};
use latent_capabilities::broker::{
    network::{
        named_ipv4::{ResolvedAddress, RESOLVE},
        nonblocking::ConnectAttempt,
        OutboundStreamInvoker, StreamConnectRequest, StreamInvocation, StreamOperation,
        STREAM_CAPABILITY,
    },
    pools::{PoolAdmission, ProviderClient, ProviderMetadata},
    AuditProviderOutcome, CapabilityAuditDurability, CapabilityCallCost, CapabilitySession,
    SessionResourceTableReservation,
};
use latent_core::{BudgetDimension, HostMemoryReservation};
use latent_policy::capability::{ResourceTarget, StreamEndpoint, StreamTransport};
use std::{
    net::{IpAddr, Ipv4Addr},
    sync::Arc,
    time::{Duration, Instant},
};

#[derive(Clone, Copy)]
pub(crate) struct Pinned {
    pub(super) address: Ipv4Addr,
    pub(super) valid_until: Instant,
}

struct Lookup {
    provider: StreamProvider,
    destination: usize,
    session: SessionResourceTableReservation,
    _memory: HostMemoryReservation,
    _metadata: ProviderMetadata,
}

struct Record {
    lookup: Lookup,
    pinned: Pinned,
}

impl Lookup {
    fn endpoint(&self) -> &StreamEndpoint {
        &self.provider.inner.config.destinations[self.destination].endpoint
    }

    fn current(&self, session: &CapabilitySession) -> Result<(), StreamError> {
        if self.provider.inner.installed.is_retired()
            || !self
                .session
                .with_session(|original| original.is_same_session(session))
        {
            return Err(error(StreamErrorCode::Revoked));
        }
        session.check_named_stream_connect(&self.provider.reference(), self.endpoint())?;
        Ok(())
    }

    async fn lookup(
        &self,
        call: &latent_capabilities::broker::pools::PoolCall,
        deadline: Instant,
    ) -> Result<Pinned, StreamError> {
        let config = &self.provider.inner.config.destinations[self.destination];
        self.session.with_session(|session| self.current(session))?;
        let select = |addresses: &mut dyn Iterator<Item = IpAddr>| {
            let mut selected = None;
            for address in addresses {
                if !config.addresses.permits(address) {
                    return Err(error(StreamErrorCode::Denied));
                }
                if let IpAddr::V4(address) = latent_network::canonical(address) {
                    selected.get_or_insert(address);
                }
            }
            selected.ok_or_else(|| error(StreamErrorCode::DnsFailed))
        };
        match &config.resolution {
            StreamResolution::Static { addresses } => Ok(Pinned {
                address: select(&mut addresses.iter().copied())?,
                valid_until: deadline,
            }),
            StreamResolution::Dns { .. } => {
                let resolver = self.provider.inner.resolvers[self.destination]
                    .as_ref()
                    .ok_or_else(|| error(StreamErrorCode::DnsFailed))?;
                let _metadata = self
                    .provider
                    .inner
                    .pools
                    .reserve_protocol_metadata(64 * 1024)?;
                let mut memory = self
                    .session
                    .with_session(|s| s.reserve_host_memory(64 * 1024))?;
                let result = wait_current(
                    call.io(),
                    deadline,
                    resolver
                        .resolve_with_expiry_observed(deadline.into(), &mut || memory.confirm()),
                )
                .await?
                .map_err(network_error)?;
                let address = select(&mut result.answers.iter())?;
                Ok(Pinned {
                    address,
                    valid_until: result.valid_until.into_std().min(deadline),
                })
            }
        }
    }

    async fn run(
        self,
        admission: PoolAdmission,
        deadline: Instant,
    ) -> Result<Box<dyn ResolvedAddress>, StreamError> {
        let cost = CapabilityCallCost::new(0).with_charge(BudgetDimension::OutboundRequests, 1)?;
        let mut call = admission
            .wait()
            .await?
            .dispatch(
                STREAM_CAPABILITY,
                RESOLVE,
                ResourceTarget::Stream {
                    endpoint: self.endpoint(),
                },
                &[],
                cost,
            )
            .await?;
        let result = self.lookup(&call, deadline.min(call.io().deadline())).await;
        call.io_mut().record_provider_outcome(if result.is_ok() {
            AuditProviderOutcome::HostCompleted
        } else {
            AuditProviderOutcome::Unknown
        })?;
        if call.io_mut().finish_audit().await == CapabilityAuditDurability::OutcomeUnknown {
            return Err(error(StreamErrorCode::Uncertain));
        }
        let pinned = result?;
        call.io().recheck_authority()?;
        self.session.with_session(|session| self.current(session))?;
        if Instant::now() >= pinned.valid_until {
            return Err(error(StreamErrorCode::Timeout));
        }
        let mut record = Box::new(Record {
            lookup: self,
            pinned,
        });
        record.lookup._memory.confirm();
        Ok(record)
    }
}

pub(crate) fn resolve(
    provider: &StreamProvider,
    session: &CapabilitySession,
    endpoint: &StreamEndpoint,
) -> StreamOperation<Box<dyn ResolvedAddress>> {
    if !provider.supports_named_ipv4() {
        return Err(error(StreamErrorCode::Unsupported));
    }
    endpoint.validate()?;
    if endpoint.transport != StreamTransport::Tcp || endpoint.host.parse::<IpAddr>().is_ok() {
        return Err(error(StreamErrorCode::InvalidInput));
    }
    session.check_named_stream_connect(&provider.reference(), endpoint)?;
    let index = provider
        .inner
        .config
        .destinations
        .iter()
        .position(|v| v.endpoint == *endpoint)
        .ok_or_else(|| error(StreamErrorCode::Denied))?;
    let deadline = session.deadline()?.min(
        Instant::now()
            + Duration::from_millis(u64::from(
                provider.inner.config.limits.absolute_timeout_millis,
            )),
    );
    let prepared = session.prepare_io_future_with(
        |(lookup, admission): (Lookup, PoolAdmission)| async move {
            lookup.run(admission, deadline).await
        },
    )?;
    let bytes = std::mem::size_of::<Record>() + 64;
    let lookup = Lookup {
        provider: provider.clone(),
        destination: index,
        session: session.reserve_resource_table(bytes)?,
        _memory: session.reserve_host_memory(bytes as u64)?,
        _metadata: provider.inner.pools.reserve_protocol_metadata(bytes)?,
    };
    let client: Arc<ProviderClient<Socket>> = provider.inner.pools.client(
        &provider.inner.installed,
        u16::try_from(index).map_err(|_| error(StreamErrorCode::InvalidInput))?,
    )?;
    let admission = provider
        .inner
        .pools
        .admit_until(&client, session, deadline)?;
    Ok(prepared.finish((lookup, admission)))
}

impl Record {
    fn request(
        &self,
        session: &CapabilitySession,
        address: Ipv4Addr,
        port: u16,
    ) -> Result<StreamConnectRequest, StreamError> {
        let endpoint = self.lookup.endpoint();
        if self.pinned.address != address || endpoint.port != port {
            return Err(error(StreamErrorCode::Denied));
        }
        if Instant::now() >= self.pinned.valid_until {
            return Err(error(StreamErrorCode::Timeout));
        }
        self.lookup.current(session)?;
        Ok(StreamConnectRequest {
            endpoint: endpoint.clone(),
            timeout_millis: None,
        })
    }
}

impl ResolvedAddress for Record {
    fn address(&self) -> Ipv4Addr {
        self.pinned.address
    }
    fn valid_until(&self) -> Instant {
        self.pinned.valid_until
    }

    fn connect(
        &self,
        session: &CapabilitySession,
        address: Ipv4Addr,
        port: u16,
    ) -> Result<StreamInvocation, StreamError> {
        let request = self.request(session, address, port)?;
        self.lookup
            .provider
            .start_opening(session, request, None, Some(self.pinned))
    }
    fn begin_connect(
        &self,
        session: &CapabilitySession,
        address: Ipv4Addr,
        port: u16,
    ) -> StreamOperation<Box<dyn ConnectAttempt>> {
        let request = self.request(session, address, port)?;
        attempt::begin(&self.lookup.provider, session, request, Some(self.pinned))
    }
}
