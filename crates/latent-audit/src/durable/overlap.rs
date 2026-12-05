use super::{AuditCapabilityResourceClass, AuditControlAction, AuditOperationAttempt};

// Two pending connects can each own a separate readiness observation.
pub(super) const MAX_PENDING: usize = 4;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Operation {
    Stream,
    Clock,
    Exclusive,
}

impl Operation {
    pub(super) fn of(attempt: &AuditOperationAttempt) -> Self {
        let Some(context) = attempt.identities.capability.as_ref() else {
            return Self::Exclusive;
        };
        match (attempt.action, context.resource_class) {
            (AuditControlAction::CapabilityCall, AuditCapabilityResourceClass::Stream) => {
                Self::Stream
            }
            (AuditControlAction::CapabilityCall, AuditCapabilityResourceClass::Clock)
                if context.capability == "latent:clock/monotonic@0.1.0"
                    && context.operation == "now-nanos" =>
            {
                Self::Clock
            }
            _ => Self::Exclusive,
        }
    }

    pub(super) fn can_overlap(self, other: Self) -> bool {
        matches!(
            (self, other),
            (Self::Stream, Self::Stream | Self::Clock) | (Self::Clock, Self::Stream)
        )
    }
}
