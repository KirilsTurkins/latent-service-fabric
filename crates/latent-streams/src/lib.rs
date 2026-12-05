//! Qualification-only bounded outbound TCP; production enablement is ADR-gated.
#![forbid(unsafe_code)]

mod config;
mod connection;
mod connection_registry;
mod kernel;
mod lifecycle;
mod maintenance;
mod provider;
mod strong_owner;
mod tls;
mod transport;

pub use config::{
    StreamDestination, StreamLimits, StreamProviderConfig, StreamResolution, StreamTlsConfig,
    StreamTrustRoot,
};
pub use latent_capabilities::broker::network::{StreamError, StreamErrorCode};
#[cfg(feature = "development-read-witness")]
pub use lifecycle::ReadCancelWitness;
pub use lifecycle::{StreamLifecycle, StreamStatus};
pub use maintenance::{StreamMaintenance, StreamMaintenanceStop};
pub use provider::StreamProvider;
#[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
pub use provider::{NodeCapacityFacts, NodeCapacityQualification};

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StreamUsage {
    pub owners: usize,
    pub connections: usize,
    pub pending_operations: usize,
    /// Authorized blocking reads waiting for readiness on their original socket.
    #[serde(skip)]
    pub waiting_reads: usize,
    pub retained_chunks: usize,
    pub accepted_write_bytes: u64,
    /// Cumulative ORIGINAL IoTransfer input credit, not peer-delivered bytes.
    /// Development observation only; this adds no owner, counter or authority.
    #[cfg(any(test, feature = "development-outbound"))]
    pub input_budget_bytes: u64,
    pub delivered_read_bytes: u64,
    /// Saturates at three. Inert, per-live-connection admission observation;
    /// deliberately excluded from serialized status and from ordinary builds.
    #[cfg(feature = "development-read-witness")]
    #[serde(skip)]
    pub read_admissions: u8,
    /// Number of currently held read guards, aggregated with a sentinel at two.
    #[cfg(feature = "development-read-witness")]
    #[serde(skip)]
    pub pending_reads: u8,
    /// Bytes delivered when this connection's last read guard retired.
    #[cfg(feature = "development-read-witness")]
    #[serde(skip)]
    pub retired_read_delivered_bytes: u64,
    pub retired: bool,
}

fn error(code: StreamErrorCode) -> StreamError {
    StreamError::new(code)
}

fn snapshot_lock_error<T>(failure: std::sync::TryLockError<T>) -> StreamError {
    match failure {
        std::sync::TryLockError::WouldBlock => error(StreamErrorCode::Exhausted),
        std::sync::TryLockError::Poisoned(_) => error(StreamErrorCode::Revoked),
    }
}

fn inspection_unavailable(_: StreamError) -> latent_core::PlatformError {
    latent_core::PlatformError {
        code: latent_core::PlatformErrorCode::ResourceExhausted,
        message: "outbound-stream-inspection-unavailable".into(),
        retryable: false,
        details: Vec::new(),
    }
}
#[cfg(test)]
mod tests;
