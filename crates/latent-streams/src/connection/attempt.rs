//! One original connect future progresses on its caller's executor. No detached
//! task can resume it after cancellation or produce another physical attempt.
use super::{current_until, Handle};
use crate::{
    connection_registry::{arc_bytes, OpeningObservation, OpeningTicket},
    error,
    strong_owner::StrongOwner,
    StreamError, StreamErrorCode, StreamProvider,
};
use latent_capabilities::broker::{
    io::StreamConnectAuthority,
    network::{
        nonblocking::{ConnectAttempt, ConnectStatus},
        OutboundStream, SharedStreamScope, StreamConnectRequest, StreamInvocation, StreamOperation,
        STREAM_CAPABILITY,
    },
    pools::{PoolCall, ProviderMetadata},
    AuditProviderOutcome, CapabilityAuditDurability, CapabilityCallCost, CapabilitySession,
    ProviderCall,
};
use latent_core::{HostMemoryReservation, PlatformError};
use latent_policy::capability::{ResourceTarget, StreamTransport};
use std::{
    future::{poll_fn, Future},
    pin::Pin,
    sync::{Mutex, OnceLock},
    task::{Context, Poll},
    time::Instant,
};

pub(crate) struct Opening {
    pub(crate) ticket: OpeningTicket,
    pub(crate) notice: Option<Notice>,
}
struct Admission {
    authority: StreamConnectAuthority,
    scope: SharedStreamScope,
    opening: OpeningObservation,
    deadline: Instant,
}
struct Record {
    admitted: OnceLock<Admission>,
    provider: StreamProvider,
    destination: usize,
    _memory: HostMemoryReservation,
    _metadata: ProviderMetadata,
}
#[derive(Clone)]
pub(crate) struct Notice(StrongOwner<Record>);
impl Notice {
    pub(super) fn admit(
        &self,
        call: &PoolCall,
        scope: &SharedStreamScope,
        opening: &OpeningTicket,
        deadline: Instant,
    ) -> Result<(), StreamError> {
        let receipt = Admission {
            authority: call.io().retain_stream_connect_authority()?,
            scope: scope.clone(),
            opening: opening.observation(),
            deadline,
        };
        self.0
            .admitted
            .set(receipt)
            .map_err(|_| error(StreamErrorCode::InvalidState))
    }
    fn admission(&self) -> &Admission {
        self.0
            .admitted
            .get()
            .expect("only an admitted attempt is published")
    }
    async fn current(&self) -> Result<(), StreamError> {
        let admission = self.admission();
        current_until(|| admission.authority.recheck(), admission.deadline).await?;
        Ok(())
    }
    async fn authorize(&self, operation: &str) -> Result<ProviderCall, StreamError> {
        self.current().await?;
        let endpoint = &self.0.provider.inner.config.destinations[self.0.destination].endpoint;
        let prepared = self.admission().scope.with_session(|s| {
            s.prepare_owned_dispatch(
                STREAM_CAPABILITY,
                operation,
                ResourceTarget::Stream { endpoint },
                &[],
                CapabilityCallCost::new(0),
            )
        })?;
        Ok(prepared
            .dispatch(|call| {
                call.require_host_mode()?;
                Ok::<_, PlatformError>(call)
            })
            .await??)
    }
    async fn audit(&self, call: &mut ProviderCall, success: bool) -> Result<(), StreamError> {
        call.record_provider_outcome(if success {
            AuditProviderOutcome::HostCompleted
        } else {
            AuditProviderOutcome::Unknown
        })?;
        if call.finish_audit().await == CapabilityAuditDurability::OutcomeUnknown {
            return Err(error(StreamErrorCode::Uncertain));
        }
        Ok(())
    }
    async fn guarded(&self, call: &mut ProviderCall) -> Result<(), StreamError> {
        let original = self.admission();
        let deadline = original.deadline.min(call.deadline());
        current_until(
            || {
                original.authority.recheck()?;
                call.recheck_authority()
            },
            deadline,
        )
        .await?;
        Ok(())
    }
}

enum Phase {
    Pending(StreamInvocation),
    Connected(Box<dyn OutboundStream>),
    Failed(StreamError),
    Consumed,
}
impl Phase {
    fn completed(result: Result<Box<dyn OutboundStream>, StreamError>) -> Self {
        match result {
            Ok(connection) => Self::Connected(connection),
            Err(fault) => Self::Failed(fault),
        }
    }
    fn status(&self) -> Result<ConnectStatus, StreamError> {
        match self {
            Self::Pending(_) => Ok(ConnectStatus::Pending),
            Self::Connected(stream) => {
                let handle = (stream.as_ref() as &dyn std::any::Any)
                    .downcast_ref::<Handle>()
                    .ok_or_else(|| error(StreamErrorCode::InvalidState))?;
                let state = handle
                    .connection
                    .state
                    .lock()
                    .map_err(|_| error(StreamErrorCode::Uncertain))?;
                if state.closing {
                    return Err(error(
                        state.failure.unwrap_or(StreamErrorCode::InvalidState),
                    ));
                }
                if Instant::now()
                    >= handle
                        .connection
                        .deadline
                        .min(state.last_progress + handle.connection.idle)
                {
                    return Err(error(StreamErrorCode::Timeout));
                }
                Ok(ConnectStatus::Connected)
            }
            Self::Failed(fault) => Ok(ConnectStatus::Failed(*fault)),
            Self::Consumed => Err(error(StreamErrorCode::InvalidState)),
        }
    }
}
struct Shared {
    phase: Mutex<Phase>,
    notice: Notice,
}
impl Shared {
    fn advance(&self, cx: &mut Context<'_>) -> Result<ConnectStatus, StreamError> {
        let mut phase = self
            .phase
            .lock()
            .map_err(|_| error(StreamErrorCode::Uncertain))?;
        let Phase::Pending(future) = &mut *phase else {
            return phase.status();
        };
        let Poll::Ready(result) = Pin::new(future).poll(cx) else {
            return Ok(ConnectStatus::Pending);
        };
        let previous = std::mem::replace(&mut *phase, Phase::completed(result));
        let status = phase.status();
        drop(phase);
        drop(previous);
        status
    }
    fn take(&self) -> Phase {
        let mut phase = self
            .phase
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        std::mem::replace(&mut *phase, Phase::Consumed)
    }
}
pub(super) struct Attempt {
    shared: StrongOwner<Shared>,
}
impl Drop for Attempt {
    fn drop(&mut self) {
        drop(self.shared.take());
    }
}
pub(crate) fn begin(
    provider: &StreamProvider,
    session: &CapabilitySession,
    request: StreamConnectRequest,
) -> StreamOperation<Box<dyn ConnectAttempt>> {
    if !cfg!(all(
        target_os = "linux",
        any(test, feature = "development-outbound")
    )) || request.endpoint.transport != StreamTransport::Tcp
    {
        return Err(error(StreamErrorCode::Unsupported));
    }
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    if provider.inner.native_bank.is_some() {
        return Err(error(StreamErrorCode::Unsupported));
    }
    request.endpoint.validate()?;
    let destination = provider
        .inner
        .config
        .destinations
        .iter()
        .position(|v| v.endpoint == request.endpoint)
        .ok_or_else(|| error(StreamErrorCode::Denied))?;
    let prepared = session.prepare_io_future_with(
        |(mut future, notice): (StreamInvocation, Notice)| async move {
            // Poll the original request up to the durable dispatch and physical prepayment boundary.
            // Pending after that point returns the same still-owned future to the affine attempt.
            let result = poll_fn(|cx| match Pin::new(&mut future).poll(cx) {
                Poll::Ready(value) => Poll::Ready(Some(value)),
                Poll::Pending if notice.0.admitted.get().is_some() => Poll::Ready(None),
                Poll::Pending => Poll::Pending,
            })
            .await;
            if notice.0.admitted.get().is_none() {
                return Err(result
                    .and_then(Result::err)
                    .unwrap_or_else(|| error(StreamErrorCode::InvalidState)));
            }
            notice.current().await?;
            let phase = result.map_or_else(|| Phase::Pending(future), Phase::completed);
            Ok(Box::new(Attempt {
                shared: StrongOwner::new(Shared {
                    phase: Mutex::new(phase),
                    notice,
                }),
            }) as Box<dyn ConnectAttempt>)
        },
    )?;
    let bytes =
        arc_bytes::<Shared>() + arc_bytes::<Record>() + std::mem::size_of::<Attempt>() + 3 * 64;
    let metadata = provider.inner.pools.reserve_protocol_metadata(bytes)?;
    let mut memory = session.reserve_host_memory(bytes as u64)?;
    memory.confirm();
    let notice = Notice(StrongOwner::new(Record {
        admitted: OnceLock::new(),
        provider: provider.clone(),
        destination,
        _memory: memory,
        _metadata: metadata,
    }));
    let future = provider.start_opening(session, request, Some(notice.clone()))?;
    Ok(prepared.finish((future, notice)))
}

impl ConnectAttempt for Attempt {
    fn status(&self) -> StreamOperation<ConnectStatus> {
        let shared = self.shared.clone();
        let prepared = self.shared.notice.admission().scope.with_session(|s| {
            s.prepare_io_future(move || async move {
                let mut call = shared.notice.authorize("ready").await?;
                let result = poll_fn(|cx| Poll::Ready(shared.advance(cx))).await;
                shared.notice.audit(&mut call, result.is_ok()).await?;
                shared.notice.guarded(&mut call).await?;
                shared
                    .phase
                    .lock()
                    .map_err(|_| error(StreamErrorCode::Uncertain))?
                    .status()?;
                result
            })
        })?;
        Ok(prepared.finish())
    }

    fn finish(self: Box<Self>) -> StreamOperation<Box<dyn OutboundStream>> {
        let notice = self.shared.notice.clone();
        let prepared = notice.admission().scope.with_session(|s| {
            s.prepare_io_future(move || async move {
                let shared = &self.shared;
                shared.notice.current().await?;
                poll_fn(|cx| Poll::Ready(shared.advance(cx))).await?;
                match shared.take() {
                    Phase::Connected(connection) => {
                        let handle = (connection.as_ref() as &dyn std::any::Any)
                            .downcast_ref::<Handle>()
                            .ok_or_else(|| error(StreamErrorCode::InvalidState))?;
                        handle.connection.connect_handoff_current().await?;
                        Ok(connection)
                    }
                    Phase::Failed(fault) => Err(fault),
                    Phase::Pending(_) | Phase::Consumed => {
                        Err(error(StreamErrorCode::InvalidState))
                    }
                }
            })
        })?;
        Ok(prepared.finish())
    }

    fn cancel(self: Box<Self>) -> StreamOperation<()> {
        let notice = self.shared.notice.clone();
        let prepared = notice.admission().scope.with_session(|s| {
            s.prepare_io_future(move || async move {
                let mut call = self.shared.notice.authorize("close").await?;
                let phase = self.shared.take();
                drop(phase);
                let retired = self.shared.notice.admission().opening.retired()?;
                self.shared.notice.audit(&mut call, retired).await?;
                // Closing the original operation may stop its I/O. The independent
                // close grant and paid generation observation must still be current.
                super::recheck_provider(&mut call).await?;
                if !retired {
                    return Err(error(StreamErrorCode::Uncertain));
                }
                Ok(())
            })
        })?;
        Ok(prepared.finish())
    }
}
