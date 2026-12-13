//! Qualification-only bounded outbound TCP; production enablement is ADR-gated.
#![forbid(unsafe_code)]

include!("implementation.rs");

#[cfg(test)]
const SIGNED_TLS_FIXTURE: bool = false;

#[cfg(test)]
mod tests;
