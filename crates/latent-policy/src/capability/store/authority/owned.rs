//! Owned capture for fixed-worker activation contexts. It retains original row
//! stamps and a real bounded read lease, never reusable authentication tokens.
use super::{
    denied, CapabilityCeiling, EvaluationInput, PolicySnapshot, PolicyStore, ReleaseUseEligibility,
    ResourceTarget, SealedPolicyDecision,
};
use crate::capability::ResourceRequest;
use latent_core::{InvocationPrincipal, Metadata, PlatformError};
use std::sync::Arc;

struct Input {
    principal: InvocationPrincipal,
    service: String,
    publication: String,
    capability: String,
    operation: String,
    resource: ResourceRequest,
}
impl Input {
    fn borrowed(&self) -> EvaluationInput<'_> {
        EvaluationInput {
            principal: &self.principal,
            service: &self.service,
            publication: &self.publication,
            capability: &self.capability,
            operation: &self.operation,
            resource: self.resource.target(),
        }
    }
}

/// Only a configured policy owner can capture this from a still-current sealed
/// decision. Metadata clones do not renew the original revisions/publication.
pub struct OwnedPolicyDecision {
    snapshot: PolicySnapshot,
    publication: ReleaseUseEligibility,
    input: Input,
    ceiling: CapabilityCeiling,
    require_audit: bool,
}
impl OwnedPolicyDecision {
    /// Original sealed row stamps only; these descriptions grant no authority
    /// and do not recheck or renew the retained policy decision.
    pub fn policy_revisions(&self) -> impl Iterator<Item = super::CapabilityPolicyRevision<'_>> {
        self.snapshot.policy_revisions()
    }

    #[must_use]
    pub fn binding_revision(&self) -> super::CapabilityPolicyRevision<'_> {
        self.snapshot.binding_revision()
    }

    #[must_use]
    pub const fn requires_audit(&self) -> bool {
        self.require_audit
    }

    /// Descriptive digest of the original configured rows and exact consumer
    /// publication. Operation, payload and remaining budget are excluded so a
    /// current inspection and approved action share a configuration precondition.
    /// This does not recheck currentness, acquire a lease, or supply a grant.
    #[must_use]
    pub fn configuration_digest(&self) -> [u8; 32] {
        let mut hash = blake3::Hasher::new();
        hash.update(b"lsf-retained-policy-configuration-v1\0");
        let mut field = |bytes: &[u8]| {
            hash.update(&(bytes.len() as u64).to_be_bytes());
            hash.update(bytes);
        };
        for text in [
            &self.snapshot.tenant.0,
            &self.input.service,
            &self.input.publication,
            &self.input.capability,
        ] {
            field(text.as_bytes());
        }
        let mut rows: Vec<_> = self.snapshot.policy_revisions().collect();
        rows.sort_by(|left, right| left.id.cmp(right.id));
        field(&(rows.len() as u64).to_be_bytes());
        for row in rows
            .into_iter()
            .chain(std::iter::once(self.snapshot.binding_revision()))
        {
            field(row.id.as_bytes());
            field(&row.revision.to_be_bytes());
            field(row.digest.as_bytes());
        }
        *hash.finalize().as_bytes()
    }

    fn borrowed(&self) -> SealedPolicyDecision<'_> {
        SealedPolicyDecision {
            snapshot: &self.snapshot,
            publication: &self.publication,
            input: self.input.borrowed(),
            ceiling: self.ceiling,
            require_audit: self.require_audit,
        }
    }
}
impl PolicyStore {
    pub fn retain_decision(
        &self,
        decision: &SealedPolicyDecision<'_>,
    ) -> Result<OwnedPolicyDecision, PlatformError> {
        let mut captured = None;
        self.with_current(decision, &mut |actual, ceiling| {
            let original = decision.snapshot;
            let lease = original.owner.lease()?;
            let resource = own_resource(actual.resource);
            captured = Some(OwnedPolicyDecision {
                snapshot: PolicySnapshot {
                    owner: Arc::clone(&original.owner),
                    tenant: original.tenant.clone(),
                    policies: original.policies.clone(),
                    binding: original.binding.clone(),
                    lease,
                },
                publication: decision.publication.clone(),
                input: Input {
                    principal: InvocationPrincipal {
                        subject: actual.principal.subject.clone(),
                        kind: actual.principal.kind,
                        tenant: actual.principal.tenant.clone(),
                        service: actual.principal.service.clone(),
                        claims: Metadata::new(),
                    },
                    service: actual.service.into(),
                    publication: actual.publication.into(),
                    capability: actual.capability.into(),
                    operation: actual.operation.into(),
                    resource,
                },
                ceiling,
                require_audit: decision.require_audit,
            });
            Ok(())
        })?;
        captured.ok_or_else(denied)
    }

    pub fn with_captured(
        &self,
        captured: &OwnedPolicyDecision,
        operation: &SealedPolicyDecision<'_>,
        action: &mut dyn FnMut(&[&EvaluationInput<'_>]) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        self.with_current_decisions(&[&captured.borrowed(), operation], action)
    }

    /// The original capture, a fresh operation and one retained extra authority
    /// share one current policy/publication fence, without recursive locking.
    pub fn with_captured_and_retained(
        &self,
        captured: &OwnedPolicyDecision,
        operation: &SealedPolicyDecision<'_>,
        retained: &OwnedPolicyDecision,
        action: &mut dyn FnMut(&[&EvaluationInput<'_>]) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        self.with_current_decisions(
            &[&captured.borrowed(), operation, &retained.borrowed()],
            action,
        )
    }

    /// Include current local-payload authority in the same commit fence.
    pub fn with_captured_and_payload(
        &self,
        captured: &OwnedPolicyDecision,
        operation: &SealedPolicyDecision<'_>,
        retained: Option<&OwnedPolicyDecision>,
        payload: &SealedPolicyDecision<'_>,
        action: &mut dyn FnMut(&[&EvaluationInput<'_>]) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        let captured = captured.borrowed();
        if let Some(retained) = retained {
            self.with_current_decisions(
                &[&captured, operation, &retained.borrowed(), payload],
                action,
            )
        } else {
            self.with_current_decisions(&[&captured, operation, payload], action)
        }
    }

    /// Recheck the original retained owner, row stamps and publication under the
    /// existing short currentness fence. This does not acquire a replacement
    /// grant or expose a reusable borrowed authorization object. The callback
    /// must not wait, perform I/O, call guests or recursively enter this fence.
    pub fn with_retained_decision(
        &self,
        captured: &OwnedPolicyDecision,
        action: &mut dyn FnMut(
            &EvaluationInput<'_>,
            CapabilityCeiling,
        ) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        self.with_current(&captured.borrowed(), action)
    }

    /// Recheck several original retained decisions under one policy/publication
    /// fence. This preserves the same lock order as `with_current_decisions`;
    /// callbacks must be short and must not perform I/O or enter another fence.
    pub fn with_retained_decisions(
        &self,
        captured: &[&OwnedPolicyDecision],
        action: &mut dyn FnMut(&[&EvaluationInput<'_>]) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        self.with_retained_decisions_and_dependencies(captured, &[], action)
    }

    /// Retain the original decisions and exact selected dependencies under one
    /// policy/catalog/publication fence. Dependencies receive currentness checks,
    /// never execution permission or a replacement policy decision. The bounded
    /// callback must not wait, perform I/O or recursively enter either owner.
    pub fn with_retained_decisions_and_dependencies(
        &self,
        captured: &[&OwnedPolicyDecision],
        dependencies: &[ReleaseUseEligibility],
        action: &mut dyn FnMut(&[&EvaluationInput<'_>]) -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError> {
        if captured.is_empty() || captured.len() > 8 {
            return Err(denied());
        }
        let borrowed: Vec<_> = captured
            .iter()
            .map(|decision| decision.borrowed())
            .collect();
        let references: Vec<_> = borrowed.iter().collect();
        self.with_current_decisions_dependencies(&references, dependencies, action)
    }
}

fn own_resource(resource: ResourceTarget<'_>) -> ResourceRequest {
    match resource {
        ResourceTarget::Context => ResourceRequest::Context,
        ResourceTarget::Clock => ResourceRequest::Clock,
        ResourceTarget::Random => ResourceRequest::Random,
        ResourceTarget::Log { level } => ResourceRequest::Log {
            level: level.into(),
        },
        ResourceTarget::Http {
            origin,
            method,
            path,
        } => ResourceRequest::Http {
            origin: origin.clone(),
            method: method.into(),
            path: path.into(),
        },
        ResourceTarget::Stream { endpoint } => ResourceRequest::Stream {
            endpoint: endpoint.clone(),
        },
        ResourceTarget::Blob { namespace } => ResourceRequest::Blob {
            namespace: namespace.into(),
        },
        ResourceTarget::Secrets { reference } => ResourceRequest::Secrets {
            reference: reference.into(),
        },
        ResourceTarget::Events { subject } => ResourceRequest::Events {
            subject: subject.into(),
        },
        ResourceTarget::Telemetry { name } => ResourceRequest::Telemetry { name: name.into() },
        ResourceTarget::Service {
            service,
            publication,
        } => ResourceRequest::Service {
            service: service.into(),
            publication: publication.into(),
        },
        ResourceTarget::State {
            namespace,
            incarnation,
            entity,
            recovery_kind,
            recovery_scope,
            result_policy,
        } => ResourceRequest::State {
            namespace: namespace.into(),
            incarnation,
            entity: entity.map(str::to_owned),
            recovery_kind,
            recovery_scope: recovery_scope.into(),
            result_policy: result_policy.into(),
        },
    }
}

#[cfg(test)]
mod tests {
    use super::own_resource;
    use crate::capability::{
        ResourceConstraint, ResourceRequest, ResourceTarget, StreamEndpoint, StreamTransport,
    };

    #[test]
    fn owned_stream_target_retains_exact_endpoint_without_borrowed_authority() {
        let mut original = StreamEndpoint {
            host: "mail.example".into(),
            port: 587,
            transport: StreamTransport::Tcp,
        };
        let captured = own_resource(ResourceTarget::Stream {
            endpoint: &original,
        });
        let ResourceRequest::Stream { endpoint: retained } = captured else {
            panic!("retained stream authority must remain a stream target");
        };
        assert_eq!(retained, original);
        let scope = ResourceConstraint::Stream {
            endpoints: vec![retained.clone()],
        };
        assert!(scope.covers(&ResourceTarget::Stream {
            endpoint: &retained
        }));
        for alternate in [
            StreamEndpoint {
                host: "other.example".into(),
                ..retained.clone()
            },
            StreamEndpoint {
                port: 465,
                ..retained.clone()
            },
            StreamEndpoint {
                transport: StreamTransport::HostTls,
                ..retained.clone()
            },
        ] {
            assert!(!scope.covers(&ResourceTarget::Stream {
                endpoint: &alternate
            }));
        }
        original.host = "changed.example".into();
        original.port = 465;
        original.transport = StreamTransport::HostTls;
        drop(original);
        assert_eq!(retained.host, "mail.example");
        assert_eq!(retained.port, 587);
        assert_eq!(retained.transport, StreamTransport::Tcp);
        assert!(scope.covers(&ResourceTarget::Stream {
            endpoint: &retained
        }));
    }
}
