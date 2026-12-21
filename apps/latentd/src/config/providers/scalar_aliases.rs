use latent_core::PlatformError;
use serde::Deserialize;

use super::{invalid, ConfiguredProviders, HostBinding, ProviderIdentity};

/// An explicit logical identity for an already installed scalar or activation-local registration.
/// The original registration, implementation, epoch and resource limits remain.
#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ScalarAlias {
    pub source: String,
    pub identity: ProviderIdentity,
    /// Select only the installed native-thread start companion of an activation runtime.
    #[serde(default)]
    pub native_threads_only: bool,
}

impl ConfiguredProviders {
    fn scalar_sources(&self) -> [(Option<&ProviderIdentity>, &'static str); 6] {
        [
            (
                self.clock_monotonic.as_ref().map(|value| &value.identity),
                "latent:clock/monotonic@0.1.0",
            ),
            (
                self.clock_wall.as_ref().map(|value| &value.identity),
                "latent:clock/wall@0.1.0",
            ),
            (
                self.random.as_ref().map(|value| &value.identity),
                "latent:random/random@0.1.0",
            ),
            (
                self.context.as_ref().map(|value| &value.identity),
                "latent:context/context@0.1.0",
            ),
            (
                self.log.as_ref().map(|value| &value.identity),
                "latent:log/log@0.1.0",
            ),
            (
                self.activation_runtime
                    .as_ref()
                    .map(|value| &value.identity),
                latent_core::activation_runtime::CAPABILITY,
            ),
        ]
    }

    fn scalar_source(
        &self,
        source: &str,
    ) -> Result<(&ProviderIdentity, &'static str), PlatformError> {
        let mut found = self
            .scalar_sources()
            .into_iter()
            .filter_map(|(value, contract)| {
                value
                    .filter(|identity| identity.id == source)
                    .map(|identity| (identity, contract))
            });
        let selected = found
            .next()
            .ok_or_else(|| invalid("providers.scalarAliases.source"))?;
        if found.next().is_some()
            || self
                .installation_identities()
                .filter(|value| value.id == source)
                .count()
                != 1
        {
            return Err(invalid("providers.scalarAliases.source"));
        }
        Ok(selected)
    }

    fn alias_source(
        &self,
        alias: &ScalarAlias,
    ) -> Result<(&ProviderIdentity, &'static str), PlatformError> {
        let (identity, contract) = self.scalar_source(&alias.source)?;
        if !alias.native_threads_only {
            return Ok((identity, contract));
        }
        if contract != latent_core::activation_runtime::CAPABILITY
            || !self
                .activation_runtime
                .as_ref()
                .is_some_and(|runtime| runtime.native_threads)
        {
            return Err(invalid("providers.scalarAliases.nativeThreadsOnly"));
        }
        Ok((identity, "latent:runtime-native/threads@0.1.0"))
    }

    pub(in crate::config) fn installation_identities(
        &self,
    ) -> impl Iterator<Item = &ProviderIdentity> {
        [
            self.http.as_ref().map(|v| &v.identity),
            self.outbound_streams.as_ref().map(|v| &v.identity),
            self.http_streaming.as_ref().map(|v| &v.identity),
            self.activation_runtime.as_ref().map(|v| &v.identity),
            self.blob.as_ref().map(|v| &v.identity),
            self.secrets.as_ref().map(|v| &v.identity),
            self.metrics.as_ref().map(|v| &v.identity),
            self.local_service.as_ref().map(|v| &v.identity),
            self.events.as_ref().map(|v| &v.identity),
            self.clock_monotonic.as_ref().map(|v| &v.identity),
            self.clock_wall.as_ref().map(|v| &v.identity),
            self.random.as_ref().map(|v| &v.identity),
            self.context.as_ref().map(|v| &v.identity),
            self.log.as_ref().map(|v| &v.identity),
        ]
        .into_iter()
        .flatten()
        .chain(
            self.additional_http_streaming
                .iter()
                .map(|value| &value.identity),
        )
        .chain(
            self.additional_local_services
                .iter()
                .map(|value| &value.identity),
        )
    }

    pub(super) fn descriptor_count(&self) -> usize {
        let native_companion = self
            .activation_runtime
            .as_ref()
            .is_some_and(|runtime| runtime.native_threads);
        self.installation_identities().count()
            + self.scalar_aliases.len()
            + usize::from(native_companion)
    }

    pub(super) fn validate_scalar_aliases(&self) -> Result<(), PlatformError> {
        // Retain the original runtime's fourteen descriptor slots. Aliases do
        // not register another implementation or enlarge any original ledger.
        if self.scalar_aliases.capacity() > 16 || self.descriptor_count() > 14 {
            return Err(invalid("providers.scalarAliases.capacity"));
        }
        for (index, alias) in self.scalar_aliases.iter().enumerate() {
            alias.identity.validate()?;
            let (source, contract) = self.alias_source(alias)?;
            if alias.identity.epoch != source.epoch
                || self
                    .installation_identities()
                    .any(|value| value.id == alias.identity.id)
                || self.scalar_aliases[..index]
                    .iter()
                    .any(|value| value.identity.id == alias.identity.id)
            {
                return Err(invalid("providers.scalarAliases.identity"));
            }
            let same_scope = |value: &ProviderIdentity| {
                value.tenant == alias.identity.tenant && value.service == alias.identity.service
            };
            if (alias.native_threads_only && same_scope(source))
                || self
                    .scalar_sources()
                    .into_iter()
                    .any(|(value, other)| other == contract && value.is_some_and(same_scope))
                || self.scalar_aliases[..index].iter().any(|value| {
                    same_scope(&value.identity)
                        && self
                            .alias_source(value)
                            .is_ok_and(|(_, other)| other == contract)
                })
            {
                return Err(invalid("providers.scalarAliases.scope"));
            }
        }
        Ok(())
    }

    pub(super) fn scalar_alias_binding(
        &self,
        binding: &HostBinding,
    ) -> Result<Option<&ProviderIdentity>, PlatformError> {
        for alias in &self.scalar_aliases {
            let (_, contract) = self.alias_source(alias)?;
            if binding.contract == contract
                && binding.tenant == alias.identity.tenant
                && binding.provider_service == alias.identity.service
            {
                return Ok(Some(&alias.identity));
            }
        }
        Ok(None)
    }
}
