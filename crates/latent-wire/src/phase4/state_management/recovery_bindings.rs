use super::{
    capacity, contract, denied, invalid, AuthenticatedInvocationContext, Inner, PlatformError,
};
use latent_capabilities::namespace::{CallerScope, RecoverySelection};

/// A named, read-only mapping installed by the node for one command and entity.
/// Neither caller identity can be supplied by the request.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ResultDelegation {
    pub selector: String,
    pub owner: String,
    pub delegate: String,
    pub operation: String,
    pub entity: Option<String>,
}

impl ResultDelegation {
    pub(super) fn validate(&self) -> Result<(), PlatformError> {
        for name in [&self.selector, &self.owner, &self.delegate, &self.operation]
            .into_iter()
            .chain(self.entity.iter())
        {
            identity(name)?;
        }
        if self.delegate == self.owner {
            return Err(invalid());
        }
        Ok(())
    }

    pub(super) fn allocated_bytes(&self) -> usize {
        self.selector.capacity()
            + self.owner.capacity()
            + self.delegate.capacity()
            + self.operation.capacity()
            + self.entity.as_ref().map_or(0, String::capacity)
    }
}

/// Resolve before native reservation. An installed selector must never fall
/// through to an ordinary shared scope on a different RPC or for another user.
pub(super) fn select(
    inner: &Inner,
    binding: &super::StateManagementBinding,
    context: &AuthenticatedInvocationContext,
    request: &contract::Request,
    command: &latent_rpc::transaction::v1::CommandSelector,
    selection: &mut super::command_result::ReadSelection,
) -> Result<(), PlatformError> {
    let name = command.shared_recovery_scope.as_deref();
    if let Some(rule) = binding
        .result_delegation
        .as_ref()
        .filter(|rule| name == Some(rule.selector.as_str()))
    {
        let actor = context.principal();
        if !matches!(request, contract::Request::LookupCommand(_))
            || selection.delegated_owner.is_some()
            || actor.kind != latent_core::PrincipalKind::User
            || actor.subject != rule.delegate
            || command.operation != rule.operation
            || command.entity != rule.entity
        {
            return Err(denied());
        }
        selection.delegated_owner = Some(rule.owner.clone());
    } else {
        scope(inner, context, name)?;
    }
    Ok(())
}

/// Trusted installation data, never a delegation token or reusable grant.
pub struct StateManagementRecoveryBinding {
    pub selector: String,
    pub selection: RecoverySelection,
}

pub(super) fn validate(
    bindings: &Vec<StateManagementRecoveryBinding>,
) -> Result<(), PlatformError> {
    if bindings.len() > 128 || bindings.capacity() > 128 {
        return Err(capacity());
    }
    for (index, binding) in bindings.iter().enumerate() {
        identity(&binding.selector)?;
        if bindings[..index]
            .iter()
            .any(|other| other.selector == binding.selector)
        {
            return Err(invalid());
        }
        match &binding.selection {
            RecoverySelection::Delegated {
                delegation,
                service,
            } => {
                identity(delegation)?;
                identity(service)?;
            }
            RecoverySelection::Shared { name } => identity(name)?,
            RecoverySelection::OriginalCaller | RecoverySelection::ServiceIntegration => {}
        }
    }
    Ok(())
}
fn identity(value: &String) -> Result<(), PlatformError> {
    latent_core::transaction_contract::identity(value).map_err(|_| invalid())?;
    if value.capacity() > 1024 || value.chars().any(char::is_control) {
        return Err(capacity());
    }
    Ok(())
}
pub(super) fn scope(
    inner: &Inner,
    context: &AuthenticatedInvocationContext,
    selector: Option<&str>,
) -> Result<CallerScope, PlatformError> {
    let selection = match selector {
        None => &RecoverySelection::OriginalCaller,
        Some(name) => {
            &inner
                .recovery_bindings
                .as_ref()
                .ok_or_else(denied)?
                .iter()
                .find(|binding| binding.selector == name)
                .ok_or_else(denied)?
                .selection
        }
    };
    CallerScope::derive(context.principal(), selection)
}

pub(super) fn command(
    request: &contract::Request,
) -> Result<Option<&latent_rpc::transaction::v1::CommandSelector>, PlatformError> {
    match request {
        contract::Request::LookupCommand(value) => {
            return Ok(Some(value.command.as_ref().ok_or_else(invalid)?))
        }
        contract::Request::LookupCommit(value) => {
            return Ok(Some(value.command.as_ref().ok_or_else(invalid)?))
        }
        contract::Request::GetEffect(value) => {
            return Ok(Some(value.command.as_ref().ok_or_else(invalid)?))
        }
        contract::Request::ListEffectHistory(value) => {
            return Ok(Some(
                value
                    .effect
                    .as_ref()
                    .ok_or_else(invalid)?
                    .command
                    .as_ref()
                    .ok_or_else(invalid)?,
            ))
        }
        contract::Request::CancelCommand(value) => {
            return Ok(Some(
                value
                    .command
                    .as_ref()
                    .ok_or_else(invalid)?
                    .command
                    .as_ref()
                    .ok_or_else(invalid)?,
            ))
        }
        _ => {}
    }
    let original = match request {
        contract::Request::PlanEffectMutation(value) => Some(value.as_ref()),
        contract::Request::MutateState(value) => value
            .effect_plan
            .as_ref()
            .and_then(|plan| plan.original.as_ref()),
        contract::Request::GetStateOperationReceipt(value) => value
            .original_effect_plan
            .as_ref()
            .and_then(|plan| plan.original.as_ref()),
        _ => None,
    };
    original
        .map(|value| {
            value
                .effect
                .as_ref()
                .ok_or_else(invalid)?
                .command
                .as_ref()
                .ok_or_else(invalid)
        })
        .transpose()
}
