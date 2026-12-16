//! Bounded operation data. Neither an operation ID nor a digest is authority.
use latent_core::{PlatformError, PublicationId};
use latent_state::store_identity::StoreIdentity;
use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct NativeRecoveryRequest {
    pub(super) publication: String,
    #[serde(default)]
    pub(super) decoder_sources: Vec<DecoderSource>,
    pub(super) request: Action,
}

/// Descriptive signed bytes for retained rows, never another current grant.
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub(super) struct DecoderSource {
    pub component_digest: String,
    pub publication: String,
}

#[derive(Deserialize)]
#[serde(
    tag = "action",
    rename_all = "kebab-case",
    rename_all_fields = "camelCase",
    deny_unknown_fields
)]
pub(super) enum Action {
    Snapshot {
        operation_id: String,
        file: File,
    },
    InspectSnapshot {
        operation_id: String,
        file: File,
    },
    InspectNamespace {},
    InspectRetainedCapacity {},
    InspectMigration {
        operation_id: String,
    },
    InspectPayloadOwners {
        digest: String,
        size_bytes: u64,
        media_type: String,
        #[serde(default)]
        cursor: Option<PayloadOwnerCursor>,
        #[serde(default)]
        review_reclamation: bool,
    },
    ReclaimRetiredPayload {
        digest: String,
        size_bytes: u64,
        media_type: String,
        expected_view: Vec<u8>,
        reclaim_token: String,
    },
    InspectRetiredPayloads {
        #[serde(default)]
        cursor: Option<RetiredPayloadCursor>,
    },
    CompactNamespace {
        expected_view: Vec<u8>,
    },
    SweepResultBodies {
        expected_view: Vec<u8>,
        #[serde(default, deserialize_with = "maintenance_generation")]
        expected_generation: Option<u64>,
    },
    InspectResultMaintenance {},
    ExpireResultBody {
        command_id: String,
        expected_view: Vec<u8>,
        #[serde(default, deserialize_with = "maintenance_generation")]
        expected_generation: Option<u64>,
    },
    InspectPublicationEffects {
        #[serde(default)]
        cursor: Option<PublicationEffectCursor>,
    },
    InspectInboxSource {
        binding: String,
    },
    InspectInboxBroker {
        binding: String,
        #[serde(default, deserialize_with = "optional_inbox_stream_sequence")]
        stream_sequence: Option<u64>,
    },
    InspectInboxDelivery {
        binding: String,
        #[serde(deserialize_with = "inbox_stream_sequence")]
        stream_sequence: u64,
    },
    EnrollInboxSource {
        binding: String,
        expected_scope: String,
        expected_view: Vec<u8>,
        expected_checkpoint_generation: u64,
    },
    ReviewInboxPoison {
        binding: String,
        operation_id: String,
        expected_scope: String,
        expected_view: Vec<u8>,
        expected_checkpoint_generation: u64,
        expected_abort: InboxAbort,
    },
    InspectRestore {
        file: File,
        destination_root: PathBuf,
        operation_id: String,
        snapshot_digest: String,
        manifest_digest: String,
        destination_checkpoint_root: PathBuf,
        #[serde(default, deserialize_with = "restore_identity")]
        destination_store_identity: Option<StoreIdentity>,
    },
    Restore {
        file: File,
        destination_root: PathBuf,
        operation_id: String,
        snapshot_digest: String,
        manifest_digest: String,
        destination_checkpoint_root: PathBuf,
        window_acknowledgement: String,
        #[serde(default, deserialize_with = "restore_identity")]
        destination_store_identity: Option<StoreIdentity>,
    },
    StageMigration {
        operation_id: String,
        file: File,
        expected_view: Vec<u8>,
        checkpoint_digest: String,
        checkpoint_manifest_digest: String,
        #[serde(default)]
        target_writer: Option<String>,
        #[serde(default, deserialize_with = "pending_pause")]
        pending_pause: Option<[u8; 32]>,
    },
    CompleteMigration {
        operation_id: String,
        file: File,
        expected_view: Vec<u8>,
        checkpoint_digest: String,
        checkpoint_manifest_digest: String,
        #[serde(default)]
        target_writer: Option<String>,
        #[serde(default, deserialize_with = "pending_pause")]
        pending_pause: Option<[u8; 32]>,
    },
    ResumeMigration {
        operation_id: String,
        migration_operation_id: String,
        file: File,
        expected_view: Vec<u8>,
        migration_expected_view: Vec<u8>,
        checkpoint_digest: String,
        checkpoint_manifest_digest: String,
        #[serde(default, deserialize_with = "pending_pause")]
        pending_pause: Option<[u8; 32]>,
    },
    ResumeRestoredMigration {
        operation_id: String,
        migration_operation_id: String,
        file: File,
        expected_view: Vec<u8>,
        snapshot_digest: String,
        manifest_digest: String,
        window_acknowledgement: String,
    },
    Review {
        expected_view: Vec<u8>,
        snapshot_digest: String,
        window_acknowledgement: String,
    },
    InspectCloseEffects {
        operation_id: String,
        effect_ids: Vec<String>,
        reason: String,
    },
    CloseEffects {
        operation_id: String,
        plan: latent_effects::recovery_close::ClosePlan,
        acknowledgement: String,
    },
    Resume {
        operation_id: String,
        expected_view: Vec<u8>,
    },
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub(super) struct File {
    pub root: PathBuf,
    pub name: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub(super) struct InboxAbort {
    #[serde(deserialize_with = "inbox_stream_sequence")]
    pub stream_sequence: u64,
    command_id: String,
    #[serde(deserialize_with = "inbox_stream_sequence")]
    attempt_generation: u64,
    transaction_id: String,
    owner_fence: String,
}

impl InboxAbort {
    pub(super) fn selector(
        &self,
    ) -> Result<latent_commit::atomic::InboxAbortSelector, PlatformError> {
        use latent_commit::atomic::{Identity, InboxAbortSelector};
        let parse = |value: &str| {
            Identity::parse_hex(value)
                .ok()
                .filter(|value| value.bytes() != [0; 32])
                .ok_or_else(super::denied)
        };
        Ok(InboxAbortSelector {
            command: parse(&self.command_id)?,
            attempt_generation: self.attempt_generation,
            transaction: parse(&self.transaction_id)?,
            owner_fence: parse(&self.owner_fence)?,
        })
    }
}

#[derive(Deserialize, serde::Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub(super) struct PayloadOwnerCursor {
    pub view: Vec<u8>,
    pub review_digest: String,
    pub generation: String,
    pub after_owner: Vec<u8>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub(super) struct RetiredPayloadCursor {
    pub view: Vec<u8>,
    pub review_digest: String,
    pub tenant_generation: String,
    pub checkpoint_generation: String,
    pub after_head: Vec<u8>,
}

impl RetiredPayloadCursor {
    fn validate(&self) -> Result<(), PlatformError> {
        view(&self.view)?;
        super::assets::digest_bytes(&self.review_digest)?;
        for generation in [&self.tenant_generation, &self.checkpoint_generation] {
            if generation.len() > 20
                || !generation
                    .parse::<u64>()
                    .is_ok_and(|value| value != 0 && value.to_string() == *generation)
            {
                return Err(super::denied());
            }
        }
        if self.after_head.is_empty() || self.after_head.len() > 128 {
            return Err(super::denied());
        }
        Ok(())
    }
}

fn validated_restore_identity(
    identity: Option<String>,
) -> Result<Option<StoreIdentity>, latent_state::embedded::StoreError> {
    identity.map(StoreIdentity::new).transpose()
}

fn restore_identity<'de, D>(deserializer: D) -> Result<Option<StoreIdentity>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    let identity = Option::<String>::deserialize(deserializer)?;
    validated_restore_identity(identity)
        .map_err(|_| serde::de::Error::custom("invalid restore destination identity"))
}

fn maintenance_generation<'de, D>(deserializer: D) -> Result<Option<u64>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    Option::<String>::deserialize(deserializer)?
        .map(|value| {
            positive_decimal(&value)
                .ok_or_else(|| serde::de::Error::custom("invalid maintenance generation"))
        })
        .transpose()
}

fn optional_inbox_stream_sequence<'de, D>(deserializer: D) -> Result<Option<u64>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    inbox_stream_sequence(deserializer).map(Some)
}

fn inbox_stream_sequence<'de, D>(deserializer: D) -> Result<u64, D::Error>
where
    D: serde::Deserializer<'de>,
{
    let value = String::deserialize(deserializer)?;
    positive_decimal(&value)
        .ok_or_else(|| serde::de::Error::custom("invalid inbox stream sequence"))
}

fn positive_decimal(value: &str) -> Option<u64> {
    value
        .parse::<u64>()
        .ok()
        .filter(|number| *number != 0 && number.to_string() == value)
}

impl NativeRecoveryRequest {
    pub fn decode(bytes: &[u8]) -> Result<Self, PlatformError> {
        if bytes.is_empty() || bytes.len() > 16_384 {
            return Err(super::denied());
        }
        let request: Self = serde_json::from_slice(bytes).map_err(|_| super::denied())?;
        request
            .publication
            .parse::<PublicationId>()
            .map_err(|_| super::denied())?;
        if matches!(request.request, Action::InspectRetainedCapacity {})
            && !request.decoder_sources.is_empty()
        {
            return Err(super::denied());
        }
        if request.decoder_sources.len() > 3 {
            return Err(super::capacity());
        }
        for (index, source) in request.decoder_sources.iter().enumerate() {
            super::assets::digest_bytes(&source.component_digest)?;
            source
                .publication
                .parse::<PublicationId>()
                .map_err(|_| super::denied())?;
            if source.publication == request.publication
                || request.decoder_sources[..index]
                    .iter()
                    .any(|prior| prior.publication == source.publication)
            {
                return Err(super::denied());
            }
        }
        request.request.validate()?;
        Ok(request)
    }
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub(super) struct PublicationEffectCursor {
    pub after_effect: String,
    pub publication: String,
    pub view: Vec<u8>,
    pub checkpoint_generation: u64,
    pub review_digest: String,
}

impl PublicationEffectCursor {
    fn validate(&self) -> Result<(), PlatformError> {
        self.publication
            .parse::<PublicationId>()
            .map_err(|_| super::denied())?;
        if self.after_effect.len() != 64 || self.checkpoint_generation == 0 {
            return Err(super::denied());
        }
        super::assets::digest_bytes(&format!("sha256:{}", self.after_effect))?;
        super::assets::digest_bytes(&self.review_digest)?;
        view(&self.view)
    }
}

#[cfg(test)]
mod restore_target_tests;
fn pending_pause<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Option<[u8; 32]>, D::Error> {
    let digest = String::deserialize(input)?;
    super::assets::digest_bytes(&digest)
        .map(Some)
        .map_err(|_| serde::de::Error::custom("invalid dispatcher pause receipt"))
}

impl Action {
    pub(super) fn pending_pause(&self) -> Option<[u8; 32]> {
        match self {
            Self::StageMigration { pending_pause, .. }
            | Self::CompleteMigration { pending_pause, .. }
            | Self::ResumeMigration { pending_pause, .. } => *pending_pause,
            _ => None,
        }
    }

    pub(super) fn inbox_binding(&self) -> Option<&str> {
        match self {
            Self::InspectInboxSource { binding }
            | Self::InspectInboxBroker { binding, .. }
            | Self::InspectInboxDelivery { binding, .. }
            | Self::EnrollInboxSource { binding, .. }
            | Self::ReviewInboxPoison { binding, .. } => Some(binding),
            _ => None,
        }
    }

    pub(super) fn restore_destination_identity(
        &self,
        source: &StoreIdentity,
    ) -> Result<StoreIdentity, PlatformError> {
        match self {
            Self::InspectRestore {
                destination_store_identity,
                ..
            }
            | Self::Restore {
                destination_store_identity,
                ..
            } => Ok(destination_store_identity
                .clone()
                .unwrap_or_else(|| source.clone())),
            _ => Err(super::denied()),
        }
    }

    pub const fn purposes(&self) -> &'static [&'static str] {
        match self {
            Self::Snapshot { .. } | Self::InspectSnapshot { .. } => &["namespace-snapshot"],
            Self::InspectPayloadOwners {
                review_reclamation: true,
                ..
            } => &["namespace-inspect", "reclaim-retired-payload"],
            Self::InspectNamespace {}
            | Self::InspectRetainedCapacity {}
            | Self::InspectMigration { .. }
            | Self::InspectPayloadOwners { .. }
            | Self::InspectPublicationEffects { .. }
            | Self::InspectInboxSource { .. }
            | Self::InspectInboxDelivery { .. }
            | Self::InspectInboxBroker { .. } => &["namespace-inspect"],
            Self::EnrollInboxSource { .. } => &["namespace-enroll-inbox-source"],
            Self::CompactNamespace { .. } => &["state-checkpoint"],
            Self::InspectRetiredPayloads { .. } | Self::ReclaimRetiredPayload { .. } => {
                &["reclaim-retired-payload"]
            }
            Self::InspectResultMaintenance {}
            | Self::SweepResultBodies { .. }
            | Self::ExpireResultBody { .. } => &["purge-expired-payload"],
            Self::InspectRestore { .. } => &["namespace-inspect-restore"],
            Self::Restore { .. } => &["namespace-inspect-restore", "namespace-restore"],
            Self::StageMigration { .. } | Self::CompleteMigration { .. } => {
                &["namespace-schema-migrate"]
            }
            Self::Review { .. }
            | Self::ReviewInboxPoison { .. }
            | Self::InspectCloseEffects { .. }
            | Self::CloseEffects { .. } => &["namespace-review-recovery"],
            Self::Resume { .. }
            | Self::ResumeMigration { .. }
            | Self::ResumeRestoredMigration { .. } => &["namespace-resume"],
        }
    }
    #[cfg(test)]
    pub const fn reviewed_open(&self) -> bool {
        !matches!(
            self,
            Self::Snapshot { .. }
                | Self::InspectSnapshot { .. }
                | Self::InspectRestore { .. }
                | Self::Restore { .. }
        )
    }
    #[expect(
        clippy::too_many_lines,
        reason = "The closed action grammar retains every original field, digest, path and byte bound in one validator"
    )]
    fn validate(&self) -> Result<(), PlatformError> {
        let identity = |value: &str| {
            latent_core::transaction_contract::identity(value).map_err(|_| super::denied())
        };
        match self {
            Self::ResumeRestoredMigration {
                operation_id,
                migration_operation_id,
                file: input,
                expected_view,
                snapshot_digest,
                manifest_digest,
                window_acknowledgement,
            } => {
                identity(operation_id)?;
                identity(migration_operation_id)?;
                file(input)?;
                view(expected_view)?;
                super::assets::digest_bytes(snapshot_digest)?;
                super::assets::digest_bytes(manifest_digest)?;
                super::assets::digest_bytes(window_acknowledgement)?;
                Ok(())
            }
            Self::ResumeMigration {
                operation_id,
                migration_operation_id,
                file: input,
                expected_view,
                migration_expected_view,
                checkpoint_digest,
                checkpoint_manifest_digest,
                ..
            } => {
                identity(operation_id)?;
                identity(migration_operation_id)?;
                file(input)?;
                view(expected_view)?;
                view(migration_expected_view)?;
                super::assets::digest_bytes(checkpoint_digest)?;
                super::assets::digest_bytes(checkpoint_manifest_digest)?;
                Ok(())
            }
            Self::InspectPayloadOwners {
                digest,
                size_bytes,
                media_type,
                cursor,
                review_reclamation,
            } => {
                payload_selector(digest, *size_bytes, media_type)?;
                if let Some(cursor) = cursor {
                    if *review_reclamation {
                        return Err(super::denied());
                    }
                    view(&cursor.view)?;
                    super::assets::digest_bytes(&cursor.review_digest)?;
                    if cursor.generation.len() > 20
                        || !matches!(cursor.generation.parse::<u64>(), Ok(1..))
                        || cursor.after_owner.is_empty()
                        || cursor.after_owner.len() > 128
                    {
                        return Err(super::denied());
                    }
                }
                Ok(())
            }
            Self::ReclaimRetiredPayload {
                digest,
                size_bytes,
                media_type,
                expected_view,
                reclaim_token,
            } => {
                payload_selector(digest, *size_bytes, media_type)?;
                view(expected_view)?;
                super::assets::digest_bytes(reclaim_token).map(drop)
            }
            Self::InspectRetiredPayloads { cursor } => cursor
                .as_ref()
                .map_or(Ok(()), RetiredPayloadCursor::validate),
            Self::InspectNamespace {}
            | Self::InspectRetainedCapacity {}
            | Self::InspectResultMaintenance {} => Ok(()),
            Self::InspectMigration { operation_id } => identity(operation_id),
            Self::ExpireResultBody {
                command_id,
                expected_view,
                ..
            } => {
                view(expected_view)?;
                latent_commit::atomic::Identity::parse_hex(command_id)
                    .map(drop)
                    .map_err(|_| super::denied())
            }
            Self::CompactNamespace { expected_view }
            | Self::SweepResultBodies { expected_view, .. } => view(expected_view),
            Self::InspectPublicationEffects { cursor } => cursor
                .as_ref()
                .map_or(Ok(()), PublicationEffectCursor::validate),
            Self::Review {
                expected_view,
                snapshot_digest,
                window_acknowledgement,
            } => {
                view(expected_view)?;
                super::assets::digest_bytes(snapshot_digest)?;
                super::assets::digest_bytes(window_acknowledgement)?;
                Ok(())
            }
            Self::InspectInboxSource { binding }
            | Self::InspectInboxBroker { binding, .. }
            | Self::InspectInboxDelivery { binding, .. } => identity(binding),
            Self::ReviewInboxPoison {
                binding,
                operation_id,
                expected_scope,
                expected_view,
                expected_checkpoint_generation,
                expected_abort,
            } => {
                identity(operation_id)?;
                expected_abort.selector()?;
                inbox_boundary(
                    binding,
                    expected_scope,
                    expected_view,
                    *expected_checkpoint_generation,
                )
            }
            Self::EnrollInboxSource {
                binding,
                expected_scope,
                expected_view,
                expected_checkpoint_generation,
            } => inbox_boundary(
                binding,
                expected_scope,
                expected_view,
                *expected_checkpoint_generation,
            ),
            Self::InspectCloseEffects {
                operation_id,
                effect_ids,
                reason,
            } => inspect_close(operation_id, effect_ids, reason),
            Self::CloseEffects {
                operation_id,
                plan,
                acknowledgement,
            } => {
                identity(operation_id)?;
                plan.encode().map_err(|_| super::denied())?;
                super::assets::digest_bytes(acknowledgement)?;
                if plan.operation_id != *operation_id {
                    return Err(super::denied());
                }
                Ok(())
            }
            Self::Snapshot {
                operation_id,
                file: input,
            }
            | Self::InspectSnapshot {
                operation_id,
                file: input,
            } => {
                identity(operation_id)?;
                file(input)
            }
            Self::Resume {
                operation_id,
                expected_view,
            } => {
                identity(operation_id)?;
                view(expected_view)
            }
            Self::StageMigration {
                operation_id,
                file: input,
                expected_view,
                checkpoint_digest,
                checkpoint_manifest_digest,
                target_writer,
                pending_pause,
            }
            | Self::CompleteMigration {
                operation_id,
                file: input,
                expected_view,
                checkpoint_digest,
                checkpoint_manifest_digest,
                target_writer,
                pending_pause,
            } => {
                if pending_pause.is_some() && target_writer.is_none() {
                    return Err(super::denied());
                }
                if let Some(writer) = target_writer {
                    writer
                        .parse::<PublicationId>()
                        .map_err(|_| super::denied())?;
                }
                identity(operation_id)?;
                file(input)?;
                view(expected_view)?;
                super::assets::digest_bytes(checkpoint_digest)?;
                super::assets::digest_bytes(checkpoint_manifest_digest)?;
                Ok(())
            }
            Self::InspectRestore {
                file: input,
                destination_root,
                operation_id,
                snapshot_digest,
                manifest_digest,
                destination_checkpoint_root,
                ..
            }
            | Self::Restore {
                file: input,
                destination_root,
                operation_id,
                snapshot_digest,
                manifest_digest,
                destination_checkpoint_root,
                ..
            } => {
                file(input)?;
                identity(operation_id)?;
                super::assets::digest_bytes(snapshot_digest)?;
                super::assets::digest_bytes(manifest_digest)?;
                if !destination_checkpoint_root.is_absolute()
                    || destination_checkpoint_root.as_os_str().len() > 4096
                {
                    return Err(super::denied());
                }
                if !destination_root.is_absolute() || destination_root.as_os_str().len() > 4096 {
                    return Err(super::denied());
                }
                if let Self::Restore {
                    window_acknowledgement,
                    ..
                } = self
                {
                    super::assets::digest_bytes(window_acknowledgement)?;
                }
                Ok(())
            }
        }
    }
}
fn payload_selector(digest: &str, size_bytes: u64, media_type: &str) -> Result<(), PlatformError> {
    super::assets::digest_bytes(digest)?;
    if size_bytes > 1024 * 1024 * 1024
        || media_type.is_empty()
        || media_type.len() > latent_core::transaction_contract::MEDIA_TYPE_BYTES
        || !media_type.bytes().all(|byte| (32..=126).contains(&byte))
    {
        return Err(super::denied());
    }
    Ok(())
}

fn file(input: &File) -> Result<(), PlatformError> {
    if !input.root.is_absolute()
        || input.root.as_os_str().len() > 4096
        || input.name.is_empty()
        || input.name.len() > 255
        || input.name == "."
        || input.name == ".."
        || !input
            .name
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || b"._-".contains(&byte))
    {
        return Err(super::denied());
    }
    Ok(())
}
fn inspect_close(operation: &str, effects: &[String], reason: &str) -> Result<(), PlatformError> {
    latent_core::transaction_contract::identity(operation).map_err(|_| super::denied())?;
    if effects.is_empty()
        || effects.len() > latent_effects::recovery_close::EFFECTS
        || operation.chars().any(char::is_control)
        || reason.is_empty()
        || reason.len() > 128
        || reason.chars().any(char::is_control)
    {
        return Err(super::denied());
    }
    for (index, effect) in effects.iter().enumerate() {
        super::assets::digest_bytes(&format!("sha256:{effect}"))?;
        if effects[..index].contains(effect) {
            return Err(super::denied());
        }
    }
    Ok(())
}
fn inbox_boundary(
    binding: &str,
    scope: &str,
    expected_view: &[u8],
    generation: u64,
) -> Result<(), PlatformError> {
    latent_core::transaction_contract::identity(binding).map_err(|_| super::denied())?;
    view(expected_view)?;
    if generation == 0 || scope.len() != 64 {
        return Err(super::denied());
    }
    super::assets::digest_bytes(&format!("sha256:{scope}"))?;
    Ok(())
}

fn view(bytes: &[u8]) -> Result<(), PlatformError> {
    if bytes.len() == 67 && bytes.starts_with(b"NV\x02") {
        Ok(())
    } else {
        Err(super::denied())
    }
}

#[cfg(test)]
mod pending_pause_tests;

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retained_capacity_only_uses_the_installed_publication_for_namespace_inspection() {
        let publication = format!("publication:sha256:{}", "1".repeat(64));
        let mut input = serde_json::json!({
            "publication":publication, "request":{"action":"inspect-retained-capacity"}
        });
        let accepted = NativeRecoveryRequest::decode(&serde_json::to_vec(&input).unwrap()).unwrap();
        assert_eq!(accepted.request.purposes(), &["namespace-inspect"]);
        input["request"]["namespace"] = serde_json::json!("unrelated");
        assert!(NativeRecoveryRequest::decode(&serde_json::to_vec(&input).unwrap()).is_err());
        input["request"]
            .as_object_mut()
            .unwrap()
            .remove("namespace");
        input["decoderSources"] = serde_json::json!([{
            "componentDigest":format!("sha256:{}", "3".repeat(64)),
            "publication":format!("publication:sha256:{}", "2".repeat(64))
        }]);
        assert!(NativeRecoveryRequest::decode(&serde_json::to_vec(&input).unwrap()).is_err());
    }

    #[test]
    fn native_request_refuses_approval_fields_arbitrary_actions_and_malformed_original_view() {
        let publication =
            "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111";
        let valid =
            serde_json::json!({"publication":publication,"request":{"action":"inspect-namespace"}});
        assert!(NativeRecoveryRequest::decode(&serde_json::to_vec(&valid).unwrap()).is_ok());
        for request in [
            serde_json::json!({"action":"execute-guest"}),
            serde_json::json!({"action":"inspect-namespace","approved":true}),
            serde_json::json!({"action":"review","approved":true}),
            serde_json::json!({"action":"resume","operationId":"restore","expectedView":[78,86,2]}),
        ] {
            assert!(NativeRecoveryRequest::decode(
                &serde_json::to_vec(
                    &serde_json::json!({"publication":publication,"request":request})
                )
                .unwrap()
            )
            .is_err());
        }
    }

    #[test]
    fn inbox_inspection_selects_one_exact_positive_sequence() {
        let publication = format!("publication:sha256:{}", "1".repeat(64));
        let decode = |request| {
            NativeRecoveryRequest::decode(
                &serde_json::to_vec(
                    &serde_json::json!({"publication":publication,"request":request}),
                )
                .unwrap(),
            )
        };
        let mut request =
            serde_json::json!({"action":"inspect-inbox-broker","binding":"original-input"});
        assert!(matches!(
            decode(request.clone()).unwrap().request,
            Action::InspectInboxBroker {
                stream_sequence: None,
                ..
            }
        ));
        request["streamSequence"] = u64::MAX.to_string().into();
        let selected = decode(request.clone()).unwrap();
        assert!(matches!(
            selected.request,
            Action::InspectInboxBroker {
                stream_sequence: Some(u64::MAX),
                ..
            }
        ));
        assert_eq!(selected.request.purposes(), &["namespace-inspect"]);
        for invalid in [
            serde_json::Value::Null,
            serde_json::json!(17),
            serde_json::json!("0"),
            serde_json::json!("01"),
            serde_json::json!("18446744073709551616"),
        ] {
            request["streamSequence"] = invalid;
            assert!(decode(request.clone()).is_err());
        }
        request["action"] = "inspect-inbox-delivery".into();
        request["streamSequence"] = u64::MAX.to_string().into();
        let inspection = decode(request.clone()).unwrap();
        assert_eq!(inspection.request.inbox_binding(), Some("original-input"));
        assert_eq!(inspection.request.purposes(), &["namespace-inspect"]);
        assert!(matches!(
            inspection.request,
            Action::InspectInboxDelivery {
                stream_sequence: u64::MAX,
                ..
            }
        ));
        request.as_object_mut().unwrap().remove("streamSequence");
        assert!(decode(request).is_err());
    }

    #[test]
    fn native_effect_close_inspection_has_finite_original_ids_and_no_request_authority() {
        let publication = format!("publication:sha256:{}", "1".repeat(64));
        let valid = serde_json::json!({"action":"inspect-close-effects","operationId":"close-1",
            "effectIds":["a".repeat(64)],"reason":"explicitly abandon restored uncertain work"});
        let decode = |request| {
            NativeRecoveryRequest::decode(
                &serde_json::to_vec(
                    &serde_json::json!({"publication":publication,"request":request}),
                )
                .unwrap(),
            )
        };
        let accepted = decode(valid.clone()).unwrap();
        assert_eq!(accepted.request.purposes(), &["namespace-review-recovery"]);
        assert!(accepted.request.reviewed_open());
        for (key, value) in [
            ("approved", serde_json::json!(true)),
            ("effectIds", serde_json::json!([])),
            ("effectIds", serde_json::json!(vec!["a".repeat(64); 2])),
            ("effectIds", serde_json::json!(vec!["a".repeat(64); 17])),
            ("effectIds", serde_json::json!(["A".repeat(64)])),
            ("reason", serde_json::json!("request\nchanged")),
            ("operationId", serde_json::json!("close\n1")),
        ] {
            let mut rejected = valid.clone();
            rejected[key] = value;
            assert!(decode(rejected).is_err());
        }
    }

    #[test]
    fn native_decoder_sources_are_descriptive_unique_and_bounded_with_the_current_source() {
        let publication = format!("publication:sha256:{}", "1".repeat(64));
        let component = format!("sha256:{}", "a".repeat(64));
        let selector = |digit: char| {
            serde_json::json!({"componentDigest":component,
                "publication":format!("publication:sha256:{}", digit.to_string().repeat(64))})
        };
        let decode = |sources| {
            NativeRecoveryRequest::decode(
                &serde_json::to_vec(&serde_json::json!({"publication":publication,
                    "decoderSources":sources,"request":{"action":"inspect-close-effects",
                        "operationId":"close-1","effectIds":["b".repeat(64)],"reason":"resolve uncertainty"}}))
                .unwrap(),
            )
        };
        let accepted = decode(serde_json::json!([
            selector('2'),
            selector('3'),
            selector('4')
        ]))
        .unwrap();
        assert_eq!(accepted.decoder_sources.len(), 3);
        assert_eq!(accepted.request.purposes(), &["namespace-review-recovery"]);
        let mut authority = selector('2');
        authority["approved"] = true.into();
        let mut upper = selector('2');
        upper["componentDigest"] = format!("sha256:{}", "A".repeat(64)).into();
        let mut zero = selector('2');
        zero["componentDigest"] = format!("sha256:{}", "0".repeat(64)).into();
        for rejected in [
            serde_json::json!([selector('1')]),
            serde_json::json!([selector('2'), selector('2')]),
            serde_json::json!([selector('2'), selector('3'), selector('4'), selector('5')]),
            serde_json::json!([authority]),
            serde_json::json!([upper]),
            serde_json::json!([zero]),
            serde_json::json!([{"componentDigest":component,"publication":"not-a-publication"}]),
        ] {
            assert!(decode(rejected).is_err());
        }
    }
}
