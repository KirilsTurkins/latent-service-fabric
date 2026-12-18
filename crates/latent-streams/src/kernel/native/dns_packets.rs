//! Bounded DNS framing for an already admitted socket. The socket owner
//! provides progress notifications, cancellation, and final retirement.
use latent_network::{
    dns::{decode, PacketExchange},
    NetworkError,
};
use std::{
    future::{poll_fn, Future},
    net::SocketAddr,
    task::Poll,
};

pub(crate) trait DnsIo: Send {
    fn connect(
        &mut self,
        server: SocketAddr,
    ) -> impl Future<Output = Result<(), NetworkError>> + Send;
    fn try_write(&mut self, input: &[u8]) -> Result<Option<usize>, NetworkError>;
    fn try_read(&mut self, output: &mut [u8]) -> Result<Option<usize>, NetworkError>;
    fn fallback(&mut self) -> Result<bool, NetworkError>;
}

pub(crate) struct Framed<S> {
    pub(crate) io: S,
    server: SocketAddr,
    tcp: bool,
}

impl<S: DnsIo> Framed<S> {
    pub(crate) fn bind(io: S, server: SocketAddr) -> Self {
        Self {
            io,
            server,
            tcp: false,
        }
    }

    async fn send(&mut self, bytes: &[u8], datagram: bool) -> Result<(), NetworkError> {
        let mut accepted = 0;
        while accepted < bytes.len() {
            let count = poll_fn(|_| match self.io.try_write(&bytes[accepted..]) {
                Ok(Some(n)) => Poll::Ready(Ok(n)),
                Ok(None) => Poll::Pending,
                Err(fault) => Poll::Ready(Err(fault)),
            })
            .await?;
            if count == 0 || count > bytes.len() - accepted || (datagram && count != bytes.len()) {
                return Err(NetworkError::DnsFailed);
            }
            // TCP resumes only the confirmed original suffix. An uncertain
            // native result is Err above, never a replay of its prefix.
            accepted += count;
        }
        Ok(())
    }
    async fn receive(&mut self, output: &mut [u8]) -> Result<usize, NetworkError> {
        poll_fn(|_| match self.io.try_read(output) {
            Ok(Some(n)) if n <= output.len() => Poll::Ready(Ok(n)),
            Ok(Some(_)) => Poll::Ready(Err(NetworkError::DnsFailed)),
            Ok(None) => Poll::Pending,
            Err(fault) => Poll::Ready(Err(fault)),
        })
        .await
    }
    async fn exact(&mut self, output: &mut [u8]) -> Result<(), NetworkError> {
        let mut filled = 0;
        while filled < output.len() {
            let count = self.receive(&mut output[filled..]).await?;
            if count == 0 {
                return Err(NetworkError::DnsFailed);
            }
            filled += count;
        }
        Ok(())
    }
    async fn tcp_packet(&mut self, packet: &[u8]) -> Result<Vec<u8>, NetworkError> {
        self.io.connect(self.server).await?;
        self.send(&(packet.len() as u16).to_be_bytes(), false)
            .await?;
        self.send(packet, false).await?;
        let mut prefix = [0; 2];
        self.exact(&mut prefix).await?;
        let count = usize::from(u16::from_be_bytes(prefix));
        if !(12..=4096).contains(&count) {
            return Err(NetworkError::DnsFailed);
        }
        let mut bytes = vec![0; count];
        self.exact(&mut bytes).await?;
        Ok(bytes)
    }
}
impl<S: DnsIo> PacketExchange for Framed<S> {
    async fn exchange<'a>(
        &'a mut self,
        server: SocketAddr,
        packet: &'a [u8],
        _allocated: &'a mut (dyn FnMut() + Send),
    ) -> Result<Vec<u8>, NetworkError> {
        if server != self.server || !(12..=512).contains(&packet.len()) {
            return Err(NetworkError::DnsFailed);
        }
        if self.tcp {
            return self.tcp_packet(packet).await;
        }
        self.io.connect(self.server).await?;
        self.send(packet, true).await?;
        // One extra byte detects an oversized datagram without accepting a
        // silently truncated DNS reply as the original bounded message.
        let mut bytes = vec![0; 4097];
        let count = self.receive(&mut bytes).await?;
        bytes.truncate(count);
        decode::preflight(&bytes)?;
        if bytes[..2] != packet[..2] || bytes[2] & 0xf8 != 0x80 {
            return Err(NetworkError::DnsFailed);
        }
        if bytes[2] & 2 == 0 {
            return Ok(bytes);
        }
        drop(bytes); // Same funded scratch, no simultaneous response buffers.
        poll_fn(|_| match self.io.fallback() {
            Ok(true) => Poll::Ready(Ok(())),
            Ok(false) => Poll::Pending,
            Err(fault) => Poll::Ready(Err(fault)),
        })
        .await?;
        self.tcp = true;
        self.tcp_packet(packet).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::task::{Context, Waker};

    #[derive(Default)]
    struct Probe {
        tcp: bool,
        truncated: bool,
        writes: Vec<u8>,
        response: Vec<u8>,
        fail_after: Option<usize>,
    }

    impl DnsIo for Probe {
        async fn connect(&mut self, _: SocketAddr) -> Result<(), NetworkError> {
            Ok(())
        }

        fn try_write(&mut self, bytes: &[u8]) -> Result<Option<usize>, NetworkError> {
            if !self.tcp {
                self.truncated = true;
                return Ok(Some(bytes.len()));
            }
            if self.fail_after == Some(self.writes.len()) {
                return Err(NetworkError::Closed);
            }
            self.writes.push(bytes[0]);
            Ok(Some(1))
        }

        fn try_read(&mut self, output: &mut [u8]) -> Result<Option<usize>, NetworkError> {
            if self.truncated {
                self.truncated = false;
                output[..12].copy_from_slice(&[0, 1, 0x82, 0, 0, 1, 0, 0, 0, 0, 0, 0]);
                return Ok(Some(12));
            }
            let count = usize::from(!self.response.is_empty());
            if count > 0 {
                output[0] = self.response.remove(0);
            }
            Ok(Some(count))
        }

        fn fallback(&mut self) -> Result<bool, NetworkError> {
            assert!(!self.tcp);
            self.tcp = true;
            Ok(true)
        }
    }

    const QUERY: [u8; 12] = [0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0];

    fn query(wire: &mut Framed<Probe>) -> Result<Vec<u8>, NetworkError> {
        let server = wire.server;
        let mut witness = || {};
        let mut task = std::pin::pin!(wire.exchange(server, &QUERY, &mut witness));
        match task.as_mut().poll(&mut Context::from_waker(Waker::noop())) {
            Poll::Ready(value) => value,
            Poll::Pending => panic!("synchronous test peer unexpectedly pending"),
        }
    }

    #[test]
    fn fragmented_tcp_reuses_one_fallback_and_never_resends_a_confirmed_prefix() {
        let mut wire = Framed::bind(Probe::default(), "127.0.0.1:53".parse().unwrap());
        let frame = [&[0, 12][..], &QUERY].concat();
        wire.io.response.clone_from(&frame);
        assert_eq!(query(&mut wire).unwrap(), QUERY);
        assert_eq!(wire.io.writes, frame);
        wire.io.fail_after = Some(frame.len() + 5);
        assert_eq!(query(&mut wire), Err(NetworkError::Closed));
        assert_eq!(&wire.io.writes[frame.len()..], &frame[..5]);
    }

    #[test]
    fn short_or_oversized_tcp_reply_is_never_an_answer() {
        for reply in [vec![0], vec![0, 12, 1], vec![16, 1]] {
            let mut wire = Framed::bind(Probe::default(), "127.0.0.1:53".parse().unwrap());
            wire.io.response = reply;
            assert_eq!(query(&mut wire), Err(NetworkError::DnsFailed));
        }
    }
}
