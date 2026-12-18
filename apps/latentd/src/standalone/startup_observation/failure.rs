use latent_effects::{
    authority::AuthorityError, dispatch_store::DispatchStoreError, runtime::DispatcherError,
};
use latent_state::{
    embedded::StoreError, protected_store::ProtectedStoreError, store_io::StoreIoError,
};
use serde::Serialize;

/// Finite producer-owned codes; no paths, error strings or record bytes.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase", tag = "owner", content = "reason")]
pub(in crate::standalone) enum Failure {
    Platform(&'static str),
    Dispatcher(&'static str),
    Authority(&'static str),
    Protected(&'static str),
    Storage(&'static str),
    Worker(&'static str),
}
impl From<&latent_core::PlatformError> for Failure {
    fn from(error: &latent_core::PlatformError) -> Self {
        if let Some(reason) =
            deferred_event_binding_reason(error).or_else(|| protected_startup_reason(error))
        {
            return Self::Authority(reason);
        }
        Self::Platform(error.code.wire_code())
    }
}
const EVENT_BINDING: &str = "deferred-event-binding";

#[derive(Clone, Copy)]
pub(in crate::standalone) enum DeferredEventRefusal {
    RequirementsMissing,
    RequirementsMismatch,
    ContractMismatch,
    ProviderMismatch,
    CredentialMismatch,
}

impl DeferredEventRefusal {
    const fn code(self) -> &'static str {
        match self {
            Self::RequirementsMissing => "requirements-missing",
            Self::RequirementsMismatch => "requirements-mismatch",
            Self::ContractMismatch => "contract-mismatch",
            Self::ProviderMismatch => "provider-mismatch",
            Self::CredentialMismatch => "credential-mismatch",
        }
    }

    pub(in crate::standalone) fn detail(self) -> latent_core::ErrorDetail {
        latent_core::ErrorDetail {
            kind: EVENT_BINDING.into(),
            fields: latent_core::Metadata::from([("reason".into(), self.code().into())]),
        }
    }
}

pub(crate) fn deferred_event_binding_reason(
    error: &latent_core::PlatformError,
) -> Option<&'static str> {
    let [detail] = error.details.as_slice() else {
        return None;
    };
    if error.code != latent_core::PlatformErrorCode::PermissionDenied
        || detail.kind != EVENT_BINDING
        || detail.fields.len() != 1
    {
        return None;
    }
    let actual = detail.fields.get("reason")?;
    [
        DeferredEventRefusal::RequirementsMissing,
        DeferredEventRefusal::RequirementsMismatch,
        DeferredEventRefusal::ContractMismatch,
        DeferredEventRefusal::ProviderMismatch,
        DeferredEventRefusal::CredentialMismatch,
    ]
    .into_iter()
    .map(DeferredEventRefusal::code)
    .find(|reason| actual.as_str() == *reason)
}

pub(crate) fn protected_startup_reason(error: &latent_core::PlatformError) -> Option<&'static str> {
    use latent_core::PlatformErrorCode::{StateConflict, Unavailable};
    match (error.code, error.message.as_str(), error.details.as_slice()) {
        (Unavailable, "admission-restart-clock-floor", []) => Some("admission-restart-clock-floor"),
        // Current admission owners carry one typed currentness detail.
        // Keep accepting the original detail-free refusal above.
        (Unavailable, "admission-restart-clock-floor", [detail])
            if error.retryable
                && detail.kind == "admission.currentness"
                && detail.fields.len() == 1
                && detail.fields.get("reason").map(String::as_str)
                    == Some("admission-restart-clock-floor") =>
        {
            Some("admission-restart-clock-floor")
        }
        (StateConflict, "configured-bindings-differ-from-durable-definitions", []) => {
            Some("configured-bindings-differ-from-durable-definitions")
        }
        _ => None,
    }
}

impl From<DispatcherError> for Failure {
    fn from(error: DispatcherError) -> Self {
        match error {
            DispatcherError::InvalidConfiguration => Self::Dispatcher("invalidConfiguration"),
            DispatcherError::UnsupportedOrdering => Self::Dispatcher("unsupportedOrdering"),
            DispatcherError::InvalidAdapter => Self::Dispatcher("invalidAdapter"),
            DispatcherError::CheckpointRequired => Self::Dispatcher("checkpointRequired"),
            DispatcherError::AdmissionClosed => Self::Dispatcher("admissionClosed"),
            DispatcherError::Authority(error) => Self::from(error),
            DispatcherError::Store(error) => Self::from(error),
            DispatcherError::ProtectedStore(error) => Self::from(error),
            DispatcherError::Worker(error) => Self::from(error),
        }
    }
}
impl From<DispatchStoreError> for Failure {
    fn from(error: DispatchStoreError) -> Self {
        match error {
            DispatchStoreError::Storage(error) => Self::from(error),
            DispatchStoreError::Authority(error) => Self::from(error),
            DispatchStoreError::StaleEpoch => Self::Dispatcher("staleEpoch"),
        }
    }
}
impl From<AuthorityError> for Failure {
    fn from(error: AuthorityError) -> Self {
        Self::Authority(match error {
            AuthorityError::Invalid => "invalid",
            AuthorityError::Capacity => "capacity",
            AuthorityError::PolicyBlocked => "policyBlocked",
            AuthorityError::UnsupportedFormat => "unsupportedFormat",
            AuthorityError::Expired => "expired",
            AuthorityError::ClockDiscontinuity => "clockDiscontinuity",
            AuthorityError::Stale => "stale",
            AuthorityError::Unavailable => "unavailable",
        })
    }
}
impl From<ProtectedStoreError> for Failure {
    fn from(error: ProtectedStoreError) -> Self {
        match error {
            ProtectedStoreError::Store(error) => Self::from(error),
            ProtectedStoreError::Io(error) => Self::from(error),
            ProtectedStoreError::InvalidConfiguration => Self::Protected("invalidConfiguration"),
            ProtectedStoreError::UnsupportedPlatform => Self::Protected("unsupportedPlatform"),
            ProtectedStoreError::UnsupportedFilesystem => Self::Protected("unsupportedFilesystem"),
            ProtectedStoreError::UnsafeRoot => Self::Protected("unsafeRoot"),
            ProtectedStoreError::ForeignView => Self::Protected("foreignView"),
            ProtectedStoreError::CommitUncertain => Self::Protected("commitUncertain"),
        }
    }
}
impl From<StoreError> for Failure {
    fn from(error: StoreError) -> Self {
        Self::Storage(match error {
            StoreError::Invalid => "invalid",
            StoreError::Capacity => "capacity",
            StoreError::Conflict => "conflict",
            StoreError::Corrupt => "corrupt",
            StoreError::UnsupportedFormat => "unsupportedFormat",
            StoreError::Unavailable => "unavailable",
            StoreError::CommitUncertain => "commitUncertain",
            StoreError::SnapshotExpired => "snapshotExpired",
        })
    }
}
impl From<StoreIoError> for Failure {
    fn from(error: StoreIoError) -> Self {
        Self::Worker(match error {
            StoreIoError::InvalidLimits => "invalidLimits",
            StoreIoError::AdmissionClosed => "admissionClosed",
            StoreIoError::RecoveryUnavailable => "recoveryUnavailable",
            StoreIoError::CustodyBusy => "custodyBusy",
            StoreIoError::CustodyMismatch => "custodyMismatch",
            StoreIoError::CustodyExpired => "custodyExpired",
            StoreIoError::QueueFull => "queueFull",
            StoreIoError::AcceptedFull => "acceptedFull",
            StoreIoError::ByteBudget => "byteBudget",
            StoreIoError::JobTooLarge => "jobTooLarge",
            StoreIoError::Exhausted => "exhausted",
            StoreIoError::Poisoned => "poisoned",
            StoreIoError::WorkerStartFailed => "workerStartFailed",
            StoreIoError::RecoveryRequired => "recoveryRequired",
            StoreIoError::InitializationFailed => "initializationFailed",
            StoreIoError::NotStarted => "notStarted",
            StoreIoError::FinalizationFailed => "finalizationFailed",
            StoreIoError::DrainWaiterBusy => "drainWaiterBusy",
            StoreIoError::AlreadyDelivered => "alreadyDelivered",
        })
    }
}

#[cfg(test)]
mod tests {
    use super::{
        deferred_event_binding_reason, protected_startup_reason, DeferredEventRefusal, Failure,
    };
    use latent_core::{PlatformError, PlatformErrorCode};

    #[test]
    fn only_the_original_restart_floor_reason_reaches_the_operator_diagnostic() {
        let mut error = PlatformError {
            code: PlatformErrorCode::Unavailable,
            message: "admission-restart-clock-floor".into(),
            retryable: false,
            details: vec![],
        };
        assert_eq!(
            protected_startup_reason(&error),
            Some("admission-restart-clock-floor")
        );
        assert_eq!(
            Failure::from(&error),
            Failure::Authority("admission-restart-clock-floor")
        );
        error.message = "admission-restart-clock-floor with private state path".into();
        assert_eq!(protected_startup_reason(&error), None);
        error.message = "admission-restart-clock-floor".into();
        error.code = PlatformErrorCode::PermissionDenied;
        assert_eq!(protected_startup_reason(&error), None);
    }

    #[test]
    fn current_restart_floor_requires_a_matching_closed_detail() {
        let mut error = PlatformError {
            code: PlatformErrorCode::Unavailable,
            message: "admission-restart-clock-floor".into(),
            retryable: true,
            details: vec![latent_core::ErrorDetail {
                kind: "admission.currentness".into(),
                fields: latent_core::Metadata::from([(
                    "reason".into(),
                    "admission-restart-clock-floor".into(),
                )]),
            }],
        };
        assert_eq!(
            Failure::from(&error),
            Failure::Authority("admission-restart-clock-floor")
        );
        error.details[0]
            .fields
            .insert("private".into(), "private-value".into());
        assert_eq!(protected_startup_reason(&error), None);
        error.details[0].fields.remove("private");
        error.details[0]
            .fields
            .insert("reason".into(), "admission-clock-regression".into());
        assert_eq!(protected_startup_reason(&error), None);
        error.message = "admission-clock-regression".into();
        assert_eq!(protected_startup_reason(&error), None);
    }

    #[test]
    fn durable_binding_mismatch_is_distinct_from_an_ordinary_conflict() {
        let mut error = PlatformError {
            code: PlatformErrorCode::StateConflict,
            message: "configured-bindings-differ-from-durable-definitions".into(),
            retryable: false,
            details: vec![],
        };
        assert_eq!(
            Failure::from(&error),
            Failure::Authority("configured-bindings-differ-from-durable-definitions")
        );
        error
            .details
            .push(DeferredEventRefusal::ProviderMismatch.detail());
        assert_eq!(Failure::from(&error), Failure::Platform("state-conflict"));
        error.details.clear();
        error.message = "configured bindings differ at a private path".into();
        assert_eq!(Failure::from(&error), Failure::Platform("state-conflict"));
    }

    #[test]
    fn only_a_closed_binding_reason_reaches_the_operator_diagnostic() {
        let detail = DeferredEventRefusal::ProviderMismatch.detail();
        let mut error = PlatformError {
            code: PlatformErrorCode::PermissionDenied,
            message: "private-message".into(),
            retryable: false,
            details: vec![detail.clone()],
        };
        assert_eq!(
            deferred_event_binding_reason(&error),
            Some("provider-mismatch")
        );
        assert_eq!(
            Failure::from(&error),
            Failure::Authority("provider-mismatch")
        );
        error.details[0]
            .fields
            .insert("value".into(), "unrecognized".into());
        assert_eq!(deferred_event_binding_reason(&error), None);
        error.details = vec![detail];
        error.code = PlatformErrorCode::Unavailable;
        assert_eq!(deferred_event_binding_reason(&error), None);
    }
}
