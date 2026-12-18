#![forbid(unsafe_code)]

mod address;
pub mod dns;

pub use address::{canonical, AddressPolicy};

/// The host TLS profile uses ring on every supported platform. Select it
/// explicitly so feature unification cannot switch providers or suites. The
/// separately bounded outbound-stream implementation owns its own provider.
#[cfg(feature = "tls-ring")]
#[must_use]
#[expect(
    deprecated,
    reason = "The qualified ring profile has no post-quantum key exchange. Changing profiles requires new handshake and memory bounds."
)]
pub fn ring_tls_provider() -> rustls::crypto::CryptoProvider {
    rustls::crypto::ring::default_provider()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NetworkError {
    InvalidConfiguration,
    PermissionDenied,
    DnsFailed,
    DeadlineExceeded,
    ResourceExhausted,
    Closed,
}

impl std::fmt::Display for NetworkError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(match self {
            Self::InvalidConfiguration => "network-configuration-invalid",
            Self::PermissionDenied => "network-destination-denied",
            Self::DnsFailed => "network-resolution-failed",
            Self::DeadlineExceeded => "network-deadline-exceeded",
            Self::ResourceExhausted => "network-capacity-exhausted",
            Self::Closed => "network-owner-closed",
        })
    }
}

impl std::error::Error for NetworkError {}
