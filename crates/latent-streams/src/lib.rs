//! Qualification-only bounded outbound TCP; production enablement is ADR-gated.
#![forbid(unsafe_code)]

mod config;
mod connection;
mod connection_registry;
mod implementation;
mod kernel;
mod lifecycle;
mod maintenance;
mod provider;
mod strong_owner;
mod tls;
mod transport;

pub use implementation::*;

#[cfg(test)]
const SIGNED_TLS_FIXTURE: bool = false;

#[cfg(test)]
mod tests;

#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
#[path = "tests/tls/peer.rs"]
mod peer;
