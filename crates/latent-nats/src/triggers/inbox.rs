//! Trusted input history on the original pull, provider and admission owners.
mod retry;
pub use retry::ApprovedInboxRetry;
pub(super) use retry::APPROVED_RETRY_METADATA_BYTES;

use super::{config::identifier, consumer, wire, TriggerBinding, TriggerConfig};
use crate::{
    config::text,
    deferred::{qualification, JetStreamQualification},
    network::{Connection, Scope},
    protocol, EventError, Result,
};
use latent_capabilities::broker::pools::{IngressRequest, InstalledProvider};
use latent_capabilities::namespace::{CallerScope, RecoverySelection};
use latent_commit::atomic::{Identity, InboxIdentity};
use latent_core::PlatformError;
use latent_node::{transaction_runtime::NativeTransactionAdmission, InboundActivationReservation};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::sync::Arc;

/// The existing command identity protection window. An input stream must keep
/// accepted history for at least the same window, or retain it without age eviction.
pub const INBOX_IDENTITY_RETENTION_MILLIS: u64 = 604_800_000;

/// Closed operator opt-in. Credentials, consumer display names, delivery counts
/// and activation IDs never select the durable processing identity.
#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TransactionalBinding {
    pub processing_scope: String,
    pub namespace: String,
    pub incarnation: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub entity: Option<String>,
    pub qualification: JetStreamQualification,
    pub duplicate_window_millis: u64,
    pub state_read_bytes: u64,
    pub state_write_bytes: u64,
    pub effect_count: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub approved_retry: Option<Box<ApprovedInboxRetry>>,
}
impl TransactionalBinding {
    pub(super) fn validate(&self, binding: &TriggerBinding, config: &TriggerConfig) -> Result<()> {
        // A printable trigger subject is sufficient for stateless delivery, but
        // transactional execution and replay require this exact recovery caller.
        // Validate with the authority owner rather than a second identity grammar.
        CallerScope::derive(&binding.principal(), &RecoverySelection::OriginalCaller)
            .map_err(|_| EventError::InvalidEvent)?;
        if !identifier(&self.processing_scope)
            || self.processing_scope.capacity() > 128
            || !text(&self.namespace, 128)
            || self.namespace.capacity() > 128
            || self.incarnation == 0
            || self
                .entity
                .as_ref()
                .is_some_and(|entity| !text(entity, 128) || entity.capacity() > 128)
            || !(1000..=86_400_000).contains(&self.duplicate_window_millis)
            || binding.budget.child_calls != 0
            || binding.budget.outbound_requests != 0
            || self.state_read_bytes > 8 * 1024 * 1024
            || self.state_write_bytes > 8 * 1024 * 1024
            || self.effect_count > 32
        {
            return Err(EventError::InvalidEvent);
        }
        if let Some(retry) = &self.approved_retry {
            retry.validate()?;
        }
        self.qualification.validate_limits(
            config.maximum_payload_bytes + 5120,
            INBOX_IDENTITY_RETENTION_MILLIS,
        )
    }
}

impl TriggerBinding {
    /// Describe the exact source required by both startup and delivery.
    /// A configuration description supplies no authority to create history.
    pub fn inbox_scope(&self, provider: &str) -> Result<latent_state::inbox_scope::InboxScope> {
        let selected = self
            .transaction
            .as_ref()
            .ok_or(EventError::PermissionDenied)?;
        if !text(provider, 128) {
            return Err(EventError::PermissionDenied);
        }
        Ok(latent_state::inbox_scope::InboxScope {
            tenant: self.tenant.clone(),
            namespace: selected.namespace.clone(),
            incarnation: selected.incarnation,
            entity: selected.entity.clone(),
            processing_scope: selected.processing_scope.clone(),
            provider: provider.into(),
            stream: self.stream.clone(),
            stream_created: selected.qualification.stream_created.clone(),
        })
    }
}

/// The installed host implements this seam using its normal command factory.
/// The reservation is the original prepaid input/admission owner. The delivery
/// can only be constructed by this provider after authenticated qualification.
pub trait InboxAdmissionFactory: Send + Sync {
    fn admission(
        &self,
        reservation: &InboundActivationReservation,
        delivery: &InboxDelivery,
    ) -> std::result::Result<Arc<NativeTransactionAdmission>, PlatformError>;
}

/// Bounded descriptive identity captured from a trusted broker delivery. It
/// grants no namespace, publication or command authority by itself.
#[derive(Clone, Debug)]
pub struct InboxDelivery {
    tenant: String,
    namespace: String,
    incarnation: u64,
    processing_scope: String,
    client_id: String,
    identity: InboxIdentity,
    scope: latent_state::inbox_scope::InboxScope,
    approved_retry: Option<Box<ApprovedInboxRetry>>,
}
impl InboxDelivery {
    #[must_use]
    pub fn tenant(&self) -> &str {
        &self.tenant
    }
    #[must_use]
    pub fn namespace(&self) -> &str {
        &self.namespace
    }
    #[must_use]
    pub const fn incarnation(&self) -> u64 {
        self.incarnation
    }
    #[must_use]
    pub fn processing_scope(&self) -> &str {
        &self.processing_scope
    }
    #[must_use]
    pub fn client_id(&self) -> &str {
        &self.client_id
    }
    #[must_use]
    pub fn identity(&self) -> &InboxIdentity {
        &self.identity
    }

    /// Describes the qualified input origin. It is not a custody grant.
    #[must_use]
    pub fn scope(&self) -> &latent_state::inbox_scope::InboxScope {
        &self.scope
    }

    /// The node's protected one-delivery retry selector. It still has to pass
    /// admission against the actual original input, scope and abort receipt.
    pub fn retry_selection(
        &self,
    ) -> Result<Option<latent_node::transaction_runtime::TransactionRetrySelection>> {
        self.approved_retry
            .as_deref()
            .map(ApprovedInboxRetry::selection)
            .transpose()
    }

    pub(super) fn capture(
        provider: &InstalledProvider,
        binding: &TriggerBinding,
        qualified: QualifiedStream,
        sequence: u64,
        payload: &[u8],
    ) -> Result<Self> {
        capture(provider.logical_id(), binding, qualified, sequence, payload)
    }

    pub(super) fn matches(&self, record: &latent_commit::atomic::CommandRecord) -> bool {
        let key = record.key();
        key.tenant == self.tenant
            && key.namespace == self.namespace
            && key.incarnation == self.incarnation.to_string()
            && key.entity == self.scope.entity
            && key.client_key == self.client_id
            && record.inbox_identity() == Some(&self.identity)
    }
}

#[expect(
    clippy::needless_pass_by_value,
    reason = "Consume the authenticated stream qualification for this delivery"
)]
fn capture(
    provider: &str,
    binding: &TriggerBinding,
    qualified: QualifiedStream,
    sequence: u64,
    payload: &[u8],
) -> Result<InboxDelivery> {
    if sequence == 0 || qualified.binding != binding_identity(binding)? {
        return Err(EventError::PermissionDenied);
    }
    let selected = binding
        .transaction
        .as_ref()
        .ok_or(EventError::PermissionDenied)?;
    let scope = binding.inbox_scope(provider)?;
    let binding_id = scope
        .input_binding()
        .map_err(|_| EventError::InvalidEvent)?;
    let payload_digest = Identity::parse_hex(&format!(
        "{:x}",
        latent_core::digest::HexDigest(Sha256::digest(payload))
    ))
    .map_err(|_| EventError::InvalidEvent)?;
    let identity = InboxIdentity {
        provider: provider.into(),
        binding: binding_id,
        message: sequence.to_string(),
        payload_digest,
    };
    let client_id = identity
        .command_key()
        .map_err(|_| EventError::InvalidEvent)?;
    Ok(InboxDelivery {
        tenant: scope.tenant.clone(),
        namespace: scope.namespace.clone(),
        incarnation: scope.incarnation,
        processing_scope: scope.processing_scope.clone(),
        client_id,
        approved_retry: selected
            .approved_retry
            .as_ref()
            .filter(|retry| retry.stream_sequence == identity.message)
            .cloned(),
        identity,
        scope,
    })
}

fn identity(domain: &[u8], parts: &[&[u8]]) -> Identity {
    let mut hash = Sha256::new();
    hash.update(domain);
    for part in parts {
        hash.update((part.len() as u64).to_le_bytes());
        hash.update(part);
    }
    Identity::parse_hex(&format!(
        "{:x}",
        latent_core::digest::HexDigest(hash.finalize())
    ))
    .expect("fixed SHA-256 encoding")
}

fn binding_identity(binding: &TriggerBinding) -> Result<Identity> {
    let selected = binding
        .transaction
        .as_ref()
        .ok_or(EventError::PermissionDenied)?;
    let bytes = serde_json::to_vec(&(
        binding.tenant.as_str(),
        binding.stream.as_str(),
        binding.filter_subject.as_str(),
        selected,
    ))
    .map_err(|_| EventError::InvalidEvent)?;
    Ok(identity(b"lsf-qualified-input-binding-v1\0", &[&bytes]))
}

pub(super) struct QualifiedStream {
    binding: Identity,
    pub(super) history: qualification::StreamHistory,
}

/// Recheck the selected stream and the original physical consumer around one
/// delivery. Across polls, a replacement consumer keeps the logical inbox scope.
pub(super) async fn requalify_delivery(
    connection: &mut Connection,
    request: &IngressRequest,
    binding: &TriggerBinding,
    config: &TriggerConfig,
    inbox: &str,
    original_consumer: &str,
    sequence: u64,
) -> Result<QualifiedStream> {
    let observed = consumer::check(connection, request, binding, config, inbox).await?;
    if observed.as_deref() != Some(original_consumer) {
        return Err(EventError::PermissionDenied);
    }
    let qualified = qualify(connection, request, binding, inbox).await?;
    qualified.history.require_in_range(sequence)?;
    Ok(qualified)
}

/// Reuse the authenticated transport, literal stream validator and bounded
/// ingress request. No publisher, second connection or cached qualification.
pub(super) async fn qualify(
    connection: &mut Connection,
    request: &IngressRequest,
    binding: &TriggerBinding,
    inbox: &str,
) -> Result<QualifiedStream> {
    let selected = binding
        .transaction
        .as_ref()
        .ok_or(EventError::PermissionDenied)?;
    if connection.server_version.as_deref() != Some(&selected.qualification.server_version) {
        return Err(EventError::PermissionDenied);
    }
    request.begin_operation()?;
    let scope = Scope::from(request);
    protocol::subscribe(connection, scope, inbox).await?;
    wire::send(
        connection,
        scope,
        &format!("$JS.API.STREAM.INFO.{}", binding.stream),
        inbox,
        b"",
    )
    .await?;
    let response = wire::receive(connection, scope, &[inbox], 8192).await?;
    if response.reply.is_some() || response.headers != 0 {
        return Err(EventError::Unavailable);
    }
    let history = qualification::validate_stream_response(
        response.payload(),
        &selected.qualification,
        &binding.stream,
        &[&binding.filter_subject],
        selected.duplicate_window_millis,
        false,
    )?
    .ok_or(EventError::Unavailable)?;
    Ok(QualifiedStream {
        binding: binding_identity(binding)?,
        history,
    })
}

#[cfg(test)]
mod tests;
