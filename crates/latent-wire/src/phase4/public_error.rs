//! Public Phase 4 failures discard private engine and provider diagnostics.
use crate::{
    invocation::{public_platform_error, sanitize_platform_error, InvocationLimits},
    management::ManagementLimits,
};
use latent_core::{PlatformError, PlatformErrorCode};
use latent_rpc::{
    control::v1 as c, invocation::v1 as i, phase4::Response, platform_error::grpc_code,
    transaction::v1 as t,
};
use prost::Message;
use tonic::Status;

const MAX_STATUS_BYTES: usize = 8192;

pub(super) fn unsupported_profile() -> Status {
    encode_status(
        PlatformError {
            code: PlatformErrorCode::IncompatibleContract,
            message: "unsupported Phase 4 profile".into(),
            retryable: false,
            details: Vec::new(),
        },
        MAX_STATUS_BYTES,
    )
}

pub(super) fn status(error: PlatformError, limits: &ManagementLimits) -> Status {
    let mut error = public_platform_error(error, &limits.auth);
    // A retryable platform error is not authority to submit a command again.
    error.retryable = false;
    error.details.truncate(16);
    encode_status(error, limits.max_response_bytes.min(MAX_STATUS_BYTES))
}

fn encode_status(error: PlatformError, maximum: usize) -> Status {
    let code = grpc_code(error.code);
    let mut wire = c::PlatformError::from(error);
    if wire.encoded_len() > maximum {
        wire.detail_items.clear();
    }
    if wire.encoded_len() <= maximum {
        Status::with_details(code, wire.message.as_str(), wire.encode_to_vec().into())
    } else {
        Status::new(code, wire.message)
    }
}

pub(super) fn sanitize(response: &mut Response, limits: &InvocationLimits) -> Result<(), Status> {
    let command = match response {
        Response::LookupCommand(value) => value.command.as_mut(),
        Response::LookupCommit(value) => value.command.as_mut(),
        Response::InvokeCommand(value) => {
            invocation(value.invocation.as_mut(), limits)?;
            value.command.as_mut()
        }
        Response::CancelCommand(value) => value.command.as_mut(),
        Response::Query(value) => {
            invocation(value.invocation.as_mut(), limits)?;
            None
        }
        _ => None,
    };
    if let Some(command) = command {
        command.retained_result = match command.retained_result.take() {
            Some(t::command_inspection::RetainedResult::TechnicalFailure(value)) => Some(
                t::command_inspection::RetainedResult::TechnicalFailure(clean(value, limits)?),
            ),
            original => original,
        };
        if let Some(value) = command.cleanup_failure.take() {
            command.cleanup_failure = Some(clean(value, limits)?);
        }
    }
    Ok(())
}
fn invocation(
    value: Option<&mut i::InvokeResponse>,
    limits: &InvocationLimits,
) -> Result<(), Status> {
    if let Some(value) = value {
        value.result = match value.result.take() {
            Some(i::invoke_response::Result::PlatformFailure(error)) => Some(
                i::invoke_response::Result::PlatformFailure(clean(error, limits)?),
            ),
            original => original,
        };
    }
    Ok(())
}
fn clean(value: i::PlatformError, limits: &InvocationLimits) -> Result<i::PlatformError, Status> {
    sanitize_platform_error(value, limits)
        .map_err(|()| Status::internal("invalid Phase 4 platform failure"))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rpc_refusal_preserves_known_currentness_and_discards_private_diagnostics() {
        let refusal = status(
            PlatformError {
                code: PlatformErrorCode::DependencyFailed,
                message: "/private/credential".into(),
                retryable: true,
                details: vec![
                    latent_core::ErrorDetail {
                        kind: "admission.currentness".into(),
                        fields: [("reason".into(), "admission-restart-clock-floor".into())].into(),
                    },
                    latent_core::ErrorDetail {
                        kind: "engine-debug".into(),
                        fields: [("path".into(), "/private/credential".into())].into(),
                    },
                ],
            },
            &ManagementLimits::default(),
        );
        assert_eq!(refusal.code(), tonic::Code::FailedPrecondition);
        let wire = c::PlatformError::decode(refusal.details()).unwrap();
        assert_eq!(wire.code, "dependency-failed");
        assert!(!wire.message.contains("credential"));
        assert!(!wire.retryable);
        assert_eq!(wire.detail_items.len(), 1);
        assert_eq!(
            wire.detail_items[0].fields["reason"],
            "admission-restart-clock-floor"
        );
    }

    #[test]
    fn technical_cleanup_diagnostics_are_redacted_without_changing_durable_outcome() {
        let mut response = Response::from(t::LookupCommandResponse {
            command: Some(t::CommandInspection {
                outcome: t::CommandOutcome::Committed as i32,
                metadata_durable: true,
                application_state_committed: true,
                cleanup_failure: Some(i::PlatformError {
                    code: "internal".into(),
                    message: "/private/store key=secret".into(),
                    detail_items: vec![i::ErrorDetail {
                        kind: "engine-debug".into(),
                        fields: [("path".into(), "/private/store".into())].into(),
                    }],
                    retryable: false,
                }),
                ..Default::default()
            }),
        });
        sanitize(&mut response, &InvocationLimits::default()).unwrap();
        let Response::LookupCommand(value) = response else {
            panic!("lookup");
        };
        let command = value.command.unwrap();
        assert_eq!(command.outcome, t::CommandOutcome::Committed as i32);
        assert!(command.application_state_committed);
        let failure = command.cleanup_failure.unwrap();
        assert!(!failure.message.contains("secret"));
        assert!(failure.detail_items.is_empty());
    }
    #[test]
    fn business_rejection_and_success_payloads_remain_original_application_values() {
        let rejection = i::DeclaredError {
            code: "account-blocked".into(),
            message: "original business rejection".into(),
            payload: (vec![0, 255]).into(),
            ..Default::default()
        };
        let mut response = Response::from(t::LookupCommandResponse {
            command: Some(t::CommandInspection {
                retained_result: Some(t::command_inspection::RetainedResult::BusinessRejection(
                    rejection.clone(),
                )),
                ..Default::default()
            }),
        });
        sanitize(&mut response, &InvocationLimits::default()).unwrap();
        let Response::LookupCommand(value) = response else {
            panic!("lookup");
        };
        assert_eq!(
            value.command.unwrap().retained_result,
            Some(t::command_inspection::RetainedResult::BusinessRejection(
                rejection
            ))
        );
        let success = i::Success {
            payload: (vec![1, 0, 255]).into(),
            media_type: "application/octet-stream".into(),
            ..Default::default()
        };
        let mut response = Response::from(t::QueryResponse {
            invocation: Some(i::InvokeResponse {
                result: Some(i::invoke_response::Result::Success(success.clone())),
                ..Default::default()
            }),
            ..Default::default()
        });
        sanitize(&mut response, &InvocationLimits::default()).unwrap();
        let Response::Query(value) = response else {
            panic!("query");
        };
        assert_eq!(
            value.invocation.unwrap().result,
            Some(i::invoke_response::Result::Success(success))
        );
    }
}
