//! Same-compiler bridge between the owned Rust std and the granted network WIT.
#![cfg(target_arch = "wasm32")]

use std::any::Any;
use std::io::{self, ErrorKind};
use std::net::SocketAddr;
use std::sync::OnceLock;

#[allow(
    clippy::same_length_and_capacity,
    reason = "wit-bindgen takes ownership of canonical ABI allocations"
)]
mod bindings {
    #[cfg(not(feature = "nonblocking"))]
    wit_bindgen::generate!({
        path: "../../wit/platform/network",
        world: "contract-probe",
        generate_all,
        sync: true,
        type_section_suffix: "-rust-standard-network",
    });
    #[cfg(feature = "nonblocking")]
    wit_bindgen::generate!({
        path: ["../../wit/platform/network", "../../wit/platform/network-nonblocking", "wit"],
        world: "latent:rust-standard-network/nonblocking-client@0.1.0",
        generate_all,
        sync: true,
        type_section_suffix: "-rust-standard-network-nonblocking",
    });
}

pub use bindings::latent::network::streams;
#[cfg(feature = "nonblocking")]
pub use bindings::latent::network_nonblocking::streams as nonblocking;
use streams::{Connection, ErrorCode, StreamError};

const WINDOW: usize = 16 * 1024;
type Owner = dyn Any + Send + Sync;

struct Socket {
    connection: Option<Connection>,
    write_failure: OnceLock<StreamError>,
    #[cfg(feature = "nonblocking")]
    nonblocking: std::sync::atomic::AtomicBool,
}

impl Drop for Socket {
    fn drop(&mut self) {
        if let Some(connection) = self.connection.take() {
            let _ = streams::close(connection);
        }
    }
}

fn socket(owner: &Owner) -> io::Result<&Socket> {
    owner
        .downcast_ref::<Socket>()
        .ok_or_else(|| io::Error::from(ErrorKind::NotConnected))
}

fn connection(owner: &Owner) -> io::Result<&Connection> {
    socket(owner)?
        .connection
        .as_ref()
        .ok_or_else(|| io::Error::from(ErrorKind::NotConnected))
}

fn error(e: &StreamError) -> io::Error {
    let kind = match e.code {
        ErrorCode::InvalidInput => ErrorKind::InvalidInput,
        ErrorCode::InvalidState => ErrorKind::NotConnected,
        ErrorCode::Unsupported => ErrorKind::Unsupported,
        ErrorCode::Denied | ErrorCode::Revoked => ErrorKind::PermissionDenied,
        ErrorCode::Exhausted => ErrorKind::QuotaExceeded,
        ErrorCode::DnsFailed => ErrorKind::AddrNotAvailable,
        ErrorCode::ConnectFailed => ErrorKind::ConnectionRefused,
        ErrorCode::Timeout => ErrorKind::TimedOut,
        ErrorCode::Cancelled => ErrorKind::ConnectionAborted,
        ErrorCode::TlsFailed | ErrorCode::IoFailed | ErrorCode::Uncertain => ErrorKind::Other,
    };
    io::Error::new(
        kind,
        format!(
            "{:?}, accepted prefix {}, may have applied {}",
            e.code, e.accepted_prefix_bytes, e.may_have_applied
        ),
    )
}

// Each symbol has a single maintained consumer in std's TCP PAL. Its Rust ABI
// and type-erased owner are private to the same pinned compiler distribution.
#[allow(unsafe_code)]
#[unsafe(no_mangle)]
pub extern "Rust" fn __lsf_std_tcp_connect_v1(
    addr: SocketAddr,
    timeout: Option<u32>,
) -> io::Result<Box<Owner>> {
    let request = streams::ConnectRequest {
        host: addr.ip().to_string(),
        port: addr.port(),
        transport: streams::Transport::Tcp,
        timeout_millis: timeout,
    };
    let conn = streams::connect(&request).map_err(|failure| error(&failure))?;
    Ok(Box::new(Socket {
        connection: Some(conn),
        write_failure: OnceLock::new(),
        #[cfg(feature = "nonblocking")]
        nonblocking: std::sync::atomic::AtomicBool::new(false),
    }))
}

#[allow(unsafe_code)]
#[unsafe(no_mangle)]
pub extern "Rust" fn __lsf_std_tcp_read_v1(
    owner: &Owner,
    bytes: &mut [u8],
    timeout: Option<u32>,
) -> io::Result<usize> {
    let maximum = bytes.len().min(WINDOW);
    let source = connection(owner)?;
    let limit = u32::try_from(maximum).expect("16 KiB transfer bound");
    #[cfg(feature = "nonblocking")]
    if socket(owner)?
        .nonblocking
        .load(std::sync::atomic::Ordering::Relaxed)
    {
        return match nonblocking::try_read(source, limit).map_err(|e| error(&e))? {
            nonblocking::ReadResult::WouldBlock => Err(ErrorKind::WouldBlock.into()),
            nonblocking::ReadResult::Eof => Ok(0),
            nonblocking::ReadResult::Bytes(chunk) => copy_received(&chunk, &mut bytes[..maximum]),
        };
    }
    match streams::read(source, limit, timeout).map_err(|e| error(&e))? {
        None => Ok(0),
        Some(chunk) => copy_received(&chunk, &mut bytes[..maximum]),
    }
}

fn copy_received(chunk: &streams::Chunk, bytes: &mut [u8]) -> io::Result<usize> {
    let data = streams::chunk_bytes(chunk).map_err(|failure| error(&failure))?;
    if data.is_empty() || data.len() > bytes.len() {
        return Err(io::Error::from(ErrorKind::InvalidData));
    }
    bytes[..data.len()].copy_from_slice(&data);
    Ok(data.len())
}

#[allow(unsafe_code)]
#[unsafe(no_mangle)]
pub extern "Rust" fn __lsf_std_tcp_write_v1(
    owner: &Owner,
    bytes: &[u8],
    timeout: Option<u32>,
) -> io::Result<usize> {
    let maximum = bytes.len().min(WINDOW);
    let socket = socket(owner)?;
    if let Some(failure) = socket.write_failure.get() {
        return Err(error(failure));
    }
    let target = connection(owner)?;
    let bytes = &bytes[..maximum];
    #[cfg(feature = "nonblocking")]
    if socket
        .nonblocking
        .load(std::sync::atomic::Ordering::Relaxed)
    {
        let written = match nonblocking::try_write(target, bytes) {
            Ok(nonblocking::WriteResult::WouldBlock) => return Err(ErrorKind::WouldBlock.into()),
            Ok(nonblocking::WriteResult::Written(count)) => Ok(count),
            Err(failure) => Err(failure),
        };
        return accepted_bytes(socket, written, maximum);
    }
    accepted_bytes(socket, streams::write(target, bytes, timeout), maximum)
}

fn accepted_bytes(
    socket: &Socket,
    written: Result<u32, StreamError>,
    maximum: usize,
) -> io::Result<usize> {
    let accepted = match written {
        Ok(count) => count,
        Err(failure) if failure.may_have_applied || failure.accepted_prefix_bytes != 0 => {
            // Report the confirmed short write once. The next write must expose
            // the stored terminal even if write_all immediately requests the suffix.
            let prefix = failure.accepted_prefix_bytes;
            let stored = socket.write_failure.get_or_init(|| failure);
            if prefix == 0 {
                return Err(error(stored));
            }
            prefix
        }
        Err(failure) => return Err(error(&failure)),
    };
    if accepted as usize > maximum {
        return Err(io::Error::from(ErrorKind::InvalidData));
    }
    Ok(accepted as usize)
}

#[allow(unsafe_code)]
#[unsafe(no_mangle)]
pub extern "Rust" fn __lsf_std_tcp_set_nonblocking_v1(
    owner: &Owner,
    enabled: bool,
) -> io::Result<()> {
    #[cfg(feature = "nonblocking")]
    socket(owner)?
        .nonblocking
        .store(enabled, std::sync::atomic::Ordering::Relaxed);
    #[cfg(not(feature = "nonblocking"))]
    {
        let _ = socket(owner)?;
        if enabled {
            return Err(ErrorKind::Unsupported.into());
        }
    }
    Ok(())
}

#[allow(unsafe_code)]
#[unsafe(no_mangle)]
pub extern "Rust" fn __lsf_std_tcp_shutdown_send_v1(owner: &Owner) -> io::Result<()> {
    streams::shutdown(connection(owner)?, streams::ShutdownMode::Send)
        .map(|_| ())
        .map_err(|failure| error(&failure))
}
