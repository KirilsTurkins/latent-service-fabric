//! Exact native installation pins. These declarations never enable a rule.
use latent_core::PlatformError;
use serde::Deserialize;

configuration_object! {
#[derive(Clone)]
pub struct DeferredHttpConfig {
    pub requirements_digest: String,
    pub provider_id: String,
    pub provider_incarnation: String,
    pub credential_reference: String,
    pub staging_binding: String,
    pub staging_policies: Vec<String>,
    pub dispatch_binding: String,
    pub dispatch_policies: Vec<String>,
    #[serde(default, deserialize_with = "authority_present")]
    pub dispatch_authority: Option<DeferredDispatchAuthority>,
    #[serde(default, deserialize_with = "source_present")]
    pub retained_dispatch: Option<RetainedHttpSource>,
}
}

configuration_object! {
#[derive(Clone)]
pub struct DeferredDispatchAuthority {
    pub format_version: u32,
    pub mode: String,
}
}

configuration_object! {
#[derive(Clone)]
pub struct DeferredEventConfig {
    pub requirements_digest: String,
    pub provider_id: String,
    pub provider_incarnation: String,
    pub credential_reference: String,
    pub staging_binding: String,
    pub staging_policies: Vec<String>,
    pub dispatch_binding: String,
    pub dispatch_policies: Vec<String>,
    pub dispatch_authority: DeferredDispatchAuthority,
}
}
fn authority_present<'de, D: serde::Deserializer<'de>>(
    source: D,
) -> Result<Option<DeferredDispatchAuthority>, D::Error> {
    DeferredDispatchAuthority::deserialize(source).map(Some)
}

pub(super) fn present<'de, D: serde::Deserializer<'de>>(
    source: D,
) -> Result<Option<DeferredHttpConfig>, D::Error> {
    DeferredHttpConfig::deserialize(source).map(Some)
}
pub(super) fn event_present<'de, D: serde::Deserializer<'de>>(
    source: D,
) -> Result<Option<DeferredEventConfig>, D::Error> {
    DeferredEventConfig::deserialize(source).map(Some)
}

impl DeferredEventConfig {
    pub(super) fn validate(&self) -> Result<(), PlatformError> {
        super::checked_digest(&self.requirements_digest)?;
        if self.dispatch_authority.format_version != 1
            || self.dispatch_authority.mode != "signed-service-integration"
        {
            return Err(super::super::invalid(
                "state.deferredEvent.dispatchAuthority",
            ));
        }
        if self.provider_incarnation.len() != 64
            || !self
                .provider_incarnation
                .bytes()
                .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
        {
            return Err(super::super::invalid(
                "state.deferredEvent.providerIncarnation",
            ));
        }
        for text in [
            &self.provider_id,
            &self.credential_reference,
            &self.staging_binding,
            &self.dispatch_binding,
        ] {
            super::checked_identity(text)?;
        }
        for policies in [&self.staging_policies, &self.dispatch_policies] {
            if policies.is_empty() || policies.len() > 8 {
                return Err(super::super::invalid("state.deferredEvent.policies"));
            }
            for (index, policy) in policies.iter().enumerate() {
                super::checked_identity(policy)?;
                if policies[..index].contains(policy) {
                    return Err(super::super::invalid("state.deferredEvent.policies"));
                }
            }
        }
        Ok(())
    }
}
configuration_object! {
#[derive(Clone)]
pub struct RetainedHttpSource {
    pub publication: String,
    pub component_digest: String,
    pub companion_digest: String,
    pub requirements_digest: String,
}
}

fn source_present<'de, D: serde::Deserializer<'de>>(
    source: D,
) -> Result<Option<RetainedHttpSource>, D::Error> {
    RetainedHttpSource::deserialize(source).map(Some)
}

impl super::OperationSettings {
    pub(crate) fn retained_http(&self) -> Result<Option<Self>, PlatformError> {
        let Some(pin) = self
            .deferred_http
            .as_ref()
            .and_then(|http| http.retained_dispatch.as_ref())
        else {
            return Ok(None);
        };
        let mut original = self.clone();
        original.component = latent_core::ReleaseDigest(pin.component_digest.clone());
        original.publication = pin
            .publication
            .parse()
            .map_err(|_| super::super::invalid("state.retainedDispatch.publication"))?;
        original.companion_digest.clone_from(&pin.companion_digest);
        let config = original
            .deferred_http
            .as_mut()
            .ok_or_else(|| super::super::invalid("state.retainedDispatch"))?;
        config
            .requirements_digest
            .clone_from(&pin.requirements_digest);
        config.retained_dispatch = None;
        Ok(Some(original))
    }
}

impl DeferredHttpConfig {
    pub(super) fn validate(&self) -> Result<(), PlatformError> {
        super::checked_digest(&self.requirements_digest)?;
        if let Some(source) = &self.retained_dispatch {
            if !self.service_integration() || self.requires_denied_http_import() {
                return Err(super::super::invalid("state.deferredHttp.retainedDispatch"));
            }
            super::checked_digest(&source.component_digest)?;
            super::checked_digest(&source.companion_digest)?;
            super::checked_digest(&source.requirements_digest)?;
            source
                .publication
                .parse::<latent_core::PublicationId>()
                .map_err(|_| super::super::invalid("state.retainedDispatch.publication"))?;
        }
        if self.dispatch_authority.as_ref().is_some_and(|authority| {
            authority.format_version != 1
                || !matches!(
                    authority.mode.as_str(),
                    "signed-service-integration" | "signed-service-integration-deny-guest-http"
                )
        }) {
            return Err(super::super::invalid(
                "state.deferredHttp.dispatchAuthority",
            ));
        }
        if self.provider_incarnation.len() != 64
            || !self
                .provider_incarnation
                .bytes()
                .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
        {
            return Err(super::super::invalid(
                "state.deferredHttp.providerIncarnation",
            ));
        }
        for text in [
            &self.provider_id,
            &self.credential_reference,
            &self.staging_binding,
            &self.dispatch_binding,
        ] {
            super::checked_identity(text)?;
        }
        for policies in [&self.staging_policies, &self.dispatch_policies] {
            if policies.is_empty() || policies.len() > 8 {
                return Err(super::super::invalid("state.deferredHttp.policies"));
            }
            for (index, policy) in policies.iter().enumerate() {
                super::checked_identity(policy)?;
                if policies[..index].contains(policy) {
                    return Err(super::super::invalid("state.deferredHttp.policies"));
                }
            }
        }
        Ok(())
    }
    pub(crate) fn service_integration(&self) -> bool {
        self.dispatch_authority.is_some()
    }

    pub(crate) fn requires_denied_http_import(&self) -> bool {
        self.dispatch_authority
            .as_ref()
            .is_some_and(|authority| authority.mode == "signed-service-integration-deny-guest-http")
    }
}
