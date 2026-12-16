//! Actual namespace management over the node's single protected engine.
mod audit;
mod authorization;
mod captured_binding;
mod clock;
mod command_result;
pub use command_result::CommandRetentionStatus;
mod floor_release;
mod state_receipt;
pub use clock::{DisabledStateMaintenanceClock, StateMaintenanceClock};
mod dispatcher;
mod effects;
mod entities;
mod inspection;
mod mutation;
mod recovery;
mod recovery_bindings;
mod response;
pub use recovery::StateManagementRecoveryAdmission;
pub use recovery_bindings::{ResultDelegation, StateManagementRecoveryBinding};
#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
mod tests;

use super::{OwnedPhase4Response, Phase4Call, Phase4Runtime};
use crate::{
    invocation::AuthenticatedInvocationContext,
    management::{ManagementDecision, ManagementOperation, ManagementPolicy},
};
use latent_artifacts::{ArtifactRepository, PublicationRef};
use latent_core::{
    ActivationClock, BoxFuture, PlatformError, PlatformErrorCode, ReleaseDigest, ServiceId,
    StateNamespaceId,
};
use latent_node::PolicyCallBinding;
use latent_policy::capability::PolicyStore;
use latent_rpc::{control::v1 as c, phase4 as contract};
use latent_state::{
    namespace::{catalog::NamespaceCatalog, NamespaceError, NamespaceQuota},
    protected_store::{ProtectedStoreError, ProtectedStoreOwner},
    store_io::StoreIoError,
};
#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
use std::time::Duration;
use std::{sync::Arc, time::Instant};

/// Actual retained request/work/response admission. The implementation belongs
/// to the node's bounded recovery owner (#397), not an alternate wire pool.
pub trait StateManagementAdmission: Send + Sync {
    /// Projects the actual installed global owner. Equal configuration is not
    /// identity, and constructing a replacement pool cannot satisfy this port.
    fn native_capacity(&self) -> latent_core::native_capacity::NativeCapacityOwner;
    /// Reserve before returning the operation future. `request_bytes` includes
    /// the decoded request; `work_bytes` includes all native page/codec buffers.
    fn reserve_recovery(
        &self,
        request_bytes: usize,
        work_bytes: usize,
        response_bytes: usize,
        deadline: Instant,
    ) -> Result<Arc<dyn StateManagementReservation>, PlatformError>;
}
pub trait StateManagementReservation: Send + Sync {
    /// Identity of the actual retained affine reservation, without re-admission.
    fn uses_native_capacity(
        &self,
        owner: &latent_core::native_capacity::NativeCapacityOwner,
    ) -> bool;
    fn reserved_response_bytes(&self) -> usize;
    /// The real owner's short currentness/cancellation fence, without I/O.
    fn with_live(&self, action: &mut dyn FnMut()) -> Result<(), PlatformError>;
    /// Further narrow the original reservation by the durable result cutoff.
    fn with_live_until(
        &self,
        _deadline: Instant,
        _action: &mut dyn FnMut(),
    ) -> Result<(), PlatformError> {
        Err(unsupported())
    }
    /// Joint currentness of this original management reservation and another
    /// reservation from the same actual owner. Implementations fail closed.
    fn with_live_pair_until(
        &self,
        _other: &latent_core::native_capacity::NativeReservation,
        _deadline: Instant,
        _action: &mut dyn FnMut(),
    ) -> Result<(), PlatformError> {
        Err(unsupported())
    }
}

/// Trusted installed target constraints. Descriptive configuration grants no
/// authority: the exact artifact owner and current policy must both seal access.
pub struct StateManagementBinding {
    pub publication: PublicationRef,
    pub component: ReleaseDigest,
    pub service: ServiceId,
    pub namespace: StateNamespaceId,
    pub incarnation: u64,
    pub state_schema: String,
    pub result_policy: String,
    pub result_delegation: Option<ResultDelegation>,
    pub maximum_quota: NamespaceQuota,
    pub state: PolicyCallBinding,
}
pub struct StateManagementServices {
    pub store: Arc<ProtectedStoreOwner>,
    pub namespaces: Arc<NamespaceCatalog>,
    pub policy: Arc<PolicyStore>,
    pub artifacts: Arc<dyn ArtifactRepository>,
    pub authorization: Arc<dyn ManagementPolicy>,
    pub admission: Arc<dyn StateManagementAdmission>,
    pub maintenance: Arc<latent_commit::atomic::ResultMaintenanceOwner>,
    pub maintenance_clock: Arc<dyn StateMaintenanceClock>,
    pub clock: Arc<dyn ActivationClock>,
    pub audit: Option<latent_audit::AuditHandle>,
}
struct Inner {
    services: StateManagementServices,
    bindings: Vec<captured_binding::CapturedBinding>,
    dispatcher: Option<latent_effects::runtime::DispatcherManagementPort>,
    recovery_bindings: Option<Vec<StateManagementRecoveryBinding>>,
    command_source: Option<latent_effects::runtime::CommandAdmissionSource>,
    result_payload_verifier: Option<Arc<latent_commit::atomic::ResultPayloadVerifier>>,
    resident_metadata: Vec<Arc<latent_core::native_capacity::NativeBufferPermit>>,
}
struct AdmittedRequest {
    context: AuthenticatedInvocationContext,
    request: contract::Request,
    binding: Option<Arc<StateManagementBinding>>,
    node_decision: Option<Arc<dyn ManagementDecision>>,
    deadline: Instant,
    permit: Arc<dyn StateManagementReservation>,
}
#[derive(Clone)]
pub struct StateManagementBackend(Arc<Inner>);
const WORK_BYTES: usize = 8 * 1024 * 1024;
const RESPONSE_BYTES: usize = 4 * contract::MAX_RESPONSE_BYTES + 16384;

impl StateManagementBackend {
    /// Closed archive byte/key decoder only. Complete current namespace linkage
    /// is still required by validate_operation_row and the original census.
    pub fn validate_operation_bytes(
        key: &latent_state::embedded::RowKey,
        bytes: &[u8],
    ) -> Result<(), latent_state::embedded::StoreError> {
        state_receipt::validated_bytes(key, bytes).map(|_| ())
    }

    pub fn validate_operation_row(
        view: &latent_state::embedded::ReadView,
        key: &latent_state::embedded::RowKey,
        bytes: &[u8],
    ) -> Result<(), latent_state::embedded::StoreError> {
        state_receipt::validate_row(view, key, bytes)
    }

    pub fn tenant_metadata_contribution(
        view: &latent_state::embedded::ReadView,
        key: &latent_state::embedded::RowKey,
        bytes: &[u8],
    ) -> Result<latent_state::tenant::TenantCensusContribution, latent_state::embedded::StoreError>
    {
        state_receipt::tenant_contribution(view, key, bytes)
    }

    pub fn new(
        services: StateManagementServices,
        bindings: Vec<StateManagementBinding>,
    ) -> Result<Self, PlatformError> {
        Self::construct(services, bindings, None, Vec::new())
    }

    /// Actual inline vector footprint, paid before captured bindings allocate.
    pub fn captured_effect_binding_bytes(capacity: usize) -> Result<u64, PlatformError> {
        captured_binding::bytes(capacity)
    }

    /// Input/captured vector overlap, existing Arc cells and actual owned
    /// capacities. The original asset metadata remains separately covered.
    pub fn captured_effect_binding_peak_bytes(
        bindings: &Vec<StateManagementBinding>,
    ) -> Result<u64, PlatformError> {
        captured_binding::peak_bytes(bindings)
    }

    /// Trusted source capture only. This tag selects no caller and grants no
    /// permission; each original effect still needs exact current data access.
    pub fn new_with_captured_effect_recovery(
        services: StateManagementServices,
        bindings: Vec<StateManagementBinding>,
        selection: &latent_capabilities::namespace::RecoverySelection,
        memory: Vec<Arc<latent_core::native_capacity::NativeBufferPermit>>,
        retained_asset_bytes: u64,
    ) -> Result<Self, PlatformError> {
        let mode = captured_binding::prepaid(
            &services,
            selection,
            &memory,
            &bindings,
            retained_asset_bytes,
        )?;
        Self::construct(services, bindings, Some(mode), memory)
    }

    fn construct(
        services: StateManagementServices,
        bindings: Vec<StateManagementBinding>,
        recovery: Option<latent_policy::capability::RecoveryScopeKind>,
        memory: Vec<Arc<latent_core::native_capacity::NativeBufferPermit>>,
    ) -> Result<Self, PlatformError> {
        if !services
            .store
            .uses_native_capacity(&services.admission.native_capacity())
        {
            return Err(invalid());
        }
        if bindings.is_empty() || bindings.len() > 128 || bindings.capacity() > 128 {
            return Err(capacity());
        }
        for (index, binding) in bindings.iter().enumerate() {
            authorization::validate_binding(binding)?;
            if let Some(rule) = &binding.result_delegation {
                rule.validate()?;
            }
            if bindings[..index].iter().any(|other| {
                other.publication == binding.publication
                    && other.namespace == binding.namespace
                    && other.incarnation == binding.incarnation
            }) {
                return Err(invalid());
            }
        }
        let mut captured = Vec::with_capacity(bindings.len());
        captured.extend(
            bindings
                .into_iter()
                .map(|binding| captured_binding::CapturedBinding {
                    binding: Arc::new(binding),
                    recovery,
                }),
        );
        Ok(Self(Arc::new(Inner {
            services,
            bindings: captured,
            dispatcher: None,
            recovery_bindings: None,
            resident_metadata: memory,
            command_source: None,
            result_payload_verifier: None,
        })))
    }

    /// Installs only a sealed handle to the existing node dispatcher. A foreign
    /// store or an already shared backend cannot create an alternate owner.
    pub fn with_dispatcher(
        mut self,
        dispatcher: latent_effects::runtime::DispatcherManagementPort,
    ) -> Result<Self, PlatformError> {
        if !dispatcher.uses_store(&self.0.services.store)
            || !dispatcher.uses_native_capacity(&self.0.services.admission.native_capacity())
        {
            return Err(invalid());
        }
        Arc::get_mut(&mut self.0).ok_or_else(invalid)?.dispatcher = Some(dispatcher);
        Ok(self)
    }

    /// Retain prepaid installation metadata through the last worker and frame.
    /// The permits grant no policy, publication or caller authority.
    pub fn with_resident_metadata(
        mut self,
        memory: Vec<Arc<latent_core::native_capacity::NativeBufferPermit>>,
    ) -> Result<Self, PlatformError> {
        use latent_core::native_capacity::NativeAdmissionClass;
        let native = self.0.services.admission.native_capacity();
        if memory.is_empty()
            || memory.len() > 16
            || memory.iter().any(|permit| {
                !permit.is_from_owner(&native)
                    || permit.class() != NativeAdmissionClass::Recovery
                    || permit.bytes() == 0
            })
        {
            return Err(invalid());
        }
        let inner = Arc::get_mut(&mut self.0).ok_or_else(invalid)?;
        if !inner.resident_metadata.is_empty() {
            return Err(invalid());
        }
        inner.resident_metadata = memory;
        Ok(self)
    }

    /// Recovery reads use the installed store's original continuity clock.
    pub fn with_command_recovery(
        mut self,
        source: latent_effects::runtime::CommandAdmissionSource,
    ) -> Result<Self, PlatformError> {
        if !source.uses_store(&self.0.services.store)
            || !source.uses_native_capacity(&self.0.services.admission.native_capacity())
            || !self
                .0
                .services
                .policy
                .rejection_observer_matches(&source.effect_authority().rejection_observer())
        {
            return Err(invalid());
        }
        let inner = Arc::get_mut(&mut self.0).ok_or_else(invalid)?;
        if inner.command_source.is_some() {
            return Err(invalid());
        }
        inner.command_source = Some(source);
        Ok(self)
    }

    /// The composition root can install its exact local payload verifier before
    /// this backend is shared. Result authorization remains independently required.
    pub fn with_result_payload_verifier(
        mut self,
        verifier: Option<Arc<latent_commit::atomic::ResultPayloadVerifier>>,
    ) -> Result<Self, PlatformError> {
        let inner = Arc::get_mut(&mut self.0).ok_or_else(invalid)?;
        if inner.result_payload_verifier.is_some() {
            return Err(invalid());
        }
        inner.result_payload_verifier = verifier;
        Ok(self)
    }

    /// Immutable trusted configuration. A request selector describes a choice;
    /// actual caller/data-read policy still seals the derived scope.
    pub fn with_recovery_bindings(
        mut self,
        bindings: Vec<StateManagementRecoveryBinding>,
    ) -> Result<Self, PlatformError> {
        recovery_bindings::validate(&bindings)?;
        if self
            .0
            .bindings
            .iter()
            .filter_map(|b| b.result_delegation.as_ref())
            .any(|rule| {
                bindings
                    .iter()
                    .any(|binding| binding.selector == rule.selector)
            })
        {
            return Err(invalid());
        }
        let inner = Arc::get_mut(&mut self.0).ok_or_else(invalid)?;
        if inner.recovery_bindings.is_some() {
            return Err(invalid());
        }
        inner.recovery_bindings = Some(bindings);
        Ok(self)
    }

    /// Reserves real recovery capacity synchronously; lookup/admission happens
    /// only after exact publication and current policy authorization.
    #[must_use]
    pub fn execute_state(
        &self,
        context: AuthenticatedInvocationContext,
        request: contract::Request,
    ) -> BoxFuture<'static, Result<OwnedPhase4Response, PlatformError>> {
        self.execute_with_command_manager(context, request, None)
    }

    /// Include the existing node manager to corroborate a pending command's
    /// live owner without starting or retaining any activation.
    #[must_use]
    pub fn execute_with_command_manager(
        &self,
        context: AuthenticatedInvocationContext,
        request: contract::Request,
        command_manager: Option<latent_node::LocalActivationManager>,
    ) -> BoxFuture<'static, Result<OwnedPhase4Response, PlatformError>> {
        self.execute_selected(
            context,
            request,
            command_result::ReadSelection {
                command_manager,
                delegated_owner: None,
            },
        )
    }

    /// Trusted application route lookup for a specific original user. The
    /// authenticated caller must hold the separate delegated read permission.
    /// The selector grants no command, cancellation, effect or retry authority.
    #[must_use]
    pub fn lookup_delegated_command(
        &self,
        context: AuthenticatedInvocationContext,
        request: latent_rpc::transaction::v1::LookupCommandRequest,
        original_user: String,
        command_manager: Option<latent_node::LocalActivationManager>,
    ) -> BoxFuture<'static, Result<OwnedPhase4Response, PlatformError>> {
        if context.principal().kind != latent_core::PrincipalKind::User
            || request
                .command
                .as_ref()
                .is_none_or(|command| command.shared_recovery_scope.is_some())
            || latent_core::transaction_contract::identity(&original_user).is_err()
        {
            return Box::pin(std::future::ready(Err(denied())));
        }
        self.execute_selected(
            context,
            request.into(),
            command_result::ReadSelection {
                command_manager,
                delegated_owner: Some(original_user),
            },
        )
    }

    fn execute_selected(
        &self,
        context: AuthenticatedInvocationContext,
        request: contract::Request,
        mut selection: command_result::ReadSelection,
    ) -> BoxFuture<'static, Result<OwnedPhase4Response, PlatformError>> {
        let admission = self.admit(context, request, &mut selection);
        let inner = Arc::clone(&self.0);
        Box::pin(async move {
            let AdmittedRequest {
                context,
                request,
                binding,
                node_decision,
                deadline,
                permit,
            } = admission?;
            if request.is_node_management() {
                return dispatcher::execute(
                    Arc::clone(&inner),
                    context,
                    request,
                    node_decision.ok_or_else(invalid)?,
                    deadline,
                    permit,
                )
                .await;
            }
            let binding = binding.ok_or_else(invalid)?;
            if command_result::handles(&request) {
                return command_result::execute(
                    Arc::clone(&inner),
                    context,
                    request,
                    binding,
                    deadline,
                    permit,
                    selection,
                )
                .await;
            }
            let access =
                authorization::authorize(&inner.services, &binding, &context, &request, deadline)
                    .await?;
            if effects::handles(&request) {
                return effects::execute(
                    Arc::clone(&inner),
                    context,
                    request,
                    access,
                    node_decision.ok_or_else(invalid)?,
                    deadline,
                    permit,
                )
                .await;
            }
            let pending = audit::begin(&inner, &access, &context, &request).await?;
            match request {
                contract::Request::SelectEntity(value) => {
                    entities::select(Arc::clone(&inner), value, access, permit, deadline, pending)
                        .await
                }
                contract::Request::InspectNamespace(value) => {
                    inspection::inspect(
                        Arc::clone(&inner),
                        value,
                        access,
                        permit,
                        deadline,
                        pending,
                    )
                    .await
                }
                contract::Request::GetStateOperationReceipt(value) => {
                    inspection::receipt(
                        Arc::clone(&inner),
                        value,
                        access,
                        permit,
                        deadline,
                        pending,
                    )
                    .await
                }
                contract::Request::MutateState(value)
                    if value.mutation
                        == c::StateMutationKind::ReleaseExpiredCommandFloor as i32 =>
                {
                    floor_release::mutate(
                        Arc::clone(&inner),
                        value,
                        access,
                        permit,
                        deadline,
                        pending,
                    )
                    .await
                }
                contract::Request::MutateNamespace(value) => {
                    mutation::mutate(Arc::clone(&inner), value, access, permit, deadline, pending)
                        .await
                }
                _ => Err(unsupported()),
            }
        })
    }
    fn admit(
        &self,
        context: AuthenticatedInvocationContext,
        request: contract::Request,
        selection: &mut command_result::ReadSelection,
    ) -> Result<AdmittedRequest, PlatformError> {
        request.validate().map_err(|error| match error {
            contract::ValidationError::Capacity => capacity(),
            contract::ValidationError::UnsupportedProfile => unsupported(),
            _ => invalid(),
        })?;
        let binding = self.binding(&context, &request)?;
        if let Some(command) = recovery_bindings::command(&request)? {
            // Requested names are resolved through immutable installation data
            // before reservation or native lookup. The derived scope is data;
            // current publication/data-read policy must still authorize it.
            recovery_bindings::select(
                &self.0,
                binding.as_deref().ok_or_else(denied)?,
                &context,
                &request,
                command,
                selection,
            )?;
        }
        let node = request.is_node_management();
        // Capture the original operator decision before returning the future.
        // Polling later must not replace a revoked decision with a new grant.
        let node_decision = if node || effects::handles(&request) {
            Some(
                self.0
                    .services
                    .authorization
                    .retain_node_control(context.principal())?,
            )
        } else {
            None
        };
        let now = self.0.services.clock.monotonic_now();
        let deadline = context
            .transport_expires_at()
            .unwrap_or(now + super::MAX_MANAGEMENT_TIMEOUT);
        if now >= deadline
            || deadline.saturating_duration_since(now) > super::MAX_MANAGEMENT_TIMEOUT
        {
            return Err(expired());
        }
        let (work_bytes, response_bytes) = if node {
            (dispatcher::WORK_BYTES, dispatcher::RESPONSE_BYTES)
        } else {
            (WORK_BYTES, RESPONSE_BYTES)
        };
        let permit = self.0.services.admission.reserve_recovery(
            request
                .encoded_len()
                .checked_mul(4)
                .and_then(|bytes| bytes.checked_add(32768))
                .ok_or_else(capacity)?,
            work_bytes,
            response_bytes,
            deadline,
        )?;
        if permit.reserved_response_bytes() < response_bytes
            || !permit.uses_native_capacity(&self.0.services.admission.native_capacity())
        {
            return Err(capacity());
        }
        Ok(AdmittedRequest {
            context,
            request,
            binding,
            node_decision,
            deadline,
            permit,
        })
    }
    fn binding(
        &self,
        context: &AuthenticatedInvocationContext,
        request: &contract::Request,
    ) -> Result<Option<Arc<StateManagementBinding>>, PlatformError> {
        if request.is_node_management() {
            if context.principal().tenant.is_none() || self.0.dispatcher.is_none() {
                return Err(denied());
            }
            self.0
                .services
                .authorization
                .authorize(context.principal(), ManagementOperation::NodeControl)?;
            return Ok(None);
        }
        let target = target(request)?;
        let selector = target.namespace;
        let principal = context.principal();
        if principal
            .tenant
            .as_ref()
            .is_none_or(|tenant| tenant.0 != selector.tenant)
        {
            return Err(denied());
        }
        // Original-result lookup is a scoped application read. Namespace and
        // effect administration retain their independent operator gate.
        if !command_result::handles(request) {
            self.0
                .services
                .authorization
                .authorize(principal, ManagementOperation::Tenant)?;
        }
        let publication = target.publication;
        let binding = self
            .0
            .bindings
            .iter()
            .find(|binding| {
                binding.publication.id.as_str() == publication.id
                    && binding
                        .publication
                        .scope
                        .tenant()
                        .is_some_and(|tenant| tenant.0 == selector.tenant)
                    && binding.namespace.0 == selector.namespace
                    && binding.incarnation.to_string() == selector.incarnation
            })
            .map(|binding| Arc::clone(&binding.binding))
            .ok_or_else(denied)?;
        Ok(Some(binding))
    }
}
impl Phase4Runtime for StateManagementBackend {
    fn execute(
        &self,
        call: Phase4Call,
    ) -> BoxFuture<'_, Result<OwnedPhase4Response, PlatformError>> {
        let (context, request, command_manager) = call.into_state_parts();
        self.execute_with_command_manager(context, request, command_manager)
    }
}
struct RequestedTarget<'a> {
    namespace: &'a latent_rpc::transaction::v1::NamespaceSelector,
    publication: &'a c::PublicationRef,
}
fn target(request: &contract::Request) -> Result<RequestedTarget<'_>, PlatformError> {
    let lookup = match request {
        contract::Request::LookupCommand(value) => Some((
            value.command.as_ref(),
            value.authorization_publication.as_ref(),
        )),
        contract::Request::LookupCommit(value) => Some((
            value.command.as_ref(),
            value.authorization_publication.as_ref(),
        )),
        contract::Request::GetEffect(value) => Some((
            value.command.as_ref(),
            value.authorization_publication.as_ref(),
        )),
        contract::Request::ListEffectHistory(value) => {
            let effect = value.effect.as_ref().ok_or_else(invalid)?;
            Some((
                effect.command.as_ref(),
                effect.authorization_publication.as_ref(),
            ))
        }
        contract::Request::CancelCommand(value) => {
            let original = value.command.as_ref().ok_or_else(invalid)?;
            Some((
                original.command.as_ref(),
                original.authorization_publication.as_ref(),
            ))
        }
        _ => None,
    };
    if let Some((command, publication)) = lookup {
        return Ok(RequestedTarget {
            namespace: command
                .ok_or_else(invalid)?
                .namespace
                .as_ref()
                .ok_or_else(invalid)?,
            publication: publication.ok_or_else(invalid)?,
        });
    }
    if let contract::Request::PlanEffectMutation(value) = request {
        let effect = value.effect.as_ref().ok_or_else(invalid)?;
        return Ok(RequestedTarget {
            namespace: effect
                .command
                .as_ref()
                .ok_or_else(invalid)?
                .namespace
                .as_ref()
                .ok_or_else(invalid)?,
            publication: effect
                .authorization_publication
                .as_ref()
                .ok_or_else(invalid)?,
        });
    }
    let namespace = match request {
        contract::Request::InspectNamespace(value) => value,
        contract::Request::MutateNamespace(value) => {
            value.namespace.as_ref().ok_or_else(invalid)?
        }
        contract::Request::MutateState(value) => value.namespace.as_ref().ok_or_else(invalid)?,
        contract::Request::SelectEntity(value) => value.namespace.as_ref().ok_or_else(invalid)?,
        contract::Request::GetStateOperationReceipt(value) => {
            value.namespace.as_ref().ok_or_else(invalid)?
        }
        _ => return Err(unsupported()),
    };
    Ok(RequestedTarget {
        namespace: namespace.namespace.as_ref().ok_or_else(invalid)?,
        publication: namespace
            .authorization_publication
            .as_ref()
            .ok_or_else(invalid)?,
    })
}
fn error(code: PlatformErrorCode, message: &'static str) -> PlatformError {
    PlatformError {
        code,
        message: message.into(),
        retryable: false,
        details: vec![],
    }
}
fn denied() -> PlatformError {
    error(
        PlatformErrorCode::PermissionDenied,
        "namespace-access-denied",
    )
}
fn invalid() -> PlatformError {
    error(
        PlatformErrorCode::InvalidArgument,
        "invalid-namespace-management-request",
    )
}
fn capacity() -> PlatformError {
    error(
        PlatformErrorCode::ResourceExhausted,
        "namespace-management-capacity",
    )
}
fn expired() -> PlatformError {
    error(
        PlatformErrorCode::DeadlineExceeded,
        "namespace-management-deadline",
    )
}
fn unsupported() -> PlatformError {
    error(
        PlatformErrorCode::Unavailable,
        "namespace-management-operation-unavailable",
    )
}
fn missing() -> PlatformError {
    error(
        PlatformErrorCode::NotFound,
        "namespace-management-record-not-found",
    )
}
fn namespace_error(value: NamespaceError) -> PlatformError {
    match value {
        NamespaceError::Conflict | NamespaceError::InUse => error(
            PlatformErrorCode::StateConflict,
            "namespace-operation-conflict",
        ),
        NamespaceError::Capacity => capacity(),
        NamespaceError::PermissionDenied => denied(),
        NamespaceError::Invalid => invalid(),
        _ => unsupported(),
    }
}
fn protected_error(_value: ProtectedStoreError) -> PlatformError {
    unsupported()
}
fn io_error(_value: StoreIoError) -> PlatformError {
    unsupported()
}
