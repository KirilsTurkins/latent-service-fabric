//! Stopped candidate preflight. Mount only the installed owners and never
//! promote an ordinary provider, repair the store or publish any authority.

use std::{path::Path, sync::Arc};

use latent_blobs::local::{LocalBlobError, LocalBlobLimits, LocalBlobStore};
use latent_core::{ActivationClock, PlatformError, SystemActivationClock};
use latent_effects::dispatch_store::DispatchCatalog;
use latent_state::embedded::StoreError;
use latent_state::protected_store::ProtectedCheckpointConfig;

use super::{unavailable, validation, StateBootstrap};
use crate::config::{state::StateSettings, BlobInstallation, NodeSettings};

#[cfg(test)]
mod tests;

pub(crate) fn check_retained(settings: &NodeSettings) -> Result<(), PlatformError> {
    let state = settings.state.as_ref().ok_or_else(unavailable)?;
    let blob = settings
        .providers
        .as_ref()
        .and_then(|providers| providers.blob.as_ref());
    check_installation(state, &settings.data_directory, blob)
}

fn check_installation(
    state: &StateSettings,
    data: &Path,
    blob: Option<&BlobInstallation>,
) -> Result<(), PlatformError> {
    // A retained check has no first-boot authority. If both roots have
    // disappeared, even createIfMissing cannot establish a fresh history.
    let clock: Arc<dyn ActivationClock> = Arc::new(SystemActivationClock);
    let mut bootstrap = StateBootstrap::new_state(state, &clock)?;
    let original = bootstrap.original();
    let quotas = validation::quotas(state);

    // Take the locks in runtime startup order. Retain the same owner across
    // the database walk and the final checkpoint and descriptor checks.
    let mut payloads = blob
        .map(|provider| {
            let root = data.join(format!("provider-blobs-{}", provider.identity.id));
            LocalBlobStore::reopen_with_checkpoint(
                &root,
                &provider.namespace,
                LocalBlobLimits::default(),
                &|| validation::live(&original).map_err(|_| LocalBlobError::DeadlineExceeded),
            )
            .map(|owner| (owner, provider.identity.clone()))
            .map_err(|_| unavailable())
        })
        .transpose()?;

    state
        .store
        .check_retained_installation(
            bootstrap.take_memory()?,
            crate::config::state::STARTUP_VALIDATOR_BYTES,
            &ProtectedCheckpointConfig {
                root: state.checkpoint_root.clone(),
            },
            &state.store_identity,
            DispatchCatalog::checkpoint,
            |view| {
                let durable = match &mut payloads {
                    None => false,
                    Some((owner, _)) => LocalBlobStore::bind_existing_durable_for_view(owner, view)
                        .map_err(|_| StoreError::UnsupportedFormat)?,
                };
                if !durable && blob.is_some_and(|provider| provider.durable_retention) {
                    return Err(StoreError::UnsupportedFormat);
                }
                validation::validate_offline_inventory(
                    view,
                    &state.store_identity,
                    &quotas,
                    &original,
                    if durable { payloads.as_ref() } else { None },
                )
            },
        )
        .map_err(|_| unavailable())?;
    if let Some((owner, _)) = payloads {
        owner.check_owner().map_err(|_| unavailable())?;
    }
    validation::live(&original).map_err(|_| unavailable())
}
