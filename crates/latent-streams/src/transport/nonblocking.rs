//! Immediate operations use the admitted descriptor directly. Tokio's cached
//! readiness is a hint and cannot establish that the kernel returned EAGAIN.
use super::Transport;
use crate::{error, StreamError, StreamErrorCode};

impl Transport {
    pub(crate) fn require_immediate_tcp(&self) -> Result<(), StreamError> {
        if cfg!(target_os = "linux") && !self.host_tls() && !self.protected_owner() {
            Ok(())
        } else {
            Err(error(StreamErrorCode::Unsupported))
        }
    }

    #[cfg(target_os = "linux")]
    fn plain_tcp(&self) -> Result<&tokio::net::TcpStream, StreamError> {
        self.require_immediate_tcp()?;
        match &self.wire {
            super::Wire::Tcp(tcp) => Ok(tcp),
            #[cfg(any(test, feature = "development-outbound"))]
            super::Wire::Protected(_) => Err(error(StreamErrorCode::Unsupported)),
        }
    }

    #[cfg(target_os = "linux")]
    pub(crate) fn read_now(&self, bytes: &mut [u8]) -> Result<Option<usize>, StreamError> {
        let result = rustix::net::recv(self.plain_tcp()?, bytes, rustix::net::RecvFlags::DONTWAIT);
        immediate(result.map(|(count, _)| count))
    }

    #[cfg(target_os = "linux")]
    pub(crate) fn write_now(&self, bytes: &[u8]) -> Result<Option<usize>, StreamError> {
        use rustix::net::SendFlags;
        immediate(rustix::net::send(
            self.plain_tcp()?,
            bytes,
            SendFlags::DONTWAIT | SendFlags::NOSIGNAL,
        ))
    }

    #[cfg(not(target_os = "linux"))]
    pub(crate) fn read_now(&self, _bytes: &mut [u8]) -> Result<Option<usize>, StreamError> {
        Err(error(StreamErrorCode::Unsupported))
    }

    #[cfg(not(target_os = "linux"))]
    pub(crate) fn write_now(&self, _bytes: &[u8]) -> Result<Option<usize>, StreamError> {
        Err(error(StreamErrorCode::Unsupported))
    }
}

#[cfg(target_os = "linux")]
fn immediate(result: rustix::io::Result<usize>) -> Result<Option<usize>, StreamError> {
    match result {
        Ok(count) => Ok(Some(count)),
        Err(rustix::io::Errno::AGAIN) => Ok(None),
        Err(_) => Err(error(StreamErrorCode::IoFailed)),
    }
}
