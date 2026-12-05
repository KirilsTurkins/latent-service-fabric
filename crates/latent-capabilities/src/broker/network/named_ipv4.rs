//! A lookup result stays in its original Store. Only its issuing provider can
//! turn a reference into a newly authorized connection to the recorded address.
use super::{nonblocking::ConnectAttempt, StreamInvocation, StreamOperation, STREAM_CAPABILITY};
use crate::broker::{busy, denied, CapabilitySession, ProviderReference};
use latent_core::PlatformError;
use latent_policy::capability::{ResourceTarget, StreamEndpoint};
use std::{net::Ipv4Addr, sync::Arc, time::Instant};

pub const INTERFACE: &str = "latent:network-named-ipv4/addresses@0.1.0";
pub const RESOLVE: &str = "resolve-ipv4";

pub trait ResolvedAddress: Send + Sync {
    fn address(&self) -> Ipv4Addr;
    fn valid_until(&self) -> Instant;
    fn connect(
        &self,
        session: &CapabilitySession,
        address: Ipv4Addr,
        port: u16,
    ) -> Result<StreamInvocation, super::StreamError>;
    fn begin_connect(
        &self,
        session: &CapabilitySession,
        address: Ipv4Addr,
        port: u16,
    ) -> StreamOperation<Box<dyn ConnectAttempt>>;
}

impl CapabilitySession {
    /// Check the exact original connect grant before DNS. This read-only check
    /// allocates no handle and cannot dispatch I/O or refresh a publication.
    pub fn check_named_stream_connect(
        &self,
        provider: &ProviderReference,
        endpoint: &StreamEndpoint,
    ) -> Result<(), PlatformError> {
        let core = &self.core;
        let live = core.owner.live.try_read().map_err(|_| busy())?;
        let installed = provider.entry.live.try_read().map_err(|_| busy())?;
        if !*live || !*installed || provider.capability() != STREAM_CAPABILITY {
            return Err(denied());
        }
        let index = core
            .plan
            .bindings
            .iter()
            .position(|binding| Arc::ptr_eq(&binding.provider, &provider.entry))
            .ok_or_else(denied)?;
        let decision =
            core.decision(index, "connect", ResourceTarget::Stream { endpoint }, 0, 0)?;
        core.plan.with_routes(&mut || {
            core.owner.policies.with_current_dependencies(
                &decision,
                core.plan.dependencies_for(index),
                &mut |_, _| core.check(),
            )
        })
    }
}
