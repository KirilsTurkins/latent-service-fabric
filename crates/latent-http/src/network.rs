//! A pool entry owns the real socket and HTTP driver. No task is detached.
use crate::streaming::wire::RequestBody;
use crate::{destination::canonical, dns::Answers, HttpDestination, HttpError};
use latent_capabilities::broker::{
    http::HttpInputMemory,
    io::IoBuffer,
    pools::{
        ConnectionReservation, PoolCall, PooledConnection, ProviderClient, ProviderMetadata,
        ProviderPools,
    },
};
use std::{
    future::Future,
    net::SocketAddr,
    pin::Pin,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    task::{Context, Poll},
};
use tokio::{
    io::{AsyncRead, AsyncWrite, ReadBuf},
    net::{TcpSocket, TcpStream, UdpSocket},
};
use tokio_rustls::{client::TlsStream, TlsConnector};

type Driver =
    hyper::client::conn::http1::Connection<hyper_util::rt::TokioIo<TrackedStream>, RequestBody>;
pub(crate) enum Network {
    Dns(DnsConnection),
    Http(Box<HttpConnection>),
}
pub(crate) struct DnsConnection {
    pub socket: DnsSocket,
    pub _memory: ProviderMetadata,
}
pub(crate) enum DnsSocket {
    Udp(UdpSocket),
    Tcp(TcpStream),
}
// Shared by the HTTP/1 driver and its single in-flight exchange. A rejected
// response must retain the fact that the request already went on the wire.
#[derive(Default)]
pub(crate) struct ExchangeStatus {
    wrote: AtomicBool,
    invalid_head: AtomicBool,
}

impl ExchangeStatus {
    pub fn begin(&self) {
        self.wrote.store(false, Ordering::Release);
        self.invalid_head.store(false, Ordering::Release);
    }

    pub fn wrote(&self) -> bool {
        self.wrote.load(Ordering::Acquire)
    }

    pub fn check_head(&self) -> Result<(), HttpError> {
        if self.invalid_head.load(Ordering::Acquire) {
            return Err(HttpError::ConnectionFailed);
        }
        Ok(())
    }
}

pub(crate) struct HttpConnection {
    pub sender: hyper::client::conn::http1::SendRequest<RequestBody>,
    pub driver: Option<Driver>,
    pub peer: SocketAddr,
    pub status: Arc<ExchangeStatus>,
    pub input: Option<HttpInputMemory>,
    reason: Option<crate::reason::Capture>,
    _memory: ProviderMetadata,
}
pub(crate) struct ResponseSettings {
    pub maximum_headers: usize,
    pub reason: Option<IoBuffer>,
}
impl HttpConnection {
    /// The driver is deliberately dormant while parked. Poll it once before
    /// enqueueing a new request so Hyper can consume an idle EOF, TLS close
    /// or unsolicited bytes. A close racing an actual send remains uncertain.
    async fn ready_for_reuse(&mut self) -> bool {
        let Some(driver) = self.driver.as_mut() else {
            return false;
        };
        std::future::poll_fn(|cx| {
            let open = Pin::new(&mut *driver).poll(cx).is_pending()
                && matches!(self.sender.poll_ready(cx), Poll::Ready(Ok(())));
            Poll::Ready(open)
        })
        .await
    }

    pub fn take_reason(
        &mut self,
        version: http::Version,
        status: u16,
    ) -> Result<Option<IoBuffer>, HttpError> {
        let reason = self
            .reason
            .as_ref()
            .ok_or(HttpError::ConnectionFailed)?
            .lock()
            .map_err(|_| HttpError::ConnectionFailed)?
            .take()
            .ok_or(HttpError::ConnectionFailed)?;
        if !crate::reason::supports_version(version) {
            return Ok(None);
        }
        reason.finish(status).map(Some)
    }
}
pub(crate) async fn connect(
    pools: &ProviderPools,
    client: &Arc<ProviderClient<Network>>,
    call: &PoolCall,
    destination: &HttpDestination,
    answers: &Answers,
    tls: &Arc<rustls::ClientConfig>,
    maximum_headers: usize,
) -> Result<PooledConnection<Network>, HttpError> {
    connect_for(
        pools,
        client,
        crate::protocol::ProtocolScope::Invocation(call),
        destination,
        answers,
        tls,
        maximum_headers,
    )
    .await
}
pub(crate) async fn connect_for(
    pools: &ProviderPools,
    client: &Arc<ProviderClient<Network>>,
    scope: crate::protocol::ProtocolScope<'_>,
    destination: &HttpDestination,
    answers: &Answers,
    tls: &Arc<rustls::ClientConfig>,
    maximum_headers: usize,
) -> Result<PooledConnection<Network>, HttpError> {
    connect_for_settings(
        pools,
        client,
        scope,
        destination,
        answers,
        tls,
        ResponseSettings {
            maximum_headers,
            reason: None,
        },
    )
    .await
}
pub(crate) async fn connect_with_reason(
    pools: &ProviderPools,
    client: &Arc<ProviderClient<Network>>,
    call: &PoolCall,
    destination: &HttpDestination,
    answers: &Answers,
    tls: &Arc<rustls::ClientConfig>,
    settings: ResponseSettings,
) -> Result<PooledConnection<Network>, HttpError> {
    connect_for_settings(
        pools,
        client,
        crate::protocol::ProtocolScope::Invocation(call),
        destination,
        answers,
        tls,
        settings,
    )
    .await
}
async fn connect_for_settings(
    pools: &ProviderPools,
    client: &Arc<ProviderClient<Network>>,
    scope: crate::protocol::ProtocolScope<'_>,
    destination: &HttpDestination,
    answers: &Answers,
    tls: &Arc<rustls::ClientConfig>,
    mut settings: ResponseSettings,
) -> Result<PooledConnection<Network>, HttpError> {
    let reused = checkout_for(client, scope).await?;
    if let Some(mut connection) = reused {
        if let Network::Http(http) = connection.resource() {
            scope.checkpoint()?;
            let valid = answers.contains(canonical(http.peer.ip()))
                && destination.addresses.permits(http.peer.ip())
                && (settings.reason.is_none() || http.reason.is_some());
            if valid && http.ready_for_reuse().await {
                if let Some(capture) = &http.reason {
                    *capture.lock().map_err(|_| HttpError::ConnectionFailed)? =
                        settings.reason.take().map(crate::reason::Reason::new);
                }
                latent_core::measurement::Sample::current()
                    .record(latent_core::measurement::Stage::HttpReuse, 1);
                return Ok(connection);
            }
        }
        drop(connection);
    }
    let reservation = reserve_for(client, scope).await?;
    // Rustls caps handshake messages at 64 KiB. This separate shared charge
    // covers its finite record/handshake state and Hyper's fixed header buffers;
    // request/body storage has its own actual owner. It is not a total RSS claim.
    let memory = pools.reserve_protocol_metadata(256 * 1024)?;
    let mut connected = None;
    for ip in answers.iter() {
        scope.checkpoint()?;
        if !destination.addresses.permits(ip) {
            return Err(HttpError::PermissionDenied);
        }
        // No HTTP bytes exist yet; only these finite approved peers are tried.
        if let Ok(stream) = scope
            .wait(bounded_tcp_connect(SocketAddr::new(
                ip,
                destination.origin.port,
            )))
            .await?
        {
            connected = Some(stream);
            break;
        }
    }
    let stream = connected.ok_or(HttpError::ConnectionFailed)?;
    let peer = stream
        .peer_addr()
        .map_err(|_| HttpError::ConnectionFailed)?;
    if !answers.contains(canonical(peer.ip()))
        || !destination.addresses.permits(peer.ip())
        || peer.port() != destination.origin.port
    {
        return Err(HttpError::PermissionDenied);
    }
    stream
        .set_nodelay(true)
        .map_err(|_| HttpError::ConnectionFailed)?;
    let stream = if destination.origin.scheme == "https" {
        let name = rustls::pki_types::ServerName::try_from(destination.origin.host.clone())
            .map_err(|_| HttpError::InvalidUrl)?;
        let connector = TlsConnector::from(Arc::clone(tls));
        let _handshake = latent_core::measurement::Sample::current()
            .span(latent_core::measurement::Stage::HttpTls);
        let stream = scope
            .wait(connector.connect_with(name, stream, |connection| {
                connection.set_buffer_limit(Some(16384));
            }))
            .await?
            .map_err(|_| HttpError::TlsFailed)?;
        if stream
            .get_ref()
            .1
            .alpn_protocol()
            .is_some_and(|p| p != b"http/1.1")
        {
            return Err(HttpError::TlsFailed);
        }
        Stream::Tls(Box::new(stream))
    } else {
        Stream::Tcp(stream)
    };
    let status = Arc::new(ExchangeStatus::default());
    // Only phase profiles allocate a reason buffer. A pooled connection keeps
    // only the empty slot after its response; the activation buffer moves out.
    let reason = settings
        .reason
        .take()
        .map(|buffer| Arc::new(Mutex::new(Some(crate::reason::Reason::new(buffer)))));
    let tracked = TrackedStream {
        stream,
        status: Arc::clone(&status),
        reason: reason.clone(),
        head: crate::reason::Parser::default(),
    };
    let builder = connection_builder(settings.maximum_headers);
    let (sender, driver) = scope
        .wait(builder.handshake(hyper_util::rt::TokioIo::new(tracked)))
        .await?
        .map_err(|_| HttpError::ConnectionFailed)?;
    reservation
        .connected(Network::Http(Box::new(HttpConnection {
            sender,
            driver: Some(driver),
            peer,
            status,
            input: None,
            reason,
            _memory: memory,
        })))
        .map_err(Into::into)
}
async fn checkout_for(
    client: &Arc<ProviderClient<Network>>,
    scope: crate::protocol::ProtocolScope<'_>,
) -> Result<Option<PooledConnection<Network>>, HttpError> {
    Ok(match scope {
        crate::protocol::ProtocolScope::Invocation(call) => client.checkout_wait(call).await?,
        crate::protocol::ProtocolScope::Maintenance(_) => None,
        crate::protocol::ProtocolScope::Deferred(request) => {
            client.checkout_deferred_wait(request).await?
        }
    })
}

async fn reserve_for(
    client: &Arc<ProviderClient<Network>>,
    scope: crate::protocol::ProtocolScope<'_>,
) -> Result<ConnectionReservation<Network>, HttpError> {
    Ok(match scope {
        crate::protocol::ProtocolScope::Invocation(call) => {
            // Only pre-dial setup is serialized. Once the other connection
            // exists, its pending headers/body do not own the setup slot.
            client.reserve_http_connection_wait(call).await?
        }
        crate::protocol::ProtocolScope::Maintenance(request) => {
            client.reserve_maintenance_connection(request)?
        }
        crate::protocol::ProtocolScope::Deferred(request) => {
            client.reserve_deferred_connection_wait(request).await?
        }
    })
}

fn connection_builder(maximum_headers: usize) -> hyper::client::conn::http1::Builder {
    let mut builder = hyper::client::conn::http1::Builder::new();
    builder
        .max_headers(maximum_headers)
        .max_buf_size(32768)
        .http09_responses(false)
        .allow_spaces_after_header_name_in_responses(false)
        .allow_obsolete_multiline_headers_in_responses(false)
        .ignore_invalid_headers_in_responses(false);
    builder
}

/// Drive the connection and its consumer in the caller's original future. The
/// completed driver is dropped once; a cancellation drops its actual socket.
pub(crate) async fn drive<F: Future>(
    driver: &mut Option<Driver>,
    future: F,
) -> Result<F::Output, HttpError> {
    let mut future = std::pin::pin!(future);
    std::future::poll_fn(|cx| {
        if let Poll::Ready(value) = future.as_mut().poll(cx) {
            return Poll::Ready(Ok(value));
        }
        let Some(connection) = driver.as_mut() else {
            return Poll::Ready(Err(HttpError::ConnectionFailed));
        };
        if Pin::new(connection).poll(cx).is_ready() {
            *driver = None;
            return match future.as_mut().poll(cx) {
                Poll::Ready(value) => Poll::Ready(Ok(value)),
                Poll::Pending => Poll::Ready(Err(HttpError::ConnectionFailed)),
            };
        }
        future.as_mut().poll(cx).map(Ok)
    })
    .await
}
pub(crate) enum Stream {
    Tcp(TcpStream),
    Tls(Box<TlsStream<TcpStream>>),
}
pub(crate) struct TrackedStream {
    stream: Stream,
    head: crate::reason::Parser,
    status: Arc<ExchangeStatus>,
    reason: Option<crate::reason::Capture>,
}
impl AsyncRead for TrackedStream {
    fn poll_read(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buffer: &mut ReadBuf<'_>,
    ) -> Poll<std::io::Result<()>> {
        const FRAME: usize = 32768;
        let this = self.get_mut();
        let before = buffer.filled().len();
        let mut read = |target: &mut ReadBuf<'_>| match &mut this.stream {
            Stream::Tcp(stream) => Pin::new(stream).poll_read(cx, target),
            Stream::Tls(stream) => Pin::new(stream).poll_read(cx, target),
        };
        // Hyper's adaptive read size limits its reservation request, while a
        // BytesMut may already expose a larger spare region. Do not let a
        // coalesced TCP response exceed the charged single-frame ceiling.
        let result = if buffer.remaining() > FRAME {
            let mut bounded = ReadBuf::new(buffer.initialize_unfilled_to(FRAME));
            let result = read(&mut bounded);
            let received = bounded.filled().len();
            if matches!(result, Poll::Ready(Ok(()))) {
                buffer.advance(received);
            }
            result
        } else {
            read(buffer)
        };
        if matches!(result, Poll::Ready(Ok(())))
            && this
                .head
                .read(&buffer.filled()[before..], this.reason.as_ref())
                .is_err()
        {
            // Leave transport I/O intact. The response boundary rejects
            // the head before its status, headers or body become visible.
            this.status.invalid_head.store(true, Ordering::Release);
        }
        result
    }
}
impl AsyncWrite for TrackedStream {
    fn poll_write(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        bytes: &[u8],
    ) -> Poll<std::io::Result<usize>> {
        let this = self.get_mut();
        let result = match &mut this.stream {
            Stream::Tcp(stream) => Pin::new(stream).poll_write(cx, bytes),
            Stream::Tls(stream) => Pin::new(stream).poll_write(cx, bytes),
        };
        if matches!(result, Poll::Ready(Ok(n)) if n > 0) {
            // Every exchange clears wrote before dispatch. Reset once on
            // the first write, never on a later chunk of the same upload.
            if !this.status.wrote.swap(true, Ordering::AcqRel) {
                this.head = crate::reason::Parser::default();
            }
        }
        result
    }
    fn poll_flush(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<std::io::Result<()>> {
        match &mut self.get_mut().stream {
            Stream::Tcp(stream) => Pin::new(stream).poll_flush(cx),
            Stream::Tls(stream) => Pin::new(stream).poll_flush(cx),
        }
    }
    fn poll_shutdown(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<std::io::Result<()>> {
        match &mut self.get_mut().stream {
            Stream::Tcp(stream) => Pin::new(stream).poll_shutdown(cx),
            Stream::Tls(stream) => Pin::new(stream).poll_shutdown(cx),
        }
    }
}

async fn bounded_tcp_connect(peer: SocketAddr) -> std::io::Result<TcpStream> {
    let socket = if peer.is_ipv4() {
        TcpSocket::new_v4()?
    } else {
        TcpSocket::new_v6()?
    };
    socket.set_send_buffer_size(16 * 1024)?;
    socket.set_recv_buffer_size(32 * 1024)?;
    socket.connect(peer).await
}
