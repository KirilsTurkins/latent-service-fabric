use super::{invalid, token, ConfiguredProviders, ProviderIdentity};
use latent_core::PlatformError;
use serde::Deserialize;

/// One explicitly installed dispatcher to a configured local deployment.
/// Publication, exported ABI, policy and route currentness are checked by the
/// ordinary binding compiler and activation manager, never granted here.
#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct LocalServiceInstallation {
    pub identity: ProviderIdentity,
    pub deployment: String,
    pub contract: String,
}

impl ConfiguredProviders {
    pub(crate) fn local_services(&self) -> impl Iterator<Item = &LocalServiceInstallation> {
        self.local_service
            .iter()
            .chain(&self.additional_local_services)
    }

    pub(super) fn local_service_binding(
        &self,
        binding: &super::HostBinding,
    ) -> Option<&LocalServiceInstallation> {
        self.local_services().find(|local| {
            local.identity.tenant == binding.tenant
                && local.identity.service == binding.provider_service
        })
    }

    pub(super) fn validate_local_services(&self) -> Result<(), PlatformError> {
        let Some(primary) = &self.local_service else {
            return if self.additional_local_services.is_empty() {
                Ok(())
            } else {
                Err(invalid("providers.additionalLocalServices"))
            };
        };
        // One exact target per service. The ordinary binding compiler still
        // resolves the deployment and checks the live publication and grants.
        for (index, local) in self.local_services().enumerate() {
            local.validate()?;
            if local.identity.tenant != primary.identity.tenant
                || self
                    .local_services()
                    .take(index)
                    .any(|prior| prior.deployment == local.deployment)
            {
                return Err(invalid("providers.additionalLocalServices"));
            }
            if self.installation_identities().any(|other| {
                !std::ptr::eq(other, std::ptr::from_ref(&local.identity))
                    && (other.id == local.identity.id
                        || (other.tenant == local.identity.tenant
                            && other.service == local.identity.service))
            }) {
                return Err(invalid("providers.identity"));
            }
        }
        Ok(())
    }
}

impl LocalServiceInstallation {
    pub(super) fn validate(&self) -> Result<(), PlatformError> {
        self.identity.validate()?;
        if !token(&self.deployment, 128)
            || !token(&self.contract, 128)
            || self.contract == latent_capabilities::broker::SERVICE_INVOCATION_CAPABILITY
        {
            return Err(invalid("providers.localService"));
        }
        Ok(())
    }
}
