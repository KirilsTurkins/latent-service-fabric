use super::{client_profile, heap, Client, Operation, Status};
use rustls::{self, CertificateError, Connection, Error, ServerConnection};
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpStream};
use std::sync::Arc;

#[path = "../../../../crates/latent-streams/src/tests/maximum_tls.rs"]
mod maximum_tls;

fn deliver(target: &mut Connection, mut wire: &[u8]) -> Result<(), Error> {
    while !wire.is_empty() {
        assert_ne!(target.read_tls(&mut wire).unwrap(), 0);
        target.process_new_packets()?;
    }
    Ok(())
}

fn flight(
    from: &mut Connection,
    to: &mut Connection,
    socket: &mut Client,
    peer: &mut TcpStream,
) -> Result<(), Error> {
    let mut wire = Vec::new();
    while from.wants_write() {
        let count = if matches!(from, Connection::Server(_)) {
            heap::peer(|| from.write_tls(&mut wire).unwrap())
        } else {
            from.write_tls(&mut wire).unwrap()
        };
        assert_ne!(count, 0);
        let bound = if matches!(from, Connection::Server(_)) && from.is_handshaking() {
            32_768
        } else {
            16_384
        };
        assert!(wire.len() <= bound);
    }
    let mut received = vec![0; wire.len()];
    if matches!(from, Connection::Client(_)) {
        let mut sent = 0;
        while sent < wire.len() {
            let response = socket.call(Operation::Write, &wire[sent..], &mut []);
            assert!(
                response.status == Status::Complete
                    && response.may_have_applied
                    && response.count > 0
            );
            sent += response.count as usize;
        }
        peer.read_exact(&mut received).unwrap();
    } else {
        for (src, dst) in wire.chunks(1024).zip(received.chunks_mut(1024)) {
            peer.write_all(src).unwrap();
            let mut offset = 0;
            while offset < dst.len() {
                assert_ne!(socket.wait(Operation::Ready).ready & 1, 0);
                let read = socket.call(Operation::Read, &[], &mut dst[offset..]);
                assert!(read.status == Status::Complete && read.count > 0);
                offset += read.count as usize;
            }
        }
    }
    assert_eq!(wire, received);
    if matches!(to, Connection::Server(_)) {
        heap::peer(|| deliver(to, &received))
    } else {
        deliver(to, &received)
    }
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
    let identity = rcgen::generate_simple_self_signed(vec!["stream.test".into()]).unwrap();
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

fn unclean_end(
    socket: &mut Client,
    peer: &mut TcpStream,
    server: &mut Connection,
    client: &mut Connection,
    truncate: bool,
) -> bool {
    let Connection::Client(client) = client else {
        unreachable!()
    };
    let mut output = [0; 32];
    if truncate {
        heap::peer(|| {
            let mut record = Vec::new();
            server.writer().write_all(b"uncommitted").unwrap();
            while server.wants_write() {
                assert_ne!(server.write_tls(&mut record).unwrap(), 0);
            }
            assert!(record.len() > 11);
            peer.write_all(&record[..record.len() - 1]).unwrap();
        });
    }
    peer.shutdown(Shutdown::Write).unwrap();
    let mut total = 0;
    loop {
        assert_eq!(
            client_profile::plaintext(client, &mut output).unwrap(),
            None
        );
        assert_ne!(socket.wait(Operation::Ready).ready & 1, 0);
        let mut wire = [0; 13];
        let response = socket.call(Operation::Read, &[], &mut wire);
        let count = response.count as usize;
        if response.status == Status::Eof {
            assert_eq!(count, 0);
            assert_eq!(total > 0, truncate);
            assert_eq!(client.read_tls(&mut io::empty()).unwrap(), 0);
            client.process_new_packets().unwrap();
            return matches!(client_profile::plaintext(client, &mut output),
                Err(error) if error.kind() == io::ErrorKind::UnexpectedEof);
        }
        assert!(response.status == Status::Complete && count > 0);
        assert_eq!(client.read_tls(&mut &wire[..count]).unwrap(), count);
        client.process_new_packets().unwrap();
        total += count;
    }
}

pub(super) fn exchange(socket: &mut Client, peer: &mut TcpStream, mode: i32) -> bool {
    peer.set_nodelay(true).unwrap();
    let protocol = if matches!(mode, 2 | 6 | 8) {
        &rustls::version::TLS12
    } else {
        &rustls::version::TLS13
    };
    let (mut server, certificates) = heap::peer(|| setup(protocol, mode));
    let config = heap::trust(|| {
        let mut roots = rustls::RootCertStore::empty();
        for cert in certificates {
            roots.add(cert.as_ref().to_vec().into()).unwrap();
        }
        client_profile::configure(roots).unwrap()
    });
    let name = if mode == 4 {
        "other.test"
    } else {
        "stream.test"
    };
    let mut client =
        Connection::Client(client_profile::connect(config, name.try_into().unwrap()).unwrap());
    for _ in 0..8 {
        flight(&mut client, &mut server, socket, peer).unwrap();
        if let Err(failure) = flight(&mut server, &mut client, socket, peer) {
            return server.is_handshaking()
                && matches!(
                    (mode, failure),
                    (
                        4,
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
        if !server.is_handshaking() && !client.is_handshaking() {
            break;
        }
    }
    if matches!(mode, 4 | 5)
        || server.is_handshaking()
        || client.is_handshaking()
        || client.protocol_version() != Some(protocol.version)
    {
        return false;
    }
    let request = [0x73; 5000];
    let mut decoded = [0; 5000];
    client.writer().write_all(&request).unwrap();
    flight(&mut client, &mut server, socket, peer).unwrap();
    server.reader().read_exact(&mut decoded).unwrap();
    assert_eq!(decoded, request);
    heap::peer(|| {
        server.writer().write_all(b"accepted").unwrap();
        if !consumes_eof(mode) {
            server.send_close_notify();
        }
    });
    flight(&mut server, &mut client, socket, peer).unwrap();
    client.reader().read_exact(&mut decoded[..8]).unwrap();
    assert_eq!(&decoded[..8], b"accepted");
    if consumes_eof(mode) {
        return unclean_end(socket, peer, &mut server, &mut client, mode == 9);
    }
    assert_eq!(client.reader().read(&mut decoded).unwrap(), 0);
    client.send_close_notify();
    flight(&mut client, &mut server, socket, peer).unwrap();
    server.reader().read(&mut decoded).unwrap() == 0
}
