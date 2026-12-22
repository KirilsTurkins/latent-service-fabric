use super::{
    envelope::{blob_descriptor, Envelope},
    HttpOciRegistry, Result,
};
use crate::{OciPushRequest, OciReference};
use latent_core::PlatformErrorCode;
use std::{fmt, sync::Arc};
use tokio::sync::OwnedSemaphorePermit;

/// A complete format/integrity-checked package or detached evidence envelope.
/// Raw-byte and package-slot leases remain held until this value is dropped.
/// No publisher trust, guest semantics, runtime admission or cache residency is implied.
pub struct OciPulledPackage {
    request: OciPushRequest,
    // These permits may be transferred to the semantic inspector.
    _leases: PackageLeases,
}

struct PackageLeases {
    _slot: OwnedSemaphorePermit,
    _manifest_bytes: OwnedSemaphorePermit,
    _blob_bytes: OwnedSemaphorePermit,
}

impl OciPulledPackage {
    #[must_use]
    pub fn request(&self) -> &OciPushRequest {
        &self.request
    }
}

/// A package whose downloaded buffers have passed full package inspection.
/// This only lends the inspected bytes while the original registry permits
/// remain owned. No publisher, tenant or execution decision is implied.
#[cfg(feature = "bundle-inspection")]
pub struct OciInspectedPackage {
    bundle: latent_packaging::PackageBundle,
    _leases: PackageLeases,
}

#[cfg(feature = "bundle-inspection")]
impl OciInspectedPackage {
    #[must_use]
    pub const fn bundle(&self) -> &latent_packaging::PackageBundle {
        &self.bundle
    }
}

#[cfg(feature = "bundle-inspection")]
impl OciPulledPackage {
    /// Move the original exact bytes through the normal semantic inspector.
    /// On any error the entire download and its reservations retire together.
    pub fn into_inspected(
        self,
        limits: latent_packaging::PackagingLimits,
    ) -> Result<OciInspectedPackage> {
        let Self {
            request,
            _leases: held,
        } = self;
        let input = request.into_bundle_input()?;
        let bundle = latent_packaging::inspect_bundle(input, limits)?;
        Ok(OciInspectedPackage {
            bundle,
            _leases: held,
        })
    }
}

impl fmt::Debug for OciPulledPackage {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("OciPulledPackage")
            .field("request", &self.request)
            .finish_non_exhaustive()
    }
}

impl HttpOciRegistry {
    /// Retrieves one immutable package, including capsule/browser/SSR or detached
    /// evidence. A mutable tag is read once; every subsequent blob uses a digest.
    /// Returned ownership remains charged to the adapter until Drop.
    pub async fn pull_package(&self, reference: &OciReference) -> Result<OciPulledPackage> {
        self.transport.endpoint.check_reference(reference)?;
        let operation = Arc::new(self.transport.begin(0)?);
        let slot = self.transport.lease_package()?;
        let limits = self.transport.limits.package;
        let mut manifest_lease = self.transport.lease_bytes(limits.max_document_bytes)?;
        let fetched = self
            .fetch_manifest(reference, limits.max_document_bytes, operation.deadline)
            .await?
            .ok_or_else(|| crate::error(PlatformErrorCode::NotFound, "oci-manifest-not-found"))?;
        let unused = limits.max_document_bytes - fetched.bytes.as_bytes().len();
        if unused != 0 {
            drop(
                manifest_lease
                    .split(unused)
                    .expect("reserved manifest ceiling"),
            );
        }
        // Reserve the complete retained graph before fetching any blob. Admission
        // is nonblocking, so partial packages cannot deadlock waiting for quota.
        let mut blob_lease = self.transport.lease_bytes(fetched.envelope.blob_bytes()?)?;
        let config = self
            .fetch_package_blob(
                &blob_descriptor(fetched.envelope.config()),
                operation.clone(),
                &mut blob_lease,
            )
            .await?;
        let pinned = OciReference {
            registry: self.transport.endpoint.authority.clone(),
            repository: self.transport.endpoint.repository.clone(),
            reference: fetched.bytes.digest().as_str().to_owned(),
        };
        let request = match fetched.envelope {
            Envelope::Package(_) => {
                OciPushRequest::download(
                    self,
                    pinned,
                    fetched.bytes,
                    config,
                    operation,
                    &mut blob_lease,
                )
                .await?
            }
            Envelope::Evidence(envelope) => {
                if config != b"{}" {
                    return Err(super::super::corrupt("oci-referrer-config-mismatch"));
                }
                let mut layers = Vec::with_capacity(envelope.layers.len());
                for descriptor in envelope.layers {
                    let bytes = self
                        .fetch_package_blob(
                            &blob_descriptor(&descriptor),
                            operation.clone(),
                            &mut blob_lease,
                        )
                        .await?;
                    layers.push((descriptor, bytes));
                }
                OciPushRequest::new_referrer(pinned, fetched.bytes, config, layers, limits)?
            }
        };
        Ok(OciPulledPackage {
            request,
            _leases: PackageLeases {
                _slot: slot,
                _manifest_bytes: manifest_lease,
                _blob_bytes: blob_lease,
            },
        })
    }
}
