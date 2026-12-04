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
    pub(crate) fn poll_now(
        &self,
        interest: latent_capabilities::broker::network::nonblocking::Interest,
    ) -> Result<latent_capabilities::broker::network::nonblocking::Events, StreamError> {
        use latent_capabilities::broker::network::nonblocking::Events;
        use rustix::event::{poll, PollFd, PollFlags, Timespec};

        let mut flags = PollFlags::empty();
        if interest.readable {
            flags |= PollFlags::IN;
        }
        if interest.writable {
            flags |= PollFlags::OUT;
        }
        if interest.priority {
            flags |= PollFlags::PRI;
        }
        let mut sockets = [PollFd::new(self.plain_tcp()?, flags)];
        poll(
            &mut sockets,
            Some(&Timespec {
                tv_sec: 0,
                tv_nsec: 0,
            }),
        )
        .map_err(|_| error(StreamErrorCode::IoFailed))?;
        let actual = sockets[0].revents();
        if actual.contains(PollFlags::NVAL) {
            return Err(error(StreamErrorCode::IoFailed));
        }
        Ok(Events {
            readable: actual.contains(PollFlags::IN),
            writable: actual.contains(PollFlags::OUT),
            priority: actual.contains(PollFlags::PRI),
            hangup: actual.contains(PollFlags::HUP),
            error: actual.contains(PollFlags::ERR),
            connect_complete: false,
        })
    }

    #[cfg(not(target_os = "linux"))]
    pub(crate) fn poll_now(
        &self,
        _interest: latent_capabilities::broker::network::nonblocking::Interest,
    ) -> Result<latent_capabilities::broker::network::nonblocking::Events, StreamError> {
        Err(error(StreamErrorCode::Unsupported))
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
