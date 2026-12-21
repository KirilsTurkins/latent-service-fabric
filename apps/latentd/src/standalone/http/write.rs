use latent_ingress::http::{browser, Delivery, Scheme};
use std::{future::Future, io, task::Poll};
use tokio::io::{AsyncWrite, AsyncWriteExt};

const BODY_CHUNK: usize = 16 * 1024;

pub(super) async fn delivery<W: AsyncWrite + Unpin>(
    socket: &mut W,
    mut delivery: Delivery,
    close: bool,
    scheme: Scheme,
) -> io::Result<()> {
    delivery
        .enforce_browser_profile(scheme)
        .map_err(|_| io::ErrorKind::InvalidData)?;
    let body = delivery
        .remaining_body()
        .map_err(|_| io::ErrorKind::TimedOut)?;
    let first = body.len().min(BODY_CHUNK);
    // Status, connection, content length, field prefixes and final CRLF
    // fit in 128 bytes even for the widest integer fields. Count the
    // remaining immutable bytes before allocating the charged first write.
    let fields = || delivery.headers().chain(browser::security_headers(scheme));
    let fixed = 128
        + delivery
            .media_type()
            .unwrap_or("application/octet-stream")
            .len();
    let capacity = fields().fold(fixed, |n, header| {
        n + header.name.len() + header.value.len() + 4
    });
    let vectored = first > 0 && socket.is_write_vectored();
    let additional = if vectored { 0 } else { first };
    let mut head = Vec::with_capacity(capacity.min(super::head::MAX_HEAD) + additional);
    std::io::Write::write_fmt(
        &mut head,
        format_args!("HTTP/1.1 {} Response\r\n", delivery.status()),
    )?;
    if close {
        head.extend_from_slice(b"Connection: close\r\n");
    }
    if let Some(length) = delivery.content_length() {
        std::io::Write::write_fmt(&mut head, format_args!("Content-Length: {length}\r\n"))?;
    }
    if let Some(media) = delivery.media_type() {
        head.extend_from_slice(b"Content-Type: ");
        head.extend_from_slice(media.as_bytes());
        head.extend_from_slice(b"\r\n");
    } else {
        head.extend_from_slice(b"Content-Type: application/octet-stream\r\n");
    }
    for header in fields() {
        head.extend_from_slice(header.name.as_bytes());
        head.extend_from_slice(b": ");
        head.extend_from_slice(header.value);
        head.extend_from_slice(b"\r\n");
    }
    head.extend_from_slice(b"\r\n");
    if head.len() > super::head::MAX_HEAD {
        return Err(io::ErrorKind::InvalidData.into());
    }
    // Let the first authorized transport poll carry both the response headers
    // and its first bounded body chunk. A short JSON result fits completely.
    if vectored {
        current(&delivery, write_pair(socket, &head, &body[..first])).await?;
    } else {
        head.extend_from_slice(&body[..first]);
        current(&delivery, socket.write_all(&head)).await?;
    }
    current(&delivery, socket.flush()).await?;
    drop(head);
    delivery
        .mark_headers_written()
        .map_err(|_| io::ErrorKind::TimedOut)?;
    delivery
        .advance(first)
        .map_err(|_| io::ErrorKind::TimedOut)?;
    loop {
        let remaining = delivery
            .remaining_body()
            .map_err(|_| io::ErrorKind::TimedOut)?;
        if remaining.is_empty() {
            break;
        }
        let n = current(
            &delivery,
            socket.write(&remaining[..remaining.len().min(BODY_CHUNK)]),
        )
        .await?;
        if n == 0 {
            return Err(io::ErrorKind::WriteZero.into());
        }
        // TLS write accepts plaintext into its own finite buffer. Advance the
        // delivery only after flushing the corresponding encrypted socket writes.
        current(&delivery, socket.flush()).await?;
        delivery.advance(n).map_err(|_| io::ErrorKind::TimedOut)?;
    }
    delivery.finish().map_err(|_| io::ErrorKind::TimedOut)?;
    Ok(())
}

/// Both slices stay owned and charged by the caller. A short write may
/// stop inside either slice, including the boundary between head and body.
pub(super) async fn write_pair<W: AsyncWrite + Unpin>(
    socket: &mut W,
    head: &[u8],
    body: &[u8],
) -> io::Result<()> {
    let mut parts = [io::IoSlice::new(head), io::IoSlice::new(body)];
    let mut remaining = &mut parts[..];
    while !remaining.is_empty() {
        let n = socket.write_vectored(remaining).await?;
        if n == 0 {
            return Err(io::ErrorKind::WriteZero.into());
        }
        io::IoSlice::advance_slices(&mut remaining, n);
    }
    Ok(())
}

async fn current<T>(
    delivery: &Delivery,
    future: impl Future<Output = io::Result<T>>,
) -> io::Result<T> {
    tokio::pin!(future);
    std::future::poll_fn(
        |context| match delivery.with_current(|| future.as_mut().poll(context)) {
            Ok(poll) => poll,
            Err(error) => Poll::Ready(Err(io::Error::new(io::ErrorKind::PermissionDenied, error))),
        },
    )
    .await
}
pub(super) async fn error<W: AsyncWrite + Unpin>(
    socket: &mut W,
    status: u16,
    scheme: Scheme,
) -> io::Result<()> {
    // Only fixed local status numbers, never request text, token or guest error.
    let mut head = format!("HTTP/1.1 {status} Rejected\r\nConnection: close\r\nContent-Length: 0\r\nCache-Control: no-store\r\n");
    // Includes parser/admission failures before an asset policy can be captured.
    head.push_str("Vary: ");
    head.push_str(super::assets::cross_origin::VARY);
    head.push_str("\r\n");
    for header in browser::security_headers(scheme) {
        head.push_str(header.name);
        head.push_str(": ");
        head.push_str(std::str::from_utf8(header.value).expect("static security header"));
        head.push_str("\r\n");
    }
    head.push_str("\r\n");
    socket.write_all(head.as_bytes()).await?;
    socket.flush().await
}

#[cfg(test)]
mod tests;
