use std::time::Duration;

use latent_core::ActivationClock;
use latent_wire::invocation::AuthenticatedInvocationContext;
use tonic::body::Body;
use tonic::codegen::http::Request;
use tonic::Status;

use super::io::ConnectionInfo;
use super::TransportConfig;

pub(in crate::standalone) fn credential_principal<'a>(
    config: &'a TransportConfig,
    token: &str,
) -> Option<&'a latent_core::InvocationPrincipal> {
    if token.is_empty() || token.len() > 512 {
        return None;
    }
    config
        .credentials
        .iter()
        .find(|credential| credential.token == token)
        .map(|credential| &credential.principal)
}

pub(super) fn authenticate(
    request: &mut Request<Body>,
    config: &TransportConfig,
    clock: &dyn ActivationClock,
) -> Result<(), Status> {
    // Capture before validation/cloning, while still inside Service::call and
    // before Tonic constructs its outer grpc-timeout sleep.
    let sample = clock.sample();
    let mut authorization = request.headers().get_all("authorization").iter();
    let token = authorization
        .next()
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.strip_prefix("Bearer "))
        .filter(|value| !value.is_empty() && value.len() <= 512)
        .ok_or_else(unauthenticated)?;
    if authorization.next().is_some() {
        return Err(unauthenticated());
    }
    let credential = config
        .credentials
        .iter()
        .find(|value| value.token == token)
        .ok_or_else(unauthenticated)?;
    let mut timeouts = request.headers().get_all("grpc-timeout").iter();
    let maximum = match request.uri().path() {
        latent_wire::management::RELEASE_PREPARATION_RPC_PATH => {
            Duration::from_millis(latent_wire::management::MAX_RELEASE_PREPARATION_WAIT_MILLIS)
        }
        latent_wire::management::WEB_PREPARATION_RPC_PATH => {
            Duration::from_millis(latent_wire::management::MAX_WEB_PREPARATION_WAIT_MILLIS)
        }
        latent_wire::management::WEB_PUBLICATION_RPC_PATH
        | latent_wire::management::WEB_EVIDENCE_RPC_PATH => {
            Duration::from_millis(latent_wire::management::MAX_WEB_MUTATION_WAIT_MILLIS)
        }
        _ => config.request_timeout,
    };
    let requested = timeouts
        .next()
        .map(|value| {
            value
                .to_str()
                .map_err(|_| invalid_timeout())
                .and_then(parse_timeout)
        })
        .transpose()?;
    let timeout = requested.unwrap_or(maximum).min(maximum);
    if timeouts.next().is_some() {
        return Err(invalid_timeout());
    }
    if timeout.is_zero() {
        return Err(Status::deadline_exceeded(
            "standalone request deadline has expired",
        ));
    }
    // A validated, single caller timeout already within the cap is an exact
    // gRPC duration. Preserve its bytes and the original ingress time.
    if requested != Some(timeout) {
        let mut bounded = tonic::Request::new(());
        bounded.set_timeout(timeout);
        let timeout_header = bounded
            .metadata()
            .get("grpc-timeout")
            .expect("bounded timeout");
        request.headers_mut().insert(
            "grpc-timeout",
            tonic::codegen::http::HeaderValue::from_bytes(timeout_header.as_encoded_bytes())
                .map_err(|_| invalid_timeout())?,
        );
    }
    let expiry = sample
        .monotonic()
        .checked_add(timeout)
        .ok_or_else(invalid_timeout)?;
    let millis =
        u64::try_from(timeout.as_nanos().div_ceil(1_000_000)).map_err(|_| invalid_timeout())?;
    let unix = sample
        .unix_millis()
        .checked_add(millis)
        .ok_or_else(invalid_timeout)?;
    let mut context = AuthenticatedInvocationContext::new(credential.principal.clone())
        .with_transport_deadline_at(unix, expiry);
    if request.uri().path() == "/latent.invocation.v1.InvocationService/Invoke" {
        if let Some(observer) = clock.deadline_diagnostic_observer() {
            if let Some(token) =
                observer.begin(latent_core::DeadlineDiagnosticObservation::Ingress {
                    observed_at: sample.monotonic(),
                    expires_at: Some(expiry),
                    deadline_unix_millis: Some(unix),
                })
            {
                context = context.with_deadline_diagnostic_token(token);
            }
        }
    }
    if request
        .extensions()
        .get::<ConnectionInfo>()
        .is_some_and(|connection| !connection.mark_authenticated())
    {
        return Err(Status::deadline_exceeded(
            "standalone connection authentication deadline expired",
        ));
    }
    request.extensions_mut().insert(context);
    Ok(())
}

fn parse_timeout(value: &str) -> Result<Duration, Status> {
    if !(2..=9).contains(&value.len()) || !value.is_ascii() {
        return Err(invalid_timeout());
    }
    let (number, unit) = value.split_at(value.len() - 1);
    if !number.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(invalid_timeout());
    }
    let number = number.parse::<u64>().map_err(|_| invalid_timeout())?;
    match unit {
        "H" => Ok(Duration::from_secs(number * 3600)),
        "M" => Ok(Duration::from_secs(number * 60)),
        "S" => Ok(Duration::from_secs(number)),
        "m" => Ok(Duration::from_millis(number)),
        "u" => Ok(Duration::from_micros(number)),
        "n" => Ok(Duration::from_nanos(number)),
        _ => Err(invalid_timeout()),
    }
}

fn invalid_timeout() -> Status {
    Status::invalid_argument("invalid standalone transport timeout")
}
fn unauthenticated() -> Status {
    Status::unauthenticated("a configured standalone credential is required")
}
