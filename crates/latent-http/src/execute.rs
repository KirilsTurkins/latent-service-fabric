//! Immediate operations: every hop has its own policy/audit acceptance barrier.
use crate::{
    destination::{self, Destination},
    network::{self, Network},
    provider::Inner,
    HttpError,
};
use latent_capabilities::broker::{
    http::{HttpCompletion, HttpOwnedRequest, HttpResponse, HTTP_CAPABILITY},
    pools::{PoolAdmission, PoolCall, ProviderClient},
    AuditProviderOutcome, CapabilityCallCost,
};
use latent_core::measurement::{Sample, Stage};
use latent_core::BudgetDimension;
use latent_policy::capability::ResourceTarget;
use std::sync::Arc;
pub(crate) mod request;
pub(crate) mod response;

/// Field order also protects an unpolled or cancelled invocation: owned typed
/// input and its selector drop before their original staged-byte reservation.
pub(crate) struct RequestOwner {
    pub destination: Destination,
    pub request: HttpOwnedRequest,
    pub logical: usize,
}

#[expect(
    clippy::too_many_lines,
    reason = "redirect ownership must drop the previous response, call and input before the next queue wait"
)]
pub(crate) async fn run(
    inner: Arc<Inner>,
    mut input: RequestOwner,
    mut client: Arc<ProviderClient<Network>>,
    mut admission: PoolAdmission,
) -> Result<HttpCompletion, HttpError> {
    let follows = input.request.method.follows_redirects()
        && input.request.body.as_ref().is_none_or(Vec::is_empty);
    let mut credentials_allowed = true;
    for hop in 0..=inner.config.limits.maximum_redirects {
        let sample = Sample::current();
        let queue = sample.span(Stage::HttpQueue);
        let ready = admission.wait().await?;
        drop(queue);
        let dispatch = sample.span(Stage::HttpDispatch);
        let cost = CapabilityCallCost::new(inner.config.limits.output_reservation())
            .with_typed_input_bytes(input.logical)
            .with_typed_request_digest(request::digest(&input.request, &input.destination)?)
            .with_charge(BudgetDimension::OutboundRequests, 1)?;
        let mut call = ready
            .dispatch(
                HTTP_CAPABILITY,
                "send",
                ResourceTarget::Http {
                    origin: &input.destination.origin,
                    method: input.request.method.as_str(),
                    path: input.destination.url.path(),
                },
                &[],
                cost,
            )
            .await?;
        drop(dispatch);
        let result = exchange(
            &inner,
            &mut call,
            &client,
            &mut input.request,
            &input.destination,
            credentials_allowed,
        )
        .await;
        // The socket is closed or parked only after its request/response owners
        // are gone. Audit durability is separate from provider acceptance.
        let audit = sample.span(Stage::HttpAudit);
        call.io_mut().finish_audit().await;
        drop(audit);
        let response = match result {
            Ok(response) => response,
            Err(error) => {
                return Ok(HttpCompletion {
                    response: Err(error),
                    owner: call,
                })
            }
        };
        if !follows
            || hop == inner.config.limits.maximum_redirects
            || !matches!(response.status(), 301 | 302 | 303 | 307 | 308)
        {
            return Ok(HttpCompletion {
                response: Ok(response),
                owner: call,
            });
        }
        let mut locations = response.headers().filter(|(name, _)| *name == "location");
        let Some((_, location)) = locations.next() else {
            drop(locations);
            return Ok(HttpCompletion {
                response: Ok(response),
                owner: call,
            });
        };
        if locations.next().is_some() || location.len() > 2048 {
            return Ok(HttpCompletion {
                response: Err(HttpError::InvalidUrl),
                owner: call,
            });
        }
        let url = input
            .destination
            .url
            .join(location)
            .map_err(|_| HttpError::InvalidUrl)?;
        let next = destination::parse(url.as_str(), &inner.config)?;
        if !inner.config.destinations[input.destination.index]
            .redirect_destinations
            .contains(&next.index)
        {
            return Ok(HttpCompletion {
                response: Err(HttpError::PermissionDenied),
                owner: call,
            });
        }
        if next.origin != input.destination.origin {
            // Strip every guest header, including application-specific secrets.
            // Never reintroduce credentials if a chain later returns to origin.
            input.request.clear_sensitive_headers();
            credentials_allowed = false;
        }
        input
            .request
            .replace_redirect_url(next.url.as_str().to_owned());
        let size = crate::headers::validate(
            &input.request,
            &inner.config.destinations[next.index],
            inner.config.limits,
        )?;
        let next_client = inner.client(next.index)?;
        let next_admission = inner.pools.admit_followup(&next_client, &call)?;
        let next_memory = input
            .request
            .memory()
            .followup(&next_admission, size.retained, 4096)?;
        // No wait can hold the old running permit (including a one-slot pool).
        drop(locations);
        drop(response);
        drop(call);
        input.request.install_followup(next_memory)?;
        admission = next_admission;
        client = next_client;
        input.destination = next;
        input.logical = size.logical;
    }
    unreachable!("finite redirect loop always returns its last response")
}
async fn exchange(
    inner: &Inner,
    call: &mut PoolCall,
    client: &Arc<ProviderClient<Network>>,
    request: &mut HttpOwnedRequest,
    destination: &Destination,
    credentials_allowed: bool,
) -> Result<HttpResponse, HttpError> {
    let mut dispatch = None;
    let mut received = false;
    let result = async {
        let sample = Sample::current();
        let input = sample.span(Stage::HttpRequest);
        let _headers = call
            .io()
            .reserve_scratch(2 * inner.config.limits.maximum_header_bytes + 8192, 1024)?;
        let wire = request::build(inner, request, destination, credentials_allowed)?;
        let memory = request.memory();
        let configured = &inner.config.destinations[destination.index];
        drop(input);
        let resolution = sample.span(Stage::HttpResolution);
        let answers = inner
            .resolver
            .resolve(&inner.pools, client, call, configured, destination.index)
            .await?;
        drop(resolution);
        let connect = sample.span(Stage::HttpConnect);
        let mut socket = network::connect(
            &inner.pools,
            client,
            call,
            configured,
            &answers,
            &inner.tls,
            inner.config.limits.maximum_headers,
        )
        .await?;
        drop(connect);
        let headers = sample.span(Stage::HttpHeaders);
        let Network::Http(connection) = socket.resource() else {
            unreachable!("HTTP connection")
        };
        connection.status.begin();
        dispatch = Some(Arc::clone(&connection.status));
        connection.input = Some(memory.clone());
        let reply = call
            .io()
            .wait_for(network::drive(
                &mut connection.driver,
                connection.sender.send_request(wire),
            ))
            .await??
            .map_err(|_| HttpError::ConnectionFailed)?;
        connection.status.check_head()?;
        if !(200..=599).contains(&reply.status().as_u16()) {
            return Err(HttpError::ConnectionFailed);
        }
        response::validate(reply.headers(), inner.config.limits)?;
        received = true;
        call.io_mut()
            .record_provider_outcome(AuditProviderOutcome::HttpResponseReceived)?;
        drop(headers);
        let body = sample.span(Stage::HttpBody);
        let reply = response::read(
            call,
            connection,
            reply,
            inner.config.limits,
            request.method == latent_capabilities::broker::http::HttpMethod::Head,
        )
        .await?;
        drop(body);
        let _release = sample.span(Stage::HttpReturn);
        // Finishing a known response need not wait for an idle peer. Polling
        // readiness drives only already-ready work; a pending driver is closed.
        let ready =
            std::future::poll_fn(|cx| std::task::Poll::Ready(connection.sender.poll_ready(cx)))
                .await;
        let reusable = matches!(ready, std::task::Poll::Ready(Ok(())))
            && connection.driver.is_some()
            && memory.strong_count() == 2;
        if reusable {
            connection.input = None;
            let _ = socket.park();
        }
        // Otherwise actual socket/driver/Bytes owners drop before this returns.
        Ok(reply)
    }
    .await;
    if !received {
        let possible = dispatch.is_some_and(|status| status.wrote());
        call.io_mut().record_provider_outcome(if possible {
            AuditProviderOutcome::Unknown
        } else {
            AuditProviderOutcome::Rejected
        })?;
        if possible && result.is_err() {
            return Err(HttpError::Uncertain);
        }
    }
    result
}
