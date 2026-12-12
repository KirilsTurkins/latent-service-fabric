use super::{client_profile, Client, Operation, Status};
use rustls::{CertificateError, ClientConnection, Connection, Error, ServerConnection};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::Arc;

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
        assert_ne!(from.write_tls(&mut wire).unwrap(), 0);
        assert!(wire.len() <= 16_384);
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
    deliver(to, &received)
}

pub(super) fn exchange(socket: &mut Client, peer: &mut TcpStream, mode: i32) -> bool {
    peer.set_nodelay(true).unwrap();
    let identity = rcgen::generate_simple_self_signed(vec!["stream.test".into()]).unwrap();
    let cert = identity.cert.der().clone();
    let key = rustls::pki_types::PrivatePkcs8KeyDer::from(identity.signing_key.serialize_der());
    let protocol = if mode == 2 {
        &rustls::version::TLS12
    } else {
        &rustls::version::TLS13
    };
    let mut policy = rustls::ServerConfig::builder_with_provider(Arc::new(
        rustls::crypto::ring::default_provider(),
    ))
    .with_protocol_versions(&[protocol])
    .unwrap()
    .with_no_client_auth()
    .with_single_cert(vec![cert.clone()], key.into())
    .unwrap();
    policy.send_tls13_tickets = 0;
    let mut roots = rustls::RootCertStore::empty();
    roots.add(cert).unwrap();
    let name = if mode == 4 {
        "other.test"
    } else {
        "stream.test"
    };
    let mut client = Connection::Client(
        ClientConnection::new(
            client_profile::configure(roots).unwrap(),
            name.try_into().unwrap(),
        )
        .unwrap(),
    );
    let mut server = Connection::Server(ServerConnection::new(Arc::new(policy)).unwrap());
    for _ in 0..8 {
        flight(&mut client, &mut server, socket, peer).unwrap();
        if let Err(failure) = flight(&mut server, &mut client, socket, peer) {
            return mode == 4
                && server.is_handshaking()
                && matches!(
                    failure,
                    Error::InvalidCertificate(
                        CertificateError::NotValidForName
                            | CertificateError::NotValidForNameContext { .. }
                    )
                );
        }
        if !server.is_handshaking() && !client.is_handshaking() {
            break;
        }
    }
    if mode == 4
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
    server.writer().write_all(b"accepted").unwrap();
    server.send_close_notify();
    flight(&mut server, &mut client, socket, peer).unwrap();
    client.reader().read_exact(&mut decoded[..8]).unwrap();
    assert_eq!(&decoded[..8], b"accepted");
    assert_eq!(client.reader().read(&mut decoded).unwrap(), 0);
    client.send_close_notify();
    flight(&mut client, &mut server, socket, peer).unwrap();
    server.reader().read(&mut decoded).unwrap() == 0
}
