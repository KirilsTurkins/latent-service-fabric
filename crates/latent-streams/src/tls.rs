//! Protected explicit roots for direct TLS; no system roots or client secrets.
use crate::{error, StreamError, StreamErrorCode, StreamTlsConfig};
use std::sync::Arc;

mod client_profile;
pub(crate) mod driver;
mod trust;

pub(crate) use client_profile::{connect, plaintext, CONNECTION_ALLOWANCE, ROOT_ALLOWANCE};
// The finite encrypted-wire cap is not a certificate-object allocation cap.
// Keep the candidate transport unavailable until the exact pinned parser and
// physical peak controls prove the unchanged original reservations sufficient.
pub(crate) const ACCOUNTING_QUALIFIED: bool = false;
pub(crate) struct InstalledTls {
    pub config: Arc<rustls::ClientConfig>,
    pub _metadata: latent_capabilities::broker::pools::ProviderMetadata,
}
pub(crate) type InstalledTlsOwner = crate::strong_owner::StrongOwner<InstalledTls>;

pub(crate) fn configure(input: &StreamTlsConfig) -> Result<Arc<rustls::ClientConfig>, StreamError> {
    let roots = trust::load(
        input
            .roots
            .iter()
            .map(|root| (root.file.as_path(), root.sha256.as_str())),
    )
    .map_err(|failure| {
        error(match failure {
            trust::Failure::Integrity => StreamErrorCode::TlsFailed,
            trust::Failure::Length => StreamErrorCode::InvalidInput,
            trust::Failure::Capacity => StreamErrorCode::Exhausted,
        })
    })?;
    client_profile::configure(roots).map_err(|_| error(StreamErrorCode::TlsFailed))
}
