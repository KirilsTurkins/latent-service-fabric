//! Serialized control by the owning development node; no guest-facing gateway.
use super::{unavailable, ProviderRuntime};
use crate::config::StreamReloadGuard;
use latent_capabilities::broker::network::StreamErrorCode;
use latent_core::{PlatformError, PlatformErrorCode};
use serde::Serialize;
use std::time::{Duration, Instant};

#[cfg(test)]
#[path = "stream_control_tests.rs"]
mod tests;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StreamControlStatus {
    pub operation: &'static str,
    pub outcome: &'static str,
    pub execution_permission: bool,
    pub provider: super::ProviderDescriptor,
    pub configured_generation: u64,
    pub installed_binding_generation: u64,
    pub binding_publication_pending: bool,
    pub unavailable_binding_plans: usize,
    pub stream: latent_streams::StreamStatus,
    pub failure_code: Option<String>,
}

fn conflict() -> PlatformError {
    PlatformError {
        code: PlatformErrorCode::StateConflict,
        message: "stream-control-current-generation-mismatch".into(),
        retryable: false,
        details: vec![],
    }
}

fn status_busy() -> PlatformError {
    PlatformError {
        code: PlatformErrorCode::ResourceExhausted,
        message: "stream-control-status-busy".into(),
        retryable: true,
        details: vec![],
    }
}

async fn observe_stream_control_status<T>(
    deadline: tokio::time::Instant,
    mut observe: impl FnMut() -> Result<T, PlatformError>,
) -> Result<T, PlatformError> {
    loop {
        match observe() {
            Err(error)
                if error.code == PlatformErrorCode::ResourceExhausted
                    && error.message == "stream-control-status-busy" =>
            {
                let now = tokio::time::Instant::now();
                if now >= deadline {
                    return Err(error);
                }
                tokio::time::sleep_until(deadline.min(now + Duration::from_millis(1))).await;
                if tokio::time::Instant::now() >= deadline {
                    return Err(error);
                }
            }
            result => return result,
        }
    }
}

impl ProviderRuntime {
    fn stream_index(&self) -> Result<usize, PlatformError> {
        let mut indices = self
            .descriptors
            .iter()
            .enumerate()
            .filter(|(_, row)| {
                row.capability == latent_capabilities::broker::network::STREAM_CAPABILITY
            })
            .map(|(index, _)| index);
        let index = indices.next().ok_or_else(unavailable)?;
        if indices.next().is_some() {
            return Err(unavailable());
        }
        Ok(index)
    }

    pub fn check_stream_reload_owner(
        &self,
        guard: &StreamReloadGuard,
    ) -> Result<(), PlatformError> {
        if !guard.belongs_to(self.stream_reload_binding) {
            return Err(conflict());
        }
        Ok(())
    }

    pub fn stream_control_status(
        &self,
        operation: &'static str,
        outcome: &'static str,
        failure: Option<PlatformErrorCode>,
    ) -> Result<StreamControlStatus, PlatformError> {
        let stream = self
            .streams
            .as_ref()
            .ok_or_else(unavailable)?
            .status()
            .map_err(|error| {
                if error.code == StreamErrorCode::Exhausted {
                    status_busy()
                } else {
                    unavailable()
                }
            })?;
        self.stream_control_report(stream, operation, outcome, failure)
    }

    fn stream_control_report(
        &self,
        stream: latent_streams::StreamStatus,
        operation: &'static str,
        outcome: &'static str,
        failure: Option<PlatformErrorCode>,
    ) -> Result<StreamControlStatus, PlatformError> {
        let reference = self
            .stream_binding_reference
            .as_ref()
            .ok_or_else(unavailable)?;
        let (_, _, _, unavailable_plans) = self
            .stream_catalog
            .as_ref()
            .ok_or_else(unavailable)?
            .binding_inventory();
        Ok(StreamControlStatus {
            operation,
            outcome,
            execution_permission: false,
            provider: self.descriptors[self.stream_index()?].clone(),
            configured_generation: stream.configuration_epoch,
            installed_binding_generation: reference.configuration_epoch(),
            binding_publication_pending: reference.configuration_epoch()
                != stream.configuration_epoch
                || reference.configuration_digest() != stream.configuration_digest,
            unavailable_binding_plans: unavailable_plans,
            stream,
            failure_code: failure.map(|code| format!("{code:?}")),
        })
    }

    pub(in crate::standalone::providers) async fn stream_control_status_after_mutation(
        &self,
        operation: &'static str,
        outcome: &'static str,
        failure: Option<PlatformErrorCode>,
    ) -> Result<StreamControlStatus, PlatformError> {
        // A retired connection can briefly hold the snapshot lock after the
        // catalog commit. Retry only that observation, never the publication.
        observe_stream_control_status(
            tokio::time::Instant::now() + Duration::from_millis(100),
            || self.stream_control_status(operation, outcome, failure),
        )
        .await
    }

    /// The config file's epoch must strictly increase. A repeated signal cannot
    /// repeat rotation, restore old authority, or erase retained physical owners.
    pub async fn reload_streams(
        &mut self,
        guard: &StreamReloadGuard,
    ) -> Result<StreamControlStatus, PlatformError> {
        self.check_stream_reload_owner(guard)?;
        // The original loader admits at most 64 KiB / 4,096 structural tokens.
        // Charge all overlapping raw, typed, Value, canonical and derived-copy
        // stages before reopening it: 48 bytes/input byte + 512/token + 1 MiB
        // fixed derivation allowance = 6 MiB. Keep each reservation within the
        // unchanged 1 MiB cap and the total within the original 8 MiB pool.
        let mut input_metadata = std::array::from_fn::<_, 6, _>(|_| None);
        for slot in &mut input_metadata {
            *slot = Some(self.pools.reserve_protocol_metadata(1024 * 1024)?);
        }
        let candidate = guard.replacement()?;
        let index = self.stream_index()?;
        let installed = &self.descriptors[index];
        if candidate.identity.id != installed.id
            || candidate.identity.tenant != installed.tenant
            || candidate.identity.service != installed.service
        {
            return Err(conflict());
        }
        let owner = self.streams.as_ref().ok_or_else(unavailable)?;
        let current = owner.reference().map_err(|_| unavailable())?;
        if candidate.identity.epoch <= current.configuration_epoch() {
            return Err(conflict());
        }
        let replacement = owner
            .rotate(
                current.configuration_epoch(),
                candidate.identity.epoch,
                candidate.configuration,
            )
            .map_err(|_| unavailable())?;
        // Report the actual installed generation immediately, even when the
        // subsequent immutable catalog publication fails or remains unavailable.
        self.descriptors[index].configuration_digest = replacement.configuration_digest().into();
        self.descriptors[index].configuration_epoch = replacement.configuration_epoch().to_string();
        self.publish_stream_bindings("reload").await
    }

    /// Explicitly publish/refresh the installed reference. This operation has no
    /// provider rotation or network effect, and is never called in a retry loop.
    pub async fn publish_stream_bindings(
        &mut self,
        operation: &'static str,
    ) -> Result<StreamControlStatus, PlatformError> {
        let expected = self
            .stream_binding_reference
            .as_ref()
            .ok_or_else(unavailable)?
            .clone();
        let replacement = self
            .streams
            .as_ref()
            .ok_or_else(unavailable)?
            .reference()
            .map_err(|_| unavailable())?;
        let catalog = self
            .stream_catalog
            .as_ref()
            .ok_or_else(unavailable)?
            .clone();
        let deadline = Instant::now() + Duration::from_secs(30);
        let work =
            catalog.prepare_provider_reference_update(&expected, replacement.clone(), |bytes| {
                self.pools.reserve_protocol_metadata(bytes)
            });
        let prepared = match tokio::time::timeout_at(deadline.into(), work).await {
            Ok(Ok(prepared)) => prepared,
            Ok(Err(error)) => {
                return self
                    .stream_control_status_after_mutation(
                        operation,
                        "installed-generation-binding-publication-unconfirmed",
                        Some(error.code),
                    )
                    .await
            }
            Err(_) => {
                return self
                    .stream_control_status_after_mutation(
                        operation,
                        "installed-generation-binding-publication-unconfirmed",
                        Some(PlatformErrorCode::DeadlineExceeded),
                    )
                    .await
            }
        };
        if let Err(error) = catalog.commit_provider_reference_update(prepared) {
            return self
                .stream_control_status_after_mutation(
                    operation,
                    "installed-generation-binding-publication-unconfirmed",
                    Some(error.code),
                )
                .await;
        }
        self.stream_binding_reference = Some(replacement);
        self.stream_control_status_after_mutation(
            operation,
            "installed-generation-bindings-published",
            None,
        )
        .await
    }

    pub async fn drain_streams(&mut self) -> Result<StreamControlStatus, PlatformError> {
        let owner = self.streams.as_ref().ok_or_else(unavailable)?;
        let status = owner
            .drain(Instant::now() + Duration::from_secs(30))
            .await
            .map_err(|_| unavailable())?;
        self.drain_report(status)
    }

    fn drain_report(
        &self,
        status: latent_streams::StreamStatus,
    ) -> Result<StreamControlStatus, PlatformError> {
        let outcome = if status.tracked_owners_drained() {
            // Zero tracked owners cannot establish physical kernel retirement.
            "retirement-unconfirmed"
        } else {
            "retained-owners-not-refunded"
        };
        self.stream_control_report(status, "drain", outcome, None)
    }
}
