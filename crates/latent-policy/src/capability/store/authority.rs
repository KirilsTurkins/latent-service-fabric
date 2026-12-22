use super::super::{
    capacity, denied, identifier, invalid, language::EvaluatedGrant, operation, publication,
    resources::CheckedTarget, unavailable, CapabilityCeiling, GrantRestriction, ResourceTarget,
};
use super::{
    mutation::check_deadline,
    ownership::{Lease, Stamp},
    Compiled, PolicyStore, RecordKind,
};
use latent_artifacts::ReleaseUseEligibility;
use latent_core::{InvocationPrincipal, PlatformError, TenantId};
use std::{
    sync::{atomic::Ordering, Arc},
    time::Instant,
};
mod owned;
pub use owned::OwnedPolicyDecision;

#[derive(Clone)]
struct Pinned {
    stamp: Arc<Stamp>,
    revision: u64,
    document: Arc<Compiled>,
}
// Keep the common one-policy selection inline. Multi-policy pinning still
// preserves the complete submitted order and every individual stamp.
#[derive(Clone)]
enum Policies {
    One(Pinned),
    Several(Vec<Pinned>),
}
impl Policies {
    fn iter(&self) -> std::slice::Iter<'_, Pinned> {
        match self {
            Self::One(pin) => std::slice::from_ref(pin),
            Self::Several(pins) => pins.as_slice(),
        }
        .iter()
    }
}
/// Descriptive captured record identity; it cannot be replayed as a live grant.
#[derive(Debug, Clone, Copy)]
pub struct CapabilityPolicyRevision<'a> {
    pub id: &'a str,
    pub revision: u64,
    pub digest: &'a str,
}
/// Immutable validated rows from one configured owner. Retaining this snapshot
/// does not keep an old revision eligible after update/revocation or shutdown.
pub struct PolicySnapshot {
    policies: Policies,
    binding: Pinned,
    lease: Lease,
}
/// Facts must come from the transport/activation's trusted context. Claims and
/// guest-supplied metadata are deliberately not consumed by the language.
pub struct EvaluationInput<'a> {
    pub principal: &'a InvocationPrincipal,
    pub service: &'a str,
    pub publication: &'a str,
    pub capability: &'a str,
    pub operation: &'a str,
    pub resource: ResourceTarget<'a>,
}
/// These restrictions are supplied by the trusted binding compiler/provider
/// owner (#207), never taken from a guest's claimed grant. A present import must
/// name an actual operation; unlike a deployment restriction, [] imports none.
pub struct CallRestrictions<'a> {
    pub imported_operations: &'a [String],
    pub deployment: &'a GrantRestriction,
    pub provider_configuration: &'a GrantRestriction,
    pub provider_profile: &'a str,
    pub configuration_digest: &'a str,
    pub configuration_epoch: u64,
    pub remaining: CapabilityCeiling,
    pub input_bytes: u64,
    pub output_bytes: u64,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Explanation {
    Allow,
    Deny,
    Indeterminate,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PolicySnapshotState {
    Current,
    Changed,
    Unavailable,
}

/// Borrowed sealed decision. A descriptive Allow or a copied generation cannot
/// construct this type; its only final admission path rechecks both live owners.
pub struct SealedPolicyDecision<'a> {
    snapshot: &'a PolicySnapshot,
    publication: &'a ReleaseUseEligibility,
    input: EvaluationInput<'a>,
    ceiling: CapabilityCeiling,
    require_audit: bool,
}
impl SealedPolicyDecision<'_> {
    #[must_use]
    pub const fn requires_audit(&self) -> bool {
        self.require_audit
    }
    #[must_use]
    pub const fn ceiling(&self) -> CapabilityCeiling {
        self.ceiling
    }
}
impl PolicyStore {
    /// Control-plane publication fence, distinct from the no-I/O call-start
    /// boundary. Bounded catalog staging may run here; ordinary reads/calls also
    /// take a read fence and policy mutations use nonblocking admission.
    pub fn with_current_snapshots(
        &self,
        snapshots: &[&PolicySnapshot],
        action: &mut dyn FnMut() -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        if snapshots.len() > 4096 {
            return Err(capacity());
        }
        let _fence = self.owner.fence.try_read().map_err(|_| unavailable())?;
        for snapshot in snapshots {
            if !Arc::ptr_eq(&self.owner, &snapshot.lease.owner) {
                return Err(denied());
            }
            snapshot.check()?;
        }
        action()
    }
    pub fn snapshot(
        &self,
        tenant: &TenantId,
        policies: &[String],
        binding: &str,
        deadline: Instant,
    ) -> Result<PolicySnapshot, PlatformError> {
        check_deadline(deadline)?;
        if !identifier(&tenant.0)
            || !identifier(binding)
            || policies.is_empty()
            || policies.len() > 8
            || !super::super::unique(policies, |id| identifier(id))
        {
            return Err(invalid());
        }
        let lease = self.owner.snapshot_lease()?;
        let state = self.lock()?;
        let pin = |kind, id: &str| -> Result<Pinned, PlatformError> {
            let index = state
                .image
                .records
                .iter()
                .position(|row| row.matches(&tenant.0, kind, id))
                .ok_or_else(denied)?;
            let row = &state.loaded[index];
            Ok(Pinned {
                stamp: Arc::clone(&row.stamp),
                revision: state.image.records[index].revision,
                document: Arc::clone(row.document.as_ref().ok_or_else(denied)?),
            })
        };
        let policies = if let [id] = policies {
            Policies::One(pin(RecordKind::Policy, id)?)
        } else {
            Policies::Several(
                policies
                    .iter()
                    .map(|id| pin(RecordKind::Policy, id))
                    .collect::<Result<Vec<_>, _>>()?,
            )
        };
        let binding = pin(RecordKind::ProviderBinding, binding)?;
        check_deadline(deadline)?;
        Ok(PolicySnapshot {
            policies,
            binding,
            lease,
        })
    }
    /// A short synchronous final-start boundary. Reserve actual invocation and
    /// provider capacity before entering; the closure must not wait or perform
    /// I/O. Accepted calls retain their real resource owners until cleanup.
    pub fn with_current(
        &self,
        decision: &SealedPolicyDecision<'_>,
        action: &mut dyn FnMut(
            &EvaluationInput<'_>,
            CapabilityCeiling,
        ) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        self.with_current_dependencies(decision, &[], action)
    }

    /// Recheck captured activation grants and a fresh operation decision under
    /// one policy/catalog fence. The bounded callback must not wait or do I/O.
    /// Every decision retains its original policy owner and exact publication;
    /// a replacement snapshot cannot revive a revoked captured grant.
    pub fn with_current_decisions(
        &self,
        decisions: &[&SealedPolicyDecision<'_>],
        action: &mut dyn FnMut(&[&EvaluationInput<'_>]) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        self.with_current_decisions_dependencies(decisions, &[], action)
    }

    fn with_current_decisions_dependencies(
        &self,
        decisions: &[&SealedPolicyDecision<'_>],
        dependencies: &[ReleaseUseEligibility],
        action: &mut dyn FnMut(&[&EvaluationInput<'_>]) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        if decisions.is_empty() || decisions.len() > 16 || dependencies.len() > 11 {
            return Err(capacity());
        }
        for decision in decisions {
            if !Arc::ptr_eq(&self.owner, &decision.snapshot.lease.owner) {
                return Err(denied());
            }
        }
        let inputs = decisions
            .iter()
            .map(|decision| &decision.input)
            .collect::<Vec<_>>();
        let _fence = self.owner.fence.try_read().map_err(|_| unavailable())?;
        for decision in decisions {
            decision.snapshot.check()?;
            decision.publication.check_for_catalog(&self.catalog)?;
        }
        for dependency in dependencies {
            dependency.check_for_catalog(&self.catalog)?;
            for decision in decisions {
                let explicit_service = decision.input.capability == "latent:service/invoke@0.1.0"
                    && decision.input.operation == "call"
                    && matches!(decision.input.resource, ResourceTarget::Service { publication, .. }
                        if publication == dependency.publication().as_str());
                if !explicit_service {
                    dependency.authorize_tenant(decision.snapshot.tenant())?;
                }
            }
        }
        decisions[0].publication.with_current(&mut |checker| {
            for decision in decisions {
                checker.check_eligibility(decision.publication)?;
                decision.snapshot.check()?;
            }
            for dependency in dependencies {
                checker.check_eligibility(dependency)?;
            }
            action(&inputs)
        })
    }
    /// Same final-start fence, including exact local-provider publications from
    /// the trusted binding compiler. Reuse the catalog rechecker instead of
    /// recursively acquiring a publisher's potentially non-reentrant fence.
    pub fn with_current_dependencies(
        &self,
        decision: &SealedPolicyDecision<'_>,
        dependencies: &[ReleaseUseEligibility],
        action: &mut dyn FnMut(
            &EvaluationInput<'_>,
            CapabilityCeiling,
        ) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        let _policy = self.current_dependency_snapshot(decision, dependencies)?;
        decision.publication.with_current(&mut |checker| {
            checker.check_eligibility(decision.publication)?;
            for dependency in dependencies {
                checker.check_eligibility(dependency)?;
            }
            decision.snapshot.check()?;
            action(&decision.input, decision.ceiling)
        })
    }

    /// Inspect the pinned decision and its dependencies during idle maintenance.
    /// A positive observation cannot admit an operation or publish a result.
    pub fn observe_current_dependencies(
        &self,
        decision: &SealedPolicyDecision<'_>,
        dependencies: &[ReleaseUseEligibility],
    ) -> Result<(), PlatformError> {
        self.current_dependency_snapshot(decision, dependencies)
            .map(drop)
    }

    fn current_dependency_snapshot(
        &self,
        decision: &SealedPolicyDecision<'_>,
        dependencies: &[ReleaseUseEligibility],
    ) -> Result<std::sync::RwLockReadGuard<'_, ()>, PlatformError> {
        if dependencies.len() > 11 {
            return Err(capacity());
        }
        if !Arc::ptr_eq(&self.owner, &decision.snapshot.lease.owner) {
            return Err(denied());
        }
        let fence = self.owner.fence.try_read().map_err(|_| unavailable())?;
        decision.snapshot.check()?;
        decision.publication.check_for_catalog(&self.catalog)?;
        for dependency in dependencies {
            dependency.check_for_catalog(&self.catalog)?;
            // A service-call decision explicitly authorizes its scoped target
            // publication. It never authorizes a different foreign dependency
            // or transfers the consumer's identity to the target tenant.
            let explicit_service = decision.input.capability == "latent:service/invoke@0.1.0"
                && decision.input.operation == "call"
                && matches!(decision.input.resource, ResourceTarget::Service { publication, .. }
                    if publication == dependency.publication().as_str());
            if !explicit_service {
                dependency.authorize_tenant(decision.snapshot.tenant())?;
            }
        }
        Ok(fence)
    }
}
impl PolicySnapshot {
    fn tenant(&self) -> &TenantId {
        &self.binding.stamp.tenant
    }

    /// A bounded observation, not a currentness token or execution permission.
    #[must_use]
    pub fn diagnostic_state(&self) -> PolicySnapshotState {
        let Ok(_fence) = self.lease.owner.fence.try_read() else {
            return PolicySnapshotState::Unavailable;
        };
        if self.lease.owner.check().is_err() {
            return PolicySnapshotState::Unavailable;
        }
        if self
            .policies
            .iter()
            .chain(std::iter::once(&self.binding))
            .any(|row| row.stamp.revision.load(Ordering::Acquire) != row.revision)
        {
            PolicySnapshotState::Changed
        } else {
            PolicySnapshotState::Current
        }
    }
    pub fn policy_revisions(&self) -> impl Iterator<Item = CapabilityPolicyRevision<'_>> {
        self.policies.iter().map(|pinned| CapabilityPolicyRevision {
            id: &pinned.stamp.id,
            revision: pinned.revision,
            digest: pinned.document.digest(),
        })
    }
    #[must_use]
    pub fn binding_revision(&self) -> CapabilityPolicyRevision<'_> {
        CapabilityPolicyRevision {
            id: &self.binding.stamp.id,
            revision: self.binding.revision,
            digest: self.binding.document.digest(),
        }
    }
    fn check(&self) -> Result<(), PlatformError> {
        self.lease.owner.check()?;
        if self
            .policies
            .iter()
            .chain(std::iter::once(&self.binding))
            .any(|row| row.stamp.revision.load(Ordering::Acquire) != row.revision)
        {
            return Err(denied());
        }
        Ok(())
    }
    /// Checks a trusted installed provider against the pinned binding metadata.
    /// This is a compilation check only; it does not authorize an operation.
    pub fn check_provider_configuration(
        &self,
        capability: &str,
        profile: &str,
        digest: &str,
        epoch: u64,
    ) -> Result<(), PlatformError> {
        self.check()?;
        let Compiled::Binding(binding) = self.binding.document.as_ref() else {
            return Err(denied());
        };
        if binding.capability() != capability
            || binding.provider_profile() != profile
            || binding.configuration_digest() != digest
            || binding.configuration_epoch() != epoch
        {
            return Err(denied());
        }
        Ok(())
    }
    fn evaluate<'a>(
        &self,
        input: &'a EvaluationInput<'_>,
    ) -> Option<(EvaluatedGrant, CheckedTarget<'a>)> {
        if input.principal.tenant.as_ref() != Some(self.tenant())
            || !identifier(&input.principal.subject)
            || !identifier(input.service)
            || !publication(input.publication)
            || !operation(input.capability, input.operation)
        {
            return None;
        }
        let resource = input.resource.checked()?;
        let mut ceiling: Option<CapabilityCeiling> = None;
        let mut require_audit = false;
        for pinned in self.policies.iter() {
            let Compiled::Policy(policy) = pinned.document.as_ref() else {
                return None;
            };
            let allowed = policy.evaluate(
                input.principal,
                input.service,
                input.publication,
                input.capability,
                input.operation,
                resource,
            )?;
            ceiling = Some(ceiling.map_or(allowed.ceiling, |old| old.intersect(allowed.ceiling)));
            require_audit |= allowed.require_audit;
        }
        let Compiled::Binding(binding) = self.binding.document.as_ref() else {
            return None;
        };
        if binding.capability() != input.capability {
            return None;
        }
        let ceiling = binding
            .restriction()
            .narrow(input.operation, resource, ceiling?)?;
        Some((
            EvaluatedGrant {
                ceiling,
                require_audit,
            },
            resource,
        ))
    }
    /// A redacted read-only observation, explicitly not execution authority.
    #[must_use]
    pub fn explain(&self, input: &EvaluationInput<'_>) -> Explanation {
        let Ok(_fence) = self.lease.owner.fence.try_read() else {
            return Explanation::Indeterminate;
        };
        if self.check().is_err() {
            return Explanation::Indeterminate;
        }
        if self.evaluate(input).is_some() {
            Explanation::Allow
        } else {
            Explanation::Deny
        }
    }
    #[must_use]
    pub fn into_explanation(self, input: &EvaluationInput<'_>) -> super::PolicyRead<Explanation> {
        let value = self.explain(input);
        super::PolicyRead {
            value,
            lease: self.lease.shared(),
        }
    }
    pub fn authorize<'a>(
        &'a self,
        input: EvaluationInput<'a>,
        restrictions: &CallRestrictions<'_>,
        publication: &'a ReleaseUseEligibility,
    ) -> Result<SealedPolicyDecision<'a>, PlatformError> {
        self.check()?;
        if publication.tenant() != Some(self.tenant())
            || publication.publication().as_str() != input.publication
        {
            return Err(denied());
        }
        restrictions.deployment.validate(input.capability)?;
        restrictions
            .provider_configuration
            .validate(input.capability)?;
        restrictions.remaining.validate()?;
        if !super::super::unique(restrictions.imported_operations, |value| {
            operation(input.capability, value)
        }) || !restrictions
            .imported_operations
            .iter()
            .any(|value| value == input.operation)
        {
            return Err(denied());
        }
        let Compiled::Binding(binding) = self.binding.document.as_ref() else {
            return Err(denied());
        };
        if binding.provider_profile() != restrictions.provider_profile
            || binding.configuration_digest() != restrictions.configuration_digest
            || binding.configuration_epoch() != restrictions.configuration_epoch
        {
            return Err(denied());
        }
        let (evaluated, resource) = self.evaluate(&input).ok_or_else(denied)?;
        let mut ceiling = evaluated.ceiling;
        for extra in [restrictions.deployment, restrictions.provider_configuration] {
            ceiling = extra
                .narrow(input.operation, resource, ceiling)
                .ok_or_else(denied)?;
        }
        ceiling = ceiling.intersect(restrictions.remaining);
        if ceiling.operations == 0
            || ceiling.wall_time_millis == 0
            || restrictions.input_bytes > ceiling.input_bytes
            || restrictions.output_bytes > ceiling.output_bytes
        {
            return Err(capacity());
        }
        // An immutable current policy can prove a selection is denied without
        // acquiring positive publication authority. Check positive currentness
        // only after every narrowing succeeds: clock-lease maintenance cannot
        // disguise an actual denial as transient provider unavailability.
        // Every successful decision still requires this original publication.
        publication.check_current()?;
        Ok(SealedPolicyDecision {
            snapshot: self,
            publication,
            input,
            ceiling,
            require_audit: evaluated.require_audit,
        })
    }
}
