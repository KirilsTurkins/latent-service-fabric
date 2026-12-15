use super::{denied, Inner, State};
use latent_artifacts::{AdmissionBinding, AdmissionGrant, AdmissionRecheck};
use latent_core::PlatformError;
use latent_signing::{VerifiedBuildProvenance, VerifiedPackageSignature};
use std::any::Any;
use std::sync::Arc;

pub(super) struct Grant {
    pub owner: Arc<Inner>,
    pub binding: AdmissionBinding,
    pub epoch: u64,
    pub publisher: VerifiedPackageSignature,
    pub builder: VerifiedBuildProvenance,
}
impl Grant {
    pub fn check(&self, owner: &Arc<Inner>, state: &State) -> Result<(), PlatformError> {
        if !Arc::ptr_eq(owner, &self.owner) || state.floor.epoch != self.epoch {
            return Err(denied("admission-grant-stale"));
        }
        let now = owner.sample(state)?;
        state.verifiers()?.0.check_current(&self.publisher, now)?;
        state.verifiers()?.1.check_current(&self.builder, now)?;
        if !state
            .policy
            .tenants
            .get(&self.binding.tenant.0)
            .is_some_and(|publishers| publishers.contains(&self.publisher.publisher().0))
        {
            return Err(denied("admission-tenant-publisher-denied"));
        }
        owner.currentness()
    }
}
impl AdmissionGrant for Grant {
    fn as_any(&self) -> &dyn Any {
        self
    }
    fn binding(&self) -> &AdmissionBinding {
        &self.binding
    }
    fn policy_identity(&self) -> Option<latent_artifacts::ReleasePolicyIdentity> {
        let receipt = super::receipt::Receipt::validate_history(&self.binding).ok()?;
        Some(latent_artifacts::ReleasePolicyIdentity {
            scope: receipt.policy.scope,
            generation: receipt.policy.generation,
            digest: receipt.policy_digest.parse().ok()?,
        })
    }
    fn retained_bytes(&self) -> usize {
        // Fixed conservative charge covers bounded proof identities/source
        // fields, both state IDs, binding and Arc/control-block ownership.
        std::mem::size_of::<Self>() + self.binding.receipt.capacity() + 16 * 1024
    }
    fn check_current(&self) -> Result<(), PlatformError> {
        self.check(&self.owner, &*self.owner.read()?)
    }
    fn with_current(
        &self,
        action: &mut dyn FnMut(&dyn AdmissionRecheck) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        let state = self.owner.commit()?;
        self.checked_callback(&state, action)
    }
    fn with_current_use(
        &self,
        action: &mut dyn FnMut(&dyn AdmissionRecheck) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        let state = self.owner.read()?;
        let _scope = super::CallbackScope::enter(&self.owner)?;
        self.checked_callback(&state, action)
    }
}
impl Grant {
    fn checked_callback(
        &self,
        state: &State,
        action: &mut dyn FnMut(&dyn AdmissionRecheck) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        self.check(&self.owner, state)?;
        action(&Checker {
            initial: self,
            state,
        })
    }
}
struct Checker<'a> {
    initial: &'a Grant,
    state: &'a State,
}
impl AdmissionRecheck for Checker<'_> {
    fn check(&self) -> Result<(), PlatformError> {
        self.initial.check(&self.initial.owner, self.state)
    }
    fn check_grant(&self, grant: &dyn AdmissionGrant) -> Result<(), PlatformError> {
        let grant = grant
            .as_any()
            .downcast_ref::<Grant>()
            .ok_or_else(|| denied("admission-authority-mismatch"))?;
        grant.check(&self.initial.owner, self.state)
    }
    fn check_web_grant(
        &self,
        grant: &dyn latent_artifacts::web::WebAdmissionGrant,
    ) -> Result<(), PlatformError> {
        let grant = grant
            .as_any()
            .downcast_ref::<super::web::Grant>()
            .ok_or_else(|| denied("admission-authority-mismatch"))?;
        grant.check(&self.initial.owner, self.state)
    }
}
