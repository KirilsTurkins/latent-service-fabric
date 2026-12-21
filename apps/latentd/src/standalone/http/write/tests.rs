use super::*;
use latent_activation::TraceContext;
use latent_core::{
    IncomingDeadline, InvocationPrincipal, Metadata, PrincipalKind, SpanId, TraceId,
};
use latent_ingress::http::{
    DeliveryFence, HeaderView, HttpError, HttpPool, HttpVersion, RawHead, TrustedContext,
    EXCHANGE_RESERVATION_BYTES,
};
use std::{
    pin::Pin,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
    task::Context,
    time::{Duration, Instant},
};

struct ShortWriter {
    remaining: usize,
    received: Vec<u8>,
}
impl AsyncWrite for ShortWriter {
    fn poll_write(
        mut self: Pin<&mut Self>,
        _: &mut Context<'_>,
        bytes: &[u8],
    ) -> Poll<io::Result<usize>> {
        let n = self.remaining.min(bytes.len());
        self.received.extend_from_slice(&bytes[..n]);
        Poll::Ready(Ok(n))
    }
    fn poll_flush(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        Poll::Ready(Ok(()))
    }
    fn poll_shutdown(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        Poll::Ready(Ok(()))
    }
}

#[tokio::test]
async fn paired_writes_resume_inside_either_slice_and_fail_on_zero() {
    for width in [1, 2, 4, 8] {
        let mut writer = ShortWriter {
            remaining: width,
            received: Vec::new(),
        };
        write_pair(&mut writer, b"head", b"abcdef").await.unwrap();
        assert_eq!(writer.received, b"headabcdef");
    }
    let mut writer = ShortWriter {
        remaining: 0,
        received: Vec::new(),
    };
    let failure = write_pair(&mut writer, b"header", b"body")
        .await
        .unwrap_err();
    assert_eq!(failure.kind(), io::ErrorKind::WriteZero);
}

struct Fence(AtomicBool);
impl DeliveryFence for Fence {
    fn with_current(
        &self,
        action: &mut dyn FnMut() -> Result<(), HttpError>,
    ) -> Result<(), HttpError> {
        if !self.0.load(Ordering::Acquire) {
            return Err(HttpError::Forbidden);
        }
        action()
    }
}

struct Socket {
    fence: Arc<Fence>,
    accepted: Vec<u8>,
}
impl AsyncWrite for Socket {
    fn poll_write(
        mut self: Pin<&mut Self>,
        _: &mut Context<'_>,
        bytes: &[u8],
    ) -> Poll<io::Result<usize>> {
        assert!(self.fence.0.load(Ordering::Acquire));
        self.accepted.extend_from_slice(bytes);
        self.fence.0.store(false, Ordering::Release);
        Poll::Ready(Ok(bytes.len()))
    }
    fn poll_flush(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        panic!("no transport flush after revocation");
    }
    fn poll_shutdown(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        Poll::Ready(Ok(()))
    }
}

#[tokio::test]
async fn first_current_transport_poll_carries_a_small_transaction_response() {
    let pool = HttpPool::new(1, EXCHANGE_RESERVATION_BYTES).unwrap();
    let invocation = pool
        .begin(
            RawHead {
                version: HttpVersion::Http11,
                method: "GET",
                scheme: Scheme::Http,
                authority: "localhost",
                target: "/result",
                headers: &[HeaderView {
                    name: "host",
                    value: b"localhost",
                }],
            },
            IncomingDeadline::new(Instant::now() + Duration::from_secs(30), 2_000_000_000_000),
        )
        .unwrap()
        .finish(
            TrustedContext::new(
                InvocationPrincipal {
                    subject: "caller".into(),
                    kind: PrincipalKind::User,
                    tenant: None,
                    service: None,
                    claims: Metadata::new(),
                },
                TraceContext {
                    trace_id: TraceId("0123456789abcdef0123456789abcdef".into()),
                    span_id: SpanId("0123456789abcdef".into()),
                    trace_flags: 1,
                    baggage: Metadata::new(),
                },
            )
            .unwrap(),
        )
        .unwrap()
        .into_invocation()
        .unwrap();
    let fence = Arc::new(Fence(AtomicBool::new(true)));
    let body = br#"{"disposition":"committed"}"#;
    let response = invocation
        .complete_transaction(200, body.to_vec(), fence.clone())
        .unwrap();
    let mut socket = Socket {
        fence,
        accepted: Vec::new(),
    };
    let result = delivery(&mut socket, response, true, Scheme::Http).await;
    assert_eq!(result.unwrap_err().kind(), io::ErrorKind::PermissionDenied);
    let wire = std::str::from_utf8(&socket.accepted).unwrap();
    let (headers, accepted_body) = wire.split_once("\r\n\r\n").unwrap();
    assert!(headers.contains(&format!("Content-Length: {}\r\n", body.len())));
    assert_eq!(accepted_body.as_bytes(), body);
    assert_eq!(pool.snapshot().reserved_bytes, 0);
}
