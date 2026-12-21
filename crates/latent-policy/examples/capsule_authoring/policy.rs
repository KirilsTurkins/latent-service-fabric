use base64::{engine::general_purpose::STANDARD, Engine};
use latent_policy::supply_chain::SupplyChainPolicy;
#[cfg(test)]
use latent_signing::BuildObservation;
use latent_signing::{
    BuildSource, BuilderPolicy, ProvenanceLimits, PublisherPolicy, SignatureLimits,
};
use serde_json::json;

#[cfg(test)]
use super::BUILDER;
#[cfg(test)]
use super::TENANT;
use super::{Result, DEMO_VALIDITY_SECONDS, PUBLISHER};

#[cfg(test)]
pub(super) fn create(
    now: u64,
    publisher_key: &[u8; 32],
    builder_key: &[u8; 32],
    builds: &[&BuildObservation],
) -> Result<(SupplyChainPolicy, Vec<u8>)> {
    let assignments = builds
        .iter()
        .map(|build| {
            (
                BUILDER,
                builder_key,
                build.build_type.as_str(),
                &build.source,
            )
        })
        .collect::<Vec<_>>();
    create_for_builders(TENANT, now, publisher_key, &assignments, 1)
}

pub(super) fn create_for_builders(
    tenant: &str,
    now: u64,
    publisher_key: &[u8; 32],
    builds: &[(&str, &[u8; 32], &str, &BuildSource)],
    generation: u64,
) -> Result<(SupplyChainPolicy, Vec<u8>)> {
    let publisher = json!({"formatVersion":1,"scope":tenant,"generation":generation,"validFrom":now-60,"validUntil":now+3600,
        "maxSignatureLifetimeSeconds":2000,"maxProofAgeSeconds":DEMO_VALIDITY_SECONDS,
        "keys":[{"publisherId":PUBLISHER,"publicKey":STANDARD.encode(publisher_key),"validFrom":now-60,"validUntil":now+3600}]});
    let mut requirements = std::collections::BTreeMap::new();
    let mut keys = std::collections::BTreeSet::new();
    for (builder_id, builder_key, build_type, source) in builds {
        keys.insert((builder_id, builder_key));
        requirements.insert(
            (
                (*builder_id).to_owned(),
                source.repository.clone(),
                source.revision.clone(),
                source.snapshot_digest.clone(),
                (*build_type).to_owned(),
            ),
            json!({
            "builderId":builder_id,"buildType":build_type,
            "sourceRepository":source.repository,"sourceRevision":source.revision,
            "sourceSnapshotDigest":source.snapshot_digest,"requireReproducible":false}),
        );
    }
    let builder = json!({"formatVersion":1,"scope":tenant,"generation":generation,"validFrom":now-60,"validUntil":now+3600,
        "maxSignatureLifetimeSeconds":2000,"maxProofAgeSeconds":DEMO_VALIDITY_SECONDS,
        "keys":keys.into_iter().map(|(id,key)| json!({"builderId":id,"publicKey":STANDARD.encode(key),"validFrom":now-60,"validUntil":now+3600})).collect::<Vec<_>>(),
        "requirements":requirements.into_values().collect::<Vec<_>>()});
    let publisher_digest =
        PublisherPolicy::from_json(&serde_json::to_vec(&publisher)?, SignatureLimits::default())?
            .digest()
            .to_string();
    let builder_digest =
        BuilderPolicy::from_json(&serde_json::to_vec(&builder)?, ProvenanceLimits::default())?
            .digest()
            .to_string();
    let value = json!({"formatVersion":1,"generation":generation,"scope":tenant,"validFrom":now-60,"validUntil":now+3600,
        "tenants":[{"tenant":tenant,"publishers":[PUBLISHER]}],"publisher":publisher,"builder":builder,
        "publisherRevocations":{"formatVersion":1,"scope":tenant,"policyDigest":publisher_digest,"generation":generation,"validFrom":now-60,"validUntil":now+3600,"revokedKeys":[],"revokedPublishers":[]},
        "builderRevocations":{"formatVersion":1,"scope":tenant,"policyDigest":builder_digest,"generation":generation,"validFrom":now-60,"validUntil":now+3600,"revokedKeys":[],"revokedBuilders":[]},
        "sbom":{"formatVersion":1,"embedded":"required","detached":"optional","requireSource":[],"requireLicense":[]}});
    let document = serde_json::to_vec(&value)?;
    let policy = SupplyChainPolicy::from_json(&document).map_err(|error| error.message)?;
    Ok((policy, document))
}

#[cfg(test)]
mod tests;
