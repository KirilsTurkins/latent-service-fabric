use super::{client_profile, heap, Client, Operation, Status};
use rustls::{self, CertificateError, Connection, Error, ServerConnection};
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpStream};
use std::sync::Arc;

#[path = "../../../../crates/latent-streams/src/tests/maximum_tls.rs"]
mod maximum_tls;

#[path = "../../../../crates/latent-streams/src/tls/driver.rs"]
mod driver;

#[path = "../../../../crates/latent-streams/src/tls/trust.rs"]
mod trust;

// Only the remote host is simulated. Every client byte crosses the protected
// file and a real loopback socket. Split records across readiness boundaries.
struct Link<'a> {
    socket: &'a mut Client,
    peer: &'a mut TcpStream,
    server: &'a mut Connection,
    remaining: usize,
    block_write: bool,
    block_read: bool,
    ended: bool,
}

impl Write for Link<'_> {
    fn write(&mut self, input: &[u8]) -> io::Result<usize> {
        self.block_write = !self.block_write;
        if !self.block_write {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        let input = &input[..input.len().min(257)];
        let sent = self.socket.call(Operation::Write, input, &mut []);
        if sent.status == Status::Pending {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        assert!(sent.status == Status::Complete && sent.may_have_applied && sent.count > 0);
        let count = sent.count as usize;
        heap::peer(|| {
            let mut data = [0; 257];
            self.peer.read_exact(&mut data[..count]).unwrap();
            assert_eq!(data[..count], input[..count]);
            let mut bytes = &data[..count];
            while !bytes.is_empty() {
                assert_ne!(self.server.read_tls(&mut bytes).unwrap(), 0);
                self.server.process_new_packets().unwrap();
            }
        });
        Ok(count)
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

impl Read for Link<'_> {
    fn read(&mut self, output: &mut [u8]) -> io::Result<usize> {
        self.block_read = !self.block_read;
        if !self.block_read {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        if self.remaining == 0 && !self.ended {
            if !self.server.wants_write() {
                return Err(io::ErrorKind::WouldBlock.into());
            }
            self.remaining = heap::peer(|| {
                let mut chunk = [0; 1024];
                let count = self.server.write_tls(&mut &mut chunk[..]).unwrap();
                assert_ne!(count, 0);
                self.peer.write_all(&chunk[..count]).unwrap();
                count
            });
        }
        assert_ne!(self.socket.wait(Operation::Ready).ready & 1, 0);
        let cap = output.len().min(193);
        let read = self.socket.call(Operation::Read, &[], &mut output[..cap]);
        if read.status == Status::Eof {
            assert!(self.ended && self.remaining == 0 && read.count == 0);
            return Ok(0);
        }
        assert!(read.status == Status::Complete && read.count > 0);
        let count = read.count as usize;
        self.remaining = self.remaining.checked_sub(count).unwrap();
        Ok(count)
    }
}

impl Link<'_> {
    fn drain(&mut self, client: &mut rustls::ClientConnection) {
        for _ in 0..128 {
            driver::flush(client, self).unwrap();
            if !client.wants_write() {
                return;
            }
        }
        panic!("client did not flush pending TLS records");
    }

    fn read_plaintext(
        &mut self,
        client: &mut rustls::ClientConnection,
        output: &mut [u8],
    ) -> io::Result<usize> {
        // A maximum peer record crosses 193-byte reads with an intervening
        // WouldBlock for each slice, plus record headers and authentication.
        for _ in 0..256 {
            if let Some(count) = client_profile::plaintext(client, output)? {
                return Ok(count);
            }
            driver::receive(client, self).unwrap();
            self.drain(client);
        }
        panic!("client did not settle TLS input");
    }
}

fn duplex_limit(link: &mut Link<'_>, client: &mut rustls::ClientConnection) {
    // Keep an unread peer record live while filling the original writer.
    // Distinct patterns detect duplicate, reordered and reflected data.
    const N: usize = 16 * 1024;
    let response: [u8; N] = std::array::from_fn(|i| (i % 251) as u8);
    let request: [u8; N] = std::array::from_fn(|i| (i % 239 + 1) as u8);
    let mut decoded = [0; N];
    heap::peer(|| link.server.writer().write_all(&response).unwrap());
    assert_eq!(link.read_plaintext(client, &mut decoded[..1]).unwrap(), 1);
    assert_eq!(driver::accept(client, &request).unwrap(), Some(N));
    driver::flush(client, link).unwrap();
    assert!(client.wants_write());
    assert_eq!(driver::accept(client, b"not-admitted").unwrap(), None);
    let mut offset = 1;
    while offset < N {
        let count = link.read_plaintext(client, &mut decoded[offset..]).unwrap();
        assert!(count > 0);
        offset += count;
    }
    assert_eq!(decoded, response);
    link.drain(client);
    link.server.reader().read_exact(&mut decoded).unwrap();
    assert_eq!(decoded, request);
    assert!(matches!(link.server.reader().read(&mut decoded),
        Err(error) if error.kind() == io::ErrorKind::WouldBlock));
}

fn setup(
    protocol: &'static rustls::SupportedProtocolVersion,
    mode: i32,
) -> (Connection, Vec<rustls::pki_types::CertificateDer<'static>>) {
    if matches!(mode, 6 | 7) {
        let maximum_tls::Identity { roots, chain, key } = maximum_tls::generate();
        assert_eq!(roots.iter().map(|cert| cert.len()).sum::<usize>(), 32_768);
        let mut policy = rustls::ServerConfig::builder_with_provider(Arc::new(
            rustls::crypto::ring::default_provider(),
        ))
        .with_protocol_versions(&[protocol])
        .unwrap()
        .with_no_client_auth()
        .with_single_cert_with_ocsp(chain, key, vec![0; 4088])
        .unwrap();
        policy.send_tls13_tickets = 0;
        return (
            Connection::Server(ServerConnection::new(Arc::new(policy)).unwrap()),
            roots,
        );
    }
    let subject = match mode {
        15 | 16 | 19 | 20 => super::dns::HOST,
        17 => "edge.sdk.test",
        _ => "stream.test",
    };
    let identity = rcgen::generate_simple_self_signed(vec![subject.into()]).unwrap();
    let cert = identity.cert.der().clone();
    let key = rustls::pki_types::PrivatePkcs8KeyDer::from(identity.signing_key.serialize_der());
    let mut policy = rustls::ServerConfig::builder_with_provider(Arc::new(
        rustls::crypto::ring::default_provider(),
    ))
    .with_protocol_versions(&[protocol])
    .unwrap()
    .with_no_client_auth()
    .with_single_cert(vec![cert.clone()], key.into())
    .unwrap();
    policy.send_tls13_tickets = 0;
    let server = Connection::Server(ServerConnection::new(Arc::new(policy)).unwrap());
    if mode == 5 {
        let mut params = rcgen::CertificateParams::new(vec!["other.test".into()]).unwrap();
        params.distinguished_name = rcgen::DistinguishedName::new();
        params
            .distinguished_name
            .push(rcgen::DnType::CommonName, "Unrelated Root");
        let other = params
            .self_signed(&rcgen::KeyPair::generate().unwrap())
            .unwrap();
        (server, vec![other.der().clone()])
    } else {
        (server, vec![cert])
    }
}

pub(super) fn consumes_eof(mode: i32) -> bool {
    matches!(mode, 8 | 9)
}

fn unclean_end(link: &mut Link<'_>, client: &mut rustls::ClientConnection, truncate: bool) -> bool {
    assert_eq!(link.remaining, 0);
    if truncate {
        link.remaining = heap::peer(|| {
            let mut record = Vec::new();
            link.server.writer().write_all(b"uncommitted").unwrap();
            while link.server.wants_write() {
                assert_ne!(link.server.write_tls(&mut record).unwrap(), 0);
            }
            assert!(record.len() > 11);
            let len = record.len() - 1;
            link.peer.write_all(&record[..len]).unwrap();
            len
        });
    }
    link.peer.shutdown(Shutdown::Write).unwrap();
    link.ended = true;
    matches!(link.read_plaintext(client, &mut [0; 32]),
        Err(error) if error.kind() == io::ErrorKind::UnexpectedEof)
}

// The peer has already consumed the complete operation. Keep the final byte of
// its encrypted response at the peer so a pending read cannot settle by itself.
fn cancel_reply(link: &mut Link<'_>, client: &mut rustls::ClientConnection) -> bool {
    link.remaining = heap::peer(|| {
        let mut wire = Vec::new();
        link.server.writer().write_all(b"accepted").unwrap();
        while link.server.wants_write() {
            assert_ne!(link.server.write_tls(&mut wire).unwrap(), 0);
        }
        assert!(wire.len() > 8);
        let partial = &wire[..wire.len() - 1];
        link.peer.write_all(partial).unwrap();
        partial.len()
    });
    for _ in 0..256 {
        driver::receive(client, link).unwrap();
        assert_eq!(
            client_profile::plaintext(client, &mut [0; 8]).unwrap(),
            None
        );
        if link.remaining == 0 {
            assert_eq!(
                link.socket.call(Operation::Read, &[], &mut [0; 8]).status,
                Status::Pending
            );
            link.socket.session.phase.begin_close();
            link.peer.shutdown(Shutdown::Write).unwrap();
            return !link.socket.session.phase.allows(Operation::Read)
                && !link.socket.session.phase.allows(Operation::Write);
        }
    }
    false
}

pub(super) fn exchange(socket: &mut Client, peer: &mut TcpStream, mode: i32) -> bool {
    peer.set_nodelay(true).unwrap();
    let protocol = if matches!(mode, 2 | 6 | 8 | 15 | 19) {
        &rustls::version::TLS12
    } else {
        &rustls::version::TLS13
    };
    let (mut server, certificates) = heap::peer(|| setup(protocol, mode));
    let files = heap::peer(|| {
        use std::os::unix::fs::OpenOptionsExt;
        certificates
            .into_iter()
            .enumerate()
            .map(|(index, cert)| {
                let path = std::path::PathBuf::from(format!("/lsf-roots/{mode}-{index}.der"));
                let mut file = std::fs::OpenOptions::new()
                    .create_new(true)
                    .write(true)
                    .mode(0o600)
                    .open(&path)
                    .unwrap();
                file.write_all(cert.as_ref()).unwrap();
                (path, trust::fingerprint(cert.as_ref()))
            })
            .collect::<Vec<_>>()
    });
    let config = heap::trust(|| {
        // A wrong pin must be refused before constructing the verifier.
        assert!(matches!(
            trust::load([(files[0].0.as_path(), "sha256:wrong")]),
            Err(trust::Failure::Integrity)
        ));
        let roots = trust::load(
            files
                .iter()
                .map(|(path, pin)| (path.as_path(), pin.as_str())),
        )
        .unwrap();
        client_profile::configure(roots).unwrap()
    });
    // The verifier retains its own anchors after every original file goes away.
    heap::peer(|| {
        for (path, _) in files {
            std::fs::remove_file(path).unwrap();
        }
    });
    let name = match mode {
        4 => "other.test",
        15..=17 | 19 | 20 => super::dns::HOST,
        _ => "stream.test",
    };
    let mut client = client_profile::connect(config, name.try_into().unwrap()).unwrap();
    let mut handshake = driver::Handshake::default();
    let mut link = Link {
        socket,
        peer,
        server: &mut server,
        remaining: 0,
        block_read: false,
        block_write: false,
        ended: false,
    };
    let mut complete = false;
    for _ in 0..1024 {
        match handshake.step(&mut client, &mut link) {
            Ok(driver::Progress::Complete) => {
                complete = true;
                break;
            }
            Ok(driver::Progress::Readable | driver::Progress::Writable) => continue,
            Err(driver::Failure::Protocol(failure)) => {
                return link.server.is_handshaking()
                    && matches!(
                        (mode, failure),
                        (
                            4 | 17,
                            Error::InvalidCertificate(
                                CertificateError::NotValidForName
                                    | CertificateError::NotValidForNameContext { .. }
                            )
                        ) | (
                            5,
                            Error::InvalidCertificate(CertificateError::UnknownIssuer)
                        )
                    );
            }
            Err(_) => return false,
        }
    }
    if !complete
        || matches!(mode, 4 | 5 | 17)
        || link.server.is_handshaking()
        || client.is_handshaking()
        || client.protocol_version() != Some(protocol.version)
    {
        return false;
    }
    if matches!(mode, 6 | 7) {
        duplex_limit(&mut link, &mut client);
    }
    let request = [0x73; 5000];
    let mut decoded = [0; 5000];
    assert_eq!(
        driver::accept(&mut client, &request).unwrap(),
        Some(request.len())
    );
    link.drain(&mut client);
    link.server.reader().read_exact(&mut decoded).unwrap();
    assert_eq!(decoded, request);
    if matches!(mode, 19 | 20) {
        return cancel_reply(&mut link, &mut client);
    }
    heap::peer(|| {
        link.server.writer().write_all(b"accepted").unwrap();
        if !consumes_eof(mode) {
            link.server.send_close_notify();
        }
    });
    assert_eq!(link.read_plaintext(&mut client, &mut decoded).unwrap(), 8);
    assert_eq!(&decoded[..8], b"accepted");
    if consumes_eof(mode) {
        return unclean_end(&mut link, &mut client, mode == 9);
    }
    assert_eq!(link.read_plaintext(&mut client, &mut decoded).unwrap(), 0);
    client.send_close_notify();
    link.drain(&mut client);
    link.server.reader().read(&mut decoded).unwrap() == 0
}
