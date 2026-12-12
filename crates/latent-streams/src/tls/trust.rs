//! The installed provider and the booted Linux client use the same protected reads.
use latent_protected_files::{read, ProtectedFilePolicy};
use sha2::{Digest, Sha256};
use std::path::Path;

#[derive(Debug, PartialEq, Eq)]
pub(super) enum Failure {
    Integrity,
    Length,
    Capacity,
}

pub(super) fn fingerprint(bytes: &[u8]) -> String {
    format!(
        "sha256:{:x}",
        latent_core::digest::HexDigest(Sha256::digest(bytes))
    )
}

pub(super) fn load<'a>(
    files: impl IntoIterator<Item = (&'a Path, &'a str)>,
) -> Result<rustls::RootCertStore, Failure> {
    let mut roots = rustls::RootCertStore::empty();
    let mut total = 0usize;
    for (index, (file, expected)) in files.into_iter().enumerate() {
        if index >= 8 {
            return Err(Failure::Length);
        }
        let bytes = read(
            file,
            8192,
            ProtectedFilePolicy::Integrity,
            "outboundStreams.tls.trustProtection",
        )
        .map_err(|_| Failure::Integrity)?;
        total = total.checked_add(bytes.len()).ok_or(Failure::Capacity)?;
        if bytes.is_empty() || total > 32 * 1024 {
            return Err(Failure::Length);
        }
        if fingerprint(&bytes) != expected {
            return Err(Failure::Integrity);
        }
        roots
            .add(rustls::pki_types::CertificateDer::from(bytes))
            .map_err(|_| Failure::Integrity)?;
    }
    if roots.is_empty() {
        return Err(Failure::Length);
    }
    Ok(roots)
}
