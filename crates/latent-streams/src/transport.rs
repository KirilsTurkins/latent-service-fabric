//! One physical TCP/TLS owner. Locks never span an external readiness await.
mod nonblocking;

use crate::tls::driver::{self, Failure, Handshake, Progress};
use crate::{error, StreamError, StreamErrorCode};
use std::{
    io::{self, Read, Write},
    sync::{Arc, Mutex},
    time::Instant,
};
use tokio::{io::Interest, net::TcpStream};

pub(crate) struct Transport {
    wire: Wire,
    tls: Option<Mutex<TlsState>>,
    _tls_configuration: Option<crate::tls::InstalledTlsOwner>,
}

pub(crate) struct Readiness {
    readable: bool,
    writable: bool,
    read_closed: bool,
    write_closed: bool,
}
impl Readiness {
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    fn from_protected(bits: u32) -> Self {
        Self {
            readable: bits & 1 != 0,
            writable: bits & 2 != 0,
            read_closed: bits & 4 != 0,
            write_closed: bits & 8 != 0,
        }
    }
    pub fn is_readable(&self) -> bool {
        self.readable
    }
    pub fn is_writable(&self) -> bool {
        self.writable
    }
    pub fn is_read_closed(&self) -> bool {
        self.read_closed
    }
    pub fn is_write_closed(&self) -> bool {
        self.write_closed
    }
}
enum Wire {
    Tcp(Arc<TcpStream>),
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    Protected(Arc<crate::kernel::native::StreamSocket>),
}
impl Wire {
    fn read(&self, bytes: &mut [u8], deadline: Instant) -> Result<Option<usize>, StreamError> {
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        match self {
            Self::Tcp(tcp) => match tcp.try_read(bytes) {
                Ok(count) => Ok(Some(count)),
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => Ok(None),
                Err(_) => Err(error(StreamErrorCode::IoFailed)),
            },
            #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
            Self::Protected(socket) => socket.try_read(bytes, Some(deadline)),
        }
    }
    fn write(&self, bytes: &[u8], deadline: Instant) -> Result<Option<usize>, StreamError> {
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        match self {
            Self::Tcp(tcp) => match tcp.try_write(bytes) {
                Ok(count) => Ok(Some(count)),
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => Ok(None),
                Err(_) => Err(error(StreamErrorCode::IoFailed)),
            },
            #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
            Self::Protected(socket) => socket.try_write(bytes, Some(deadline)),
        }
    }
    fn io_result(
        &self,
        result: Result<Option<usize>, StreamError>,
        original: &mut Option<StreamError>,
    ) -> io::Result<usize> {
        match result {
            Ok(Some(count)) => Ok(count),
            Ok(None) => Err(io::ErrorKind::WouldBlock.into()),
            Err(fault) => {
                // Private stack carrier: rustls still sees the SAME std::io
                // error, but actual protected uncertainty must not disappear.
                // Historical host TCP errors retain their original translation.
                let _ = (&original, &fault);
                #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
                if matches!(self, Self::Protected(_)) && original.is_none() {
                    *original = Some(fault);
                }
                Err(io::ErrorKind::Other.into())
            }
        }
    }
    fn try_read(
        &self,
        bytes: &mut [u8],
        deadline: Instant,
        original: &mut Option<StreamError>,
    ) -> io::Result<usize> {
        self.io_result(self.read(bytes, deadline), original)
    }
    fn try_write(
        &self,
        bytes: &[u8],
        deadline: Instant,
        original: &mut Option<StreamError>,
    ) -> io::Result<usize> {
        self.io_result(self.write(bytes, deadline), original)
    }
}

struct TlsState {
    connection: rustls::ClientConnection,
    handshake: Handshake,
    #[cfg(test)]
    hold_test_flush: bool,
}
struct SocketIo<'a> {
    tcp: &'a Wire,
    deadline: Instant,
    original: &'a mut Option<StreamError>,
}
impl Read for SocketIo<'_> {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        self.tcp.try_read(bytes, self.deadline, self.original)
    }
}
impl Write for SocketIo<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.tcp.try_write(bytes, self.deadline, self.original)
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn failure() -> StreamError {
    error(StreamErrorCode::TlsFailed)
}
fn reject_original_fault(
    original: Option<StreamError>,
    fallback: StreamError,
) -> Result<(), StreamError> {
    if original.is_some() {
        Err(original_failure(original, fallback))
    } else {
        Ok(())
    }
}
fn original_failure(original: Option<StreamError>, fallback: StreamError) -> StreamError {
    original.map_or(fallback, |mut native| {
        // Native prefix is encrypted wire bytes. Preserve uncertainty/code,
        // never misreport those units as accepted application plaintext.
        native.may_have_applied |= native.accepted_prefix_bytes != 0;
        native.accepted_prefix_bytes = 0;
        native
    })
}
impl Transport {
    pub fn tcp(tcp: TcpStream) -> Self {
        Self {
            wire: Wire::Tcp(Arc::new(tcp)),
            tls: None,
            _tls_configuration: None,
        }
    }
    pub fn tls(
        tcp: TcpStream,
        config: crate::tls::InstalledTlsOwner,
        name: String,
    ) -> Result<Self, StreamError> {
        let name = rustls::pki_types::ServerName::try_from(name).map_err(|_| failure())?;
        let connection =
            crate::tls::connect(Arc::clone(&config.config), name).map_err(|_| failure())?;
        Ok(Self {
            wire: Wire::Tcp(Arc::new(tcp)),
            tls: Some(Mutex::new(TlsState {
                connection,
                handshake: Handshake::default(),
                #[cfg(test)]
                hold_test_flush: false,
            })),
            _tls_configuration: Some(config),
        })
    }
    #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
    pub fn protected(
        socket: Arc<crate::kernel::native::StreamSocket>,
        config: Option<crate::tls::InstalledTlsOwner>,
        name: String,
    ) -> Result<Self, StreamError> {
        let tls = match &config {
            Some(config) => {
                let name = rustls::pki_types::ServerName::try_from(name).map_err(|_| failure())?;
                let connection =
                    crate::tls::connect(Arc::clone(&config.config), name).map_err(|_| failure())?;
                Some(Mutex::new(TlsState {
                    connection,
                    handshake: Handshake::default(),
                    #[cfg(test)]
                    hold_test_flush: false,
                }))
            }
            None => None,
        };
        Ok(Self {
            wire: Wire::Protected(socket),
            tls,
            _tls_configuration: config,
        })
    }
    pub async fn ready(&self, interest: Interest) -> io::Result<Readiness> {
        match &self.wire {
            Wire::Tcp(tcp) => {
                let ready = tcp.ready(interest).await?;
                Ok(Readiness {
                    readable: ready.is_readable(),
                    writable: ready.is_writable(),
                    read_closed: ready.is_read_closed(),
                    write_closed: ready.is_write_closed(),
                })
            }
            #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
            Wire::Protected(socket) => socket.ready(interest).await.map(Readiness::from_protected),
        }
    }
    /// Sample the admitted TCP descriptor without reading or writing. For TLS,
    /// the caller checks already decrypted bytes and close-notify first.
    #[cfg(target_os = "linux")]
    pub fn ready_now(&self, interest: Interest) -> Result<Option<Readiness>, StreamError> {
        use rustix::event::{poll, PollFd, PollFlags, Timespec};
        let tcp = match &self.wire {
            Wire::Tcp(tcp) => tcp,
            #[cfg(any(test, feature = "development-outbound"))]
            Wire::Protected(socket) => {
                return socket
                    .ready_now(interest)
                    .map(|row| row.map(Readiness::from_protected))
            }
        };
        let mut events = PollFlags::empty();
        if interest.is_readable() {
            events |= PollFlags::IN | PollFlags::RDHUP;
        }
        if interest.is_writable() {
            events |= PollFlags::OUT;
        }
        let mut fds = [PollFd::new(tcp.as_ref(), events)];
        let immediate = Timespec {
            tv_sec: 0,
            tv_nsec: 0,
        };
        let count =
            poll(&mut fds, Some(&immediate)).map_err(|_| error(StreamErrorCode::IoFailed))?;
        if count == 0 {
            return Ok(None);
        }
        let observed = fds[0].revents();
        if observed.intersects(PollFlags::ERR | PollFlags::NVAL) {
            return Err(error(StreamErrorCode::IoFailed));
        }
        if !observed.intersects(PollFlags::IN | PollFlags::OUT | PollFlags::RDHUP | PollFlags::HUP)
        {
            return Err(error(StreamErrorCode::IoFailed));
        }
        Ok(Some(Readiness {
            readable: observed.contains(PollFlags::IN),
            writable: observed.contains(PollFlags::OUT),
            read_closed: observed.intersects(PollFlags::RDHUP | PollFlags::HUP),
            write_closed: observed.contains(PollFlags::HUP),
        }))
    }

    #[cfg(not(target_os = "linux"))]
    pub fn ready_now(&self, _interest: Interest) -> Result<Option<Readiness>, StreamError> {
        Err(error(StreamErrorCode::Unsupported))
    }

    pub async fn readable(&self) -> io::Result<()> {
        self.ready(Interest::READABLE).await.map(|_| ())
    }
    pub async fn writable(&self) -> io::Result<()> {
        self.ready(Interest::WRITABLE).await.map(|_| ())
    }
    pub fn shutdown_send(&self, deadline: Instant) -> Result<Option<()>, StreamError> {
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        match &self.wire {
            Wire::Tcp(tcp) => socket2::SockRef::from(tcp.as_ref())
                .shutdown(std::net::Shutdown::Write)
                .map(|()| Some(()))
                .map_err(|_| error(StreamErrorCode::IoFailed)),
            #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
            Wire::Protected(socket) => socket.shutdown_send(deadline),
        }
    }
    pub fn protected_owner(&self) -> bool {
        match &self.wire {
            Wire::Tcp(_) => false,
            #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
            Wire::Protected(_) => true,
        }
    }
    pub fn protected_retired(&self) -> bool {
        match &self.wire {
            Wire::Tcp(_) => false,
            #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
            Wire::Protected(socket) => socket.physically_retired(),
        }
    }
    pub fn retire_step(&self) -> bool {
        match &self.wire {
            Wire::Tcp(_) => true, // Historical host Drop only, NOT kernel final-free proof.
            #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
            Wire::Protected(socket) => socket.retire_step(),
        }
    }
    pub fn maintenance(&self) {
        #[cfg(all(target_os = "linux", any(test, feature = "development-outbound")))]
        if let Wire::Protected(socket) = &self.wire {
            socket.maintenance();
        }
    }
    #[cfg(test)]
    pub fn host_tcp(&self) -> Option<&Arc<TcpStream>> {
        match &self.wire {
            Wire::Tcp(tcp) => Some(tcp),
            #[cfg(target_os = "linux")]
            Wire::Protected(_) => None,
        }
    }
    pub fn host_tls(&self) -> bool {
        self.tls.is_some()
    }

    #[cfg(test)]
    pub fn test_hold_tls_flush(&self) {
        let mut state = self.tls.as_ref().expect("TLS transport").lock().unwrap();
        assert!(!state.connection.wants_write());
        state.hold_test_flush = true;
    }

    // Flush only already accepted ciphertext. WouldBlock yields to this same
    // original socket; it never restarts a plaintext write or handshake.
    fn flush(
        connection: &mut rustls::ClientConnection,
        tcp: &Wire,
        deadline: Instant,
    ) -> Result<(), StreamError> {
        let mut original = None;
        let result = driver::flush(
            connection,
            &mut SocketIo {
                deadline,
                tcp,
                original: &mut original,
            },
        );
        let fallback = error(StreamErrorCode::IoFailed);
        reject_original_fault(original, fallback)?;
        result.map_err(|_| fallback)
    }

    pub fn handshake_step(&self, deadline: Instant) -> Result<Option<Interest>, StreamError> {
        let Some(tls) = &self.tls else {
            return Ok(None);
        };
        let mut state = tls.lock().map_err(|_| failure())?;
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        let TlsState {
            connection,
            handshake,
            ..
        } = &mut *state;
        let mut original = None;
        let result = handshake.step(
            connection,
            &mut SocketIo {
                deadline,
                tcp: &self.wire,
                original: &mut original,
            },
        );
        reject_original_fault(original, failure())?;
        match result {
            Ok(Progress::Writable) => Ok(Some(Interest::WRITABLE)),
            Ok(Progress::Readable) => Ok(Some(Interest::READABLE)),
            Ok(Progress::Complete) => Ok(None),
            Err(Failure::Exhausted) => Err(error(StreamErrorCode::Exhausted)),
            Err(Failure::Protocol(_cause)) => Err(failure()),
            Err(Failure::Io) => Err(failure()),
        }
    }

    pub fn try_read(
        &self,
        output: &mut [u8],
        deadline: Instant,
    ) -> Result<Option<usize>, StreamError> {
        let Some(tls) = &self.tls else {
            return self.wire.read(output, deadline);
        };
        let mut state = tls.lock().map_err(|_| failure())?;
        let connection = &mut state.connection;
        // Plaintext can already be buffered, so the wire may never see
        // this deadline. Do not consume a byte after waiting for the lock.
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        if let Some(count) = crate::tls::plaintext(connection, output).map_err(|_| failure())? {
            return Ok(Some(count));
        }
        let mut original = None;
        let read = driver::receive(
            connection,
            &mut SocketIo {
                deadline,
                tcp: &self.wire,
                original: &mut original,
            },
        );
        reject_original_fault(original, failure())?;
        if read.map_err(|_| failure())?.is_none() {
            return Ok(None);
        }
        Self::flush(connection, &self.wire, deadline)?;
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        crate::tls::plaintext(connection, output).map_err(|_| failure())
    }

    pub fn try_write(&self, input: &[u8], deadline: Instant) -> Result<Option<usize>, StreamError> {
        let Some(tls) = &self.tls else {
            return self.wire.write(input, deadline);
        };
        let mut state = tls.lock().map_err(|_| failure())?;
        #[cfg(test)]
        let hold_test_flush = state.hold_test_flush;
        let connection = &mut state.connection;
        Self::flush(connection, &self.wire, deadline)?;
        // A previous record can have exhausted this call's deadline.
        // Accepting fresh plaintext would create another physical owner.
        if Instant::now() >= deadline {
            return Err(error(StreamErrorCode::Timeout));
        }
        let Some(count) = driver::accept(connection, input).map_err(|_| failure())? else {
            return Ok(None);
        };
        #[cfg(test)]
        if hold_test_flush {
            // Keep the real rustls ciphertext on this same original transport;
            // this is a synthetic wire stall, not observed kernel backpressure.
            assert!(connection.wants_write());
            return Ok(Some(count));
        }
        // Retain this accepted plaintext prefix even if ciphertext dispatch
        // subsequently fails. Returning acceptance is not remote completion.
        if let Err(mut error) = Self::flush(connection, &self.wire, deadline) {
            error.accepted_prefix_bytes = u32::try_from(count).expect("bounded input");
            return Err(error.uncertain(true));
        }
        Ok(Some(count))
    }

    pub fn flush_pending(&self, deadline: Instant) -> Result<bool, StreamError> {
        let Some(tls) = &self.tls else {
            return Ok(true);
        };
        let mut state = tls.lock().map_err(|_| failure())?;
        #[cfg(test)]
        if state.hold_test_flush {
            return Ok(!state.connection.wants_write());
        }
        Self::flush(&mut state.connection, &self.wire, deadline)?;
        Ok(!state.connection.wants_write())
    }

    pub fn buffered_readable(&self) -> Result<bool, StreamError> {
        let Some(tls) = &self.tls else {
            return Ok(false);
        };
        let mut state = tls.lock().map_err(|_| failure())?;
        match state.connection.reader().into_first_chunk() {
            // The reader borrows its first plaintext chunk. An empty slice is clean EOF.
            Ok(_) => Ok(true),
            Err(error) if error.kind() == io::ErrorKind::WouldBlock => Ok(false),
            // Wake the reader to report a known truncated TLS stream.
            Err(error) if error.kind() == io::ErrorKind::UnexpectedEof => Ok(true),
            Err(_) => Err(failure()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{original_failure, reject_original_fault, SocketIo, Wire};

    #[test]
    fn private_wire_fault_keeps_uncertainty_without_ciphertext_as_plaintext_prefix() {
        let fallback = crate::error(crate::StreamErrorCode::TlsFailed);
        let mut native = crate::error(crate::StreamErrorCode::IoFailed);
        native.accepted_prefix_bytes = 7; // Actual raw wire units, not plaintext.
        let projected = original_failure(Some(native), fallback);
        assert_eq!(projected.code, native.code);
        assert!(projected.may_have_applied);
        assert_eq!(projected.accepted_prefix_bytes, 0);
        let unknown = crate::error(crate::StreamErrorCode::Uncertain).uncertain(true);
        assert_eq!(original_failure(Some(unknown), fallback), unknown);
        assert_eq!(original_failure(None, fallback), fallback); // Historical host path.
                                                                // Even if the std::io consumer reports progress after observing a
                                                                // private native failure, that call must refuse before matching Ok.
        let masked: std::io::Result<usize> = Ok(7);
        assert!(reject_original_fault(Some(native), fallback)
            .map(|()| masked)
            .is_err());
        assert!(reject_original_fault(None, fallback).is_ok());
    }
    use std::io::Read;
    use tokio::{io::AsyncWriteExt, net::TcpListener};

    #[tokio::test]
    async fn expired_dispatch_leaves_queued_input_and_send_direction_intact() {
        use crate::StreamErrorCode;
        use std::time::{Duration, Instant};
        use tokio::io::AsyncReadExt;

        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let (client, (mut peer, _)) = tokio::try_join!(
            tokio::net::TcpStream::connect(listener.local_addr().unwrap()),
            listener.accept()
        )
        .unwrap();
        peer.write_all(b"Q").await.unwrap();
        assert_eq!(client.peek(&mut [0]).await.unwrap(), 1);
        let transport = super::Transport::tcp(client);
        let expired = Instant::now();
        let mut byte = [0];
        #[cfg(target_os = "linux")]
        {
            use latent_capabilities::broker::network::nonblocking::{Events, Interest};

            assert_eq!(
                transport.read_now(&mut byte, expired).unwrap_err().code,
                StreamErrorCode::Timeout
            );
            assert_eq!(
                transport.write_now(b"X", expired).unwrap_err().code,
                StreamErrorCode::Timeout
            );
            assert_eq!(
                transport
                    .poll_now(Interest::default(), expired)
                    .unwrap_err()
                    .code,
                StreamErrorCode::Timeout
            );
            let deadline = Instant::now() + Duration::from_secs(5);
            for mask in 0..8 {
                let interest = Interest {
                    readable: mask & 1 != 0,
                    writable: mask & 2 != 0,
                    priority: mask & 4 != 0,
                };
                assert_eq!(
                    transport.poll_now(interest, deadline).unwrap(),
                    Events {
                        readable: interest.readable,
                        writable: interest.writable,
                        ..Events::default()
                    }
                );
            }
        }
        assert_eq!(
            transport.try_read(&mut byte, expired).unwrap_err().code,
            StreamErrorCode::Timeout
        );
        assert_eq!(byte, [0]);
        let failed = transport.try_write(b"X", expired).unwrap_err();
        assert_eq!(failed.code, StreamErrorCode::Timeout);
        assert!(!failed.may_have_applied);
        assert_eq!(
            transport.shutdown_send(expired).unwrap_err().code,
            StreamErrorCode::Timeout
        );
        let future = Instant::now() + Duration::from_secs(5);
        assert_eq!(transport.try_read(&mut byte, future).unwrap(), Some(1));
        assert_eq!(byte, *b"Q");
        transport.writable().await.unwrap();
        assert_eq!(transport.try_write(b"R", future).unwrap(), Some(1));
        assert_eq!(transport.shutdown_send(future).unwrap(), Some(()));
        peer.read_exact(&mut byte).await.unwrap();
        assert_eq!(byte, *b"R");
        assert_eq!(peer.read(&mut byte).await.unwrap(), 0);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn protected_sample_keeps_peer_fin_separate_from_writable() {
        let half_closed = super::Readiness::from_protected(7);
        assert!(half_closed.is_readable() && half_closed.is_read_closed());
        assert!(half_closed.is_writable() && !half_closed.is_write_closed());
        let write_only = super::Readiness::from_protected(2);
        assert!(!write_only.is_readable() && write_only.is_writable());
        assert!(!write_only.is_read_closed() && !write_only.is_write_closed());
    }

    #[cfg(target_os = "linux")]
    #[tokio::test]
    async fn immediate_readiness_observes_peer_half_close_with_write_side_available() {
        use tokio::io::{AsyncReadExt, Interest};

        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let (client, (mut peer, _)) = tokio::try_join!(
            tokio::net::TcpStream::connect(listener.local_addr().unwrap()),
            listener.accept()
        )
        .unwrap();
        peer.shutdown().await.unwrap();
        // Wait for the peer FIN to arrive before taking the zero-time sample.
        assert_eq!(client.peek(&mut [0]).await.unwrap(), 0);
        let transport = super::Transport::tcp(client);
        let ready = transport.ready_now(Interest::READABLE).unwrap().unwrap();
        assert!(ready.is_read_closed());
        assert!(!ready.is_write_closed());

        transport.ready(Interest::WRITABLE).await.unwrap();
        assert_eq!(
            transport
                .wire
                .write(
                    b"R",
                    std::time::Instant::now() + std::time::Duration::from_secs(5)
                )
                .unwrap(),
            Some(1)
        );
        let mut reply = [0];
        peer.read_exact(&mut reply).await.unwrap();
        assert_eq!(reply, *b"R");
    }

    #[tokio::test]
    async fn repeated_handshake_reads_share_one_original_encrypted_input_ceiling() {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let (client, (mut peer, _)) = tokio::try_join!(
            tokio::net::TcpStream::connect(listener.local_addr().unwrap()),
            listener.accept()
        )
        .unwrap();
        peer.write_all(b"ABCDEFGH").await.unwrap();
        client.readable().await.unwrap();
        let wire = Wire::Tcp(std::sync::Arc::new(client));
        let mut original = None;
        let mut limited = SocketIo {
            deadline: std::time::Instant::now() + std::time::Duration::from_secs(5),
            tcp: &wire,
            original: &mut original,
        }
        .take(4);
        let mut first = [0; 2];
        assert_eq!(limited.read(&mut first).unwrap(), 2);
        assert_eq!(&first, b"AB");
        let mut second = [0; 4];
        assert_eq!(limited.read(&mut second).unwrap(), 2);
        assert_eq!(&second[..2], b"CD");
        assert_eq!(limited.limit(), 0);
        assert_eq!(limited.read(&mut second).unwrap(), 0);
        assert_eq!(
            wire.try_read(
                &mut second,
                std::time::Instant::now() + std::time::Duration::from_secs(5),
                &mut None
            )
            .unwrap(),
            4
        );
        assert_eq!(&second, b"EFGH");
    }
}
