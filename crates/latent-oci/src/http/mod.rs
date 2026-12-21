//! One explicitly scoped OCI endpoint with bounded transfer and retention owners.
mod auth;
mod body;
mod cache;
mod config;
mod network;
mod pull;
pub(crate) use pull::blob_descriptor;
mod push;
mod reference;
mod referrers;
mod transport;
mod upload_worker;

use crate::{OciDescriptor, OciManifestBytes, OciPushRequest, OciReference, OciRegistry};
pub use auth::BearerUsage;
pub use config::{
    BearerIdentity, RegistryActions, RegistryConfig, RegistryCredentials, RegistryLimits,
};
use latent_core::{BoxFuture, PackageDigest, PlatformError, PlatformErrorCode};
pub use network::{
    RegistryAddressPolicy, RegistryDestination, RegistryNetworkPolicy, RegistryNetworkUsage,
    RegistryResolution,
};
#[cfg(feature = "bundle-inspection")]
pub use pull::OciInspectedPackage;
pub use pull::OciPulledPackage;
use std::sync::Arc;
use tokio::time::Instant;
pub use transport::RegistryUsage;
pub(crate) use transport::{Operation, Transport};

pub(crate) type Result<T> = std::result::Result<T, PlatformError>;
pub(crate) fn invalid(reason: &'static str) -> PlatformError {
    crate::error(PlatformErrorCode::InvalidArgument, reason)
}
pub(crate) fn exhausted(reason: &'static str) -> PlatformError {
    crate::error(PlatformErrorCode::ResourceExhausted, reason)
}
pub(crate) fn corrupt(reason: &'static str) -> PlatformError {
    crate::error(PlatformErrorCode::CorruptArtifact, reason)
}

/// One shared client/worker for one configured origin and repository. Construction
/// requires a Tokio runtime. Hostname destinations remain explicitly resolved;
/// optional Bearer challenge reads use only an operator-approved HTTPS token realm.
#[derive(Clone)]
pub struct HttpOciRegistry {
    pub(crate) transport: Arc<Transport>,
    pub(crate) uploads: upload_worker::UploadWorker,
    cache: Option<Arc<latent_artifacts::RawArtifactCache>>,
}

impl HttpOciRegistry {
    pub fn new(config: RegistryConfig) -> Result<Self> {
        Self::configured(config, None, None)
    }

    pub fn new_with_network(
        config: RegistryConfig,
        network: RegistryNetworkPolicy,
    ) -> Result<Self> {
        Self::configured(config, None, Some(network))
    }

    pub fn new_with_network_and_cache(
        config: RegistryConfig,
        network: RegistryNetworkPolicy,
        cache: Arc<latent_artifacts::RawArtifactCache>,
    ) -> Result<Self> {
        Self::configured(config, Some(cache), Some(network))
    }

    /// Adds replaceable raw blob storage. Every package pull still authorizes
    /// its manifest and each cached blob against the configured registry.
    pub fn new_with_cache(
        config: RegistryConfig,
        cache: Arc<latent_artifacts::RawArtifactCache>,
    ) -> Result<Self> {
        Self::configured(config, Some(cache), None)
    }

    fn configured(
        config: RegistryConfig,
        cache: Option<Arc<latent_artifacts::RawArtifactCache>>,
        network: Option<RegistryNetworkPolicy>,
    ) -> Result<Self> {
        let handle = tokio::runtime::Handle::try_current()
            .map_err(|_| invalid("oci-tokio-runtime-required"))?;
        let transport = Arc::new(match network {
            Some(network) => Transport::new_with_network(config, Some(network))?,
            None => Transport::new(config)?,
        });
        let uploads = upload_worker::UploadWorker::new(transport.clone(), &handle);
        Ok(Self {
            transport,
            uploads,
            cache,
        })
    }
    #[must_use]
    pub fn usage(&self) -> RegistryUsage {
        self.transport.usage()
    }

    pub fn rotate_bearer_credentials(
        &self,
        identity: BearerIdentity,
        username: &str,
        password: &str,
    ) -> Result<()> {
        self.transport
            .rotate_bearer_credentials(identity, username, password)
    }

    /// Aggregate storage/read ownership across every client sharing this cache.
    /// This is independent of this client's transfer and returned-package leases.
    pub fn cache_usage(&self) -> Result<Option<latent_artifacts::RawArtifactCacheSnapshot>> {
        self.cache
            .as_ref()
            .map(|cache| cache.snapshot())
            .transpose()
    }

    /// Stops new operations, waits for owned transfers/cleanup and closes the worker.
    /// A deadline failure does not claim remote upload cleanup has completed.
    pub async fn shutdown(&self, deadline: Instant) -> Result<()> {
        self.transport.close_and_wait(deadline).await?;
        self.uploads.shutdown(deadline).await
    }
}

impl OciRegistry for HttpOciRegistry {
    fn resolve<'a>(
        &'a self,
        reference: &'a OciReference,
    ) -> BoxFuture<'a, Result<Option<OciDescriptor>>> {
        Box::pin(self.resolve_inner(reference))
    }
    fn pull_manifest<'a>(
        &'a self,
        reference: &'a OciReference,
        max_document_bytes: usize,
    ) -> BoxFuture<'a, Result<OciManifestBytes>> {
        Box::pin(self.pull_manifest_inner(reference, max_document_bytes))
    }
    fn pull_blob<'a>(
        &'a self,
        reference: &'a OciReference,
        descriptor: &'a OciDescriptor,
        max_blob_bytes: u64,
    ) -> BoxFuture<'a, Result<Vec<u8>>> {
        Box::pin(self.pull_blob_inner(reference, descriptor, max_blob_bytes))
    }
    fn push(&self, request: OciPushRequest) -> BoxFuture<'_, Result<PackageDigest>> {
        Box::pin(self.push_inner(request))
    }
    fn list_referrers<'a>(
        &'a self,
        reference: &'a OciReference,
        artifact_type: Option<&'a str>,
    ) -> BoxFuture<'a, Result<Vec<OciDescriptor>>> {
        Box::pin(self.list_referrers_inner(reference, artifact_type))
    }
}
