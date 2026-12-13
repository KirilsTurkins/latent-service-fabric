//! Keep the exact provider cause and progress on the admitted DNS owner.
//! The generic packet driver never sees an ambient socket or creates a task.
use super::stream_socket::Socket;
use crate::{StreamError, StreamErrorCode};
use latent_network::NetworkError;
use std::{net::SocketAddr, sync::Arc};

#[path = "dns_packets.rs"]
mod packets;

pub(crate) struct NativeIo {
    socket: Arc<Socket>,
    fault: Option<StreamError>,
    protocol_progress: bool,
}

pub(crate) type Exchange = packets::Framed<NativeIo>;

impl Exchange {
    pub fn new(socket: Arc<Socket>, server: SocketAddr) -> Self {
        Self::bind(
            NativeIo {
                socket,
                fault: None,
                protocol_progress: false,
            },
            server,
        )
    }
    /// Private typed cause for the outer original connection. DNS protocol/
    /// framing byte prefixes never become application plaintext acceptance.
    pub fn take_failure(&mut self) -> Option<StreamError> {
        self.io.fault.take()
    }
    pub fn may_have_applied(&self) -> bool {
        self.io.protocol_progress
            || self
                .io
                .fault
                .is_some_and(|fault| fault.may_have_applied || fault.accepted_prefix_bytes != 0)
    }
}

impl NativeIo {
    fn failed(&mut self, fault: StreamError) -> NetworkError {
        if self.fault.is_none() {
            self.fault = Some(fault);
        }
        match fault.code {
            StreamErrorCode::Timeout => NetworkError::DeadlineExceeded,
            StreamErrorCode::Denied => NetworkError::PermissionDenied,
            StreamErrorCode::Revoked | StreamErrorCode::Cancelled => NetworkError::Closed,
            StreamErrorCode::Exhausted => NetworkError::ResourceExhausted,
            _ => NetworkError::DnsFailed,
        }
    }
}

impl packets::DnsIo for NativeIo {
    async fn connect(&mut self, server: SocketAddr) -> Result<(), NetworkError> {
        self.socket
            .connect(server)
            .await
            .map_err(|fault| self.failed(fault))
    }

    fn try_write(&mut self, input: &[u8]) -> Result<Option<usize>, NetworkError> {
        let written = self
            .socket
            .try_write(input, None)
            .map_err(|fault| self.failed(fault))?;
        self.protocol_progress |= written.is_some_and(|count| count != 0);
        Ok(written)
    }

    fn try_read(&mut self, output: &mut [u8]) -> Result<Option<usize>, NetworkError> {
        self.socket
            .try_read(output, None)
            .map_err(|fault| self.failed(fault))
    }

    fn fallback(&mut self) -> Result<bool, NetworkError> {
        self.socket
            .dns_tcp_fallback()
            .map_err(|fault| self.failed(fault))
    }
}
