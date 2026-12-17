#[path = "../../../../crates/latent-streams/src/tls/client_profile.rs"]
mod client_profile;
#[path = "provider-dns.rs"]
mod dns;
#[path = "provider-heap.rs"]
mod heap;
#[path = "../../../../crates/latent-streams/src/kernel/native/stream_protocol.rs"]
mod protocol;
#[path = "provider-tls.rs"]
mod tls;

use protocol::{
    Family, Identity, Operation, Purpose, Request, Response, Scope, SocketPhase, Status,
};
use std::fs::File;
use std::io::{Read, Write};
use std::net::{Ipv4Addr, Shutdown, TcpListener, UdpSocket};
use std::os::fd::FromRawFd;
use std::time::{Duration, Instant};

struct Client {
    file: File,
    key: Identity,
    session: protocol::Session,
    port: u16,
    destination: Ipv4Addr,
    expiry: u64,
    scope: Scope,
}

impl Client {
    fn call(&mut self, operation: Operation, input: &[u8], output: &mut [u8]) -> Response {
        self.operation(
            operation,
            input,
            output,
            u32::from(operation == Operation::Ready),
        )
    }

    fn sample(&mut self, interest: u32) -> Response {
        self.operation(Operation::Ready, &[], &mut [], interest)
    }

    // All ordinary operations share the provider's request construction and
    // transitions. This client replaces only the file owner and activation.
    fn operation(
        &mut self,
        operation: Operation,
        input: &[u8],
        output: &mut [u8],
        interest: u32,
    ) -> Response {
        let prepared = self
            .session
            .prepare(
                protocol::Binding {
                    identity: self.key,
                    scope: &self.scope,
                    expiry_nanos: self.expiry,
                    peer: (self.destination, self.port).into(),
                },
                operation,
                u32::try_from(input.len() + output.len()).unwrap(),
                interest,
            )
            .unwrap();
        let wire = prepared.request.encode().unwrap();
        let data = (!output.is_empty()).then_some(output);
        let reply = prepared
            .request
            .exchange(&mut self.file, &wire, input, data)
            .unwrap();
        prepared.complete(&reply);
        reply
    }

    // Only CREATE and deliberately invalid requests bypass the state machine.
    // Rejected foreign requests cannot advance the real owner's sequence.
    fn exchange(&mut self, operation: Operation, input: &[u8], output: &mut [u8]) -> Response {
        let interest = u32::from(operation == Operation::Ready);
        let mut address = [0; 16];
        let mut port = 0;
        if operation == Operation::Connect {
            address[..4].copy_from_slice(&self.destination.octets());
            port = self.port.into();
        }
        let request = Request {
            operation,
            family: Family::Ipv4,
            identity: self.key,
            sequence: if operation == Operation::Create {
                1
            } else {
                self.session.last_sequence.checked_add(1).unwrap()
            },
            expiry_nanos: self.expiry,
            scope: &self.scope,
            payload_bytes: (input.len() + output.len()) as u32,
            address,
            port,
            purpose: self.session.purpose,
            interest,
        };
        let wire = request.encode().unwrap();
        let data = (!output.is_empty()).then_some(output);
        let reply = request
            .exchange(&mut self.file, &wire, input, data)
            .unwrap();
        if operation == Operation::Create {
            self.key = reply.identity;
        } else {
            assert_eq!(reply.status, Status::Failed);
        }
        reply
    }

    fn control(&mut self, operation: Operation) -> Status {
        self.call(operation, &[], &mut []).status
    }

    fn wait(&mut self, operation: Operation) -> Response {
        let deadline = Instant::now() + Duration::from_secs(3);
        loop {
            let response = self.call(operation, &[], &mut []);
            if response.status != Status::Pending || Instant::now() >= deadline {
                return response;
            }
            std::thread::sleep(Duration::from_millis(1));
        }
    }
}

const QUERY: &[u8] = b"\x4c\x53\x01\0\0\x01\0\0\0\0\0\0\x06lookup\x03sdk\x04test\0\0\x01\0\x01";

fn truncated_udp(client: &mut Client, packet: &[u8]) -> bool {
    let server = UdpSocket::bind((Ipv4Addr::LOCALHOST, client.port)).unwrap();
    if client.control(Operation::Connect) != Status::Complete {
        return false;
    }
    let sent = client.call(Operation::Write, packet, &mut []);
    if sent.status != Status::Complete || sent.count as usize != packet.len() {
        return false;
    }
    let mut buffer = [0; 512];
    let (length, sender) = server.recv_from(&mut buffer).unwrap();
    if &buffer[..length] != packet {
        return false;
    }
    let mut reply = packet.to_vec();
    reply[2] = 0x83;
    reply[3] = 0x80;
    server.send_to(&reply, sender).unwrap();
    if client.wait(Operation::Ready).ready & 1 == 0 {
        return false;
    }
    let read = client.call(Operation::Read, &[], &mut buffer);
    if read.status != Status::Complete || buffer[..read.count as usize] != reply {
        return false;
    }
    let owner = client.key;
    if client.control(Operation::DnsTcpFallback) != Status::Complete || owner != client.key {
        return false;
    }
    let original = client.port;
    client.port = if original == 53 { 54 } else { 53 };
    let denied = client.exchange(Operation::Connect, &[], &mut []);
    if denied.status != Status::Failed || denied.errno != 1 {
        return false;
    }
    // This probe reached the bound DNS context before its port was rejected.
    client.session.last_sequence += 1;
    client.port = original;
    true
}

fn frames(resolver: bool) -> (Vec<u8>, Vec<u8>) {
    if !resolver {
        return (b"request!".to_vec(), b"reply".to_vec());
    }
    let mut request = (QUERY.len() as u16).to_be_bytes().to_vec();
    request.extend_from_slice(QUERY);
    let mut reply = ((QUERY.len() + 16) as u16).to_be_bytes().to_vec();
    reply.extend_from_slice(QUERY);
    reply[4] = 0x81;
    reply[5] = 0x80;
    reply[9] = 1;
    reply.extend_from_slice(&[0xc0, 12, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4, 192, 0, 2, 1]);
    (request, reply)
}

#[no_mangle]
pub extern "C" fn lsf_provider_roundtrip(expiry: u64, mode: i32) -> i32 {
    let resolver = matches!(mode, 1 | 10..=12 | 15..=20);
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let mut client = Client {
        file: unsafe { File::from_raw_fd(3) },
        key: Identity {
            slot: 4,
            generation: 0,
            lease: 1,
        },
        expiry,
        port: listener.local_addr().unwrap().port(),
        destination: Ipv4Addr::LOCALHOST,
        scope: Scope([1, 2, 3, 4, 5, 6, 7, 20 + mode as u64]),
        session: protocol::Session::new(if resolver {
            Purpose::DnsUdp
        } else {
            Purpose::Tcp
        }),
    };
    if client.exchange(Operation::Create, &[], &mut []).status != Status::Complete {
        return 31;
    }
    client.scope.0[7] += 1;
    let rejected = client.exchange(Operation::Connect, &[], &mut []);
    if rejected.status != Status::Failed || rejected.errno != 1 {
        return 32;
    }
    client.scope.0[7] -= 1;
    if mode == 21 {
        return recycle(&mut client, &listener);
    }
    if mode == 13 {
        client.session.phase.begin_close();
        assert!(!client.session.phase.allows(Operation::Connect));
        listener.set_nonblocking(true).unwrap();
        assert_eq!(
            listener.accept().unwrap_err().kind(),
            std::io::ErrorKind::WouldBlock
        );
        return retire(&mut client);
    }
    if matches!(mode, 15..=20) {
        return named(&mut client, &listener, mode);
    }
    let mut buf = [0; 128];
    let mut peer = if matches!(mode, 10..=12) {
        dns::exercise(&mut client, &listener, mode).0
    } else {
        if resolver && !truncated_udp(&mut client, QUERY) {
            return 42;
        }
        let connected = client.control(Operation::Connect);
        if connected != Status::Complete
            && (connected != Status::Pending
                || client.wait(Operation::FinishConnect).status != Status::Complete)
        {
            return 33;
        }
        let (mut peer, _) = listener.accept().unwrap();
        if client.control(Operation::Ready) != Status::Pending
            || client.call(Operation::Read, &[], &mut buf).status != Status::Pending
        {
            return 34;
        }
        if mode == 0 {
            // Read-only samples must not inherit write readiness. Neither
            // direction registers a waiter or consumes pending input.
            assert_eq!(client.sample(1).status, Status::Pending);
            assert_eq!(client.sample(2).ready, 2);
            assert_eq!(client.sample(3).ready, 2);
            for mask in 0..8 {
                let poll = client.sample(protocol::EXACT_POLL | mask);
                assert_eq!(poll.ready, mask & 2);
                assert_eq!(poll.status == Status::Pending, mask & 2 == 0);
            }
            operation_deadlines(&mut client, &mut peer);
        }
        if mode == 14 {
            // The peer consumed the original operation, but has not replied.
            // Cancellation fences the read before the peer makes EOF ready.
            let request = b"one request";
            let sent = client.call(Operation::Write, request, &mut []);
            assert!(sent.status == Status::Complete && sent.may_have_applied);
            assert_eq!(sent.count as usize, request.len());
            peer.read_exact(&mut buf[..request.len()]).unwrap();
            assert_eq!(&buf[..request.len()], request);
            assert_eq!(
                client.call(Operation::Read, &[], &mut buf).status,
                Status::Pending
            );
            client.session.phase.begin_close();
            peer.shutdown(Shutdown::Write).unwrap();
            assert!(!client.session.phase.allows(Operation::Read));
            assert!(!client.session.phase.allows(Operation::Write));
            let result = retire(&mut client);
            peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
            assert_eq!(peer.read(&mut buf).unwrap(), 0);
            return result;
        }
        if mode >= 2 {
            if !heap::qualify(|| tls::exchange(&mut client, &mut peer, mode)) {
                return 43;
            }
        } else if !plaintext(&mut client, &mut peer, resolver) {
            return 35;
        }
        peer
    };
    finish(&mut client, &mut peer, mode)
}

// Four independent admissions through one factory file and the same TCP
// slot. A late read from any earlier generation must leave queued bytes intact.
fn recycle(client: &mut Client, listener: &TcpListener) -> i32 {
    let mut previous: Vec<(Identity, u64)> = Vec::with_capacity(4);
    for round in 0..4_u64 {
        if round != 0 {
            client.scope.0[7] += 1;
            client.session = protocol::Session::new(Purpose::Tcp);
            client.key = Identity {
                slot: 4,
                generation: 0,
                lease: round + 1,
            };
            assert_eq!(
                client.exchange(Operation::Create, &[], &mut []).status,
                Status::Complete
            );
        }
        assert_eq!(client.key.generation, round * 2 + 1);
        let current = client.key;
        match client.control(Operation::Connect) {
            Status::Complete => {}
            Status::Pending => assert_eq!(
                client.wait(Operation::FinishConnect).status,
                Status::Complete
            ),
            _ => return 33,
        }
        let (mut peer, _) = listener.accept().unwrap();
        let payload = [b'A' + round as u8; 8];
        let mut buf = [0; 8];
        assert_eq!(
            client.call(Operation::Read, &[], &mut buf).status,
            Status::Pending
        );
        let sent = client.call(Operation::Write, &payload, &mut []);
        assert_eq!(sent.status, Status::Complete);
        assert_eq!(sent.count, 8);
        peer.read_exact(&mut buf).unwrap();
        assert_eq!(buf, payload);
        if round != 0 {
            let reply = [b'a' + round as u8; 8];
            peer.write_all(&reply).unwrap();
            assert_ne!(client.wait(Operation::Ready).ready & 1, 0);
            for &(old, scope) in &previous {
                assert_eq!(current.slot, old.slot);
                let active = client.scope.0[7];
                // Try the retired identity and the old scope separately,
                // each with the next valid sequence of the new connection.
                for (key, id) in [(old, active), (current, scope)] {
                    client.key = key;
                    client.scope.0[7] = id;
                    let stale = client.exchange(Operation::Read, &[], &mut buf);
                    assert_eq!(
                        (stale.status, stale.errno, stale.count),
                        (Status::Failed, 1, 0)
                    );
                    assert_eq!(buf, payload);
                }
                client.key = current;
                client.scope.0[7] = active;
            }
            let received = client.call(Operation::Read, &[], &mut buf);
            assert_eq!(received.status, Status::Complete);
            assert_eq!(received.count, 8);
            assert_eq!(buf, reply);
        } else {
            // Cancel with an unanswered request and a live read interest.
            assert_eq!(client.control(Operation::Ready), Status::Pending);
        }
        previous.push((current, client.scope.0[7]));
        client.session.phase.begin_close();
        peer.shutdown(Shutdown::Write).unwrap();
        let result = retire(client);
        if result != 0 {
            return result;
        }
        peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
        assert_eq!(peer.read(&mut buf).unwrap(), 0);
    }
    0
}

fn named(client: &mut Client, resolver: &TcpListener, mode: i32) -> i32 {
    let service = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let (mut peer, answer) = dns::exercise(client, resolver, mode);
    let dns_owner = client.key;
    let result = finish(client, &mut peer, mode);
    if result != 0 {
        return result;
    }
    drop(peer);
    service.set_nonblocking(true).unwrap();
    assert_eq!(
        service.accept().unwrap_err().kind(),
        std::io::ErrorKind::WouldBlock
    );
    if mode == 18 {
        assert!(answer.is_none());
        return 0;
    }
    // Keep the activation identity and absolute expiry across both leases.
    client.key = Identity {
        slot: 4,
        generation: 0,
        lease: dns_owner.lease + 1,
    };
    client.session = protocol::Session::new(Purpose::Tcp);
    client.destination = answer.unwrap();
    client.port = service.local_addr().unwrap().port();
    assert_eq!(
        client.exchange(Operation::Create, &[], &mut []).status,
        Status::Complete
    );
    assert!(client.key.generation > dns_owner.generation);
    let status = client.control(Operation::Connect);
    if status == Status::Pending {
        assert_eq!(
            client.wait(Operation::FinishConnect).status,
            Status::Complete
        );
    } else {
        assert_eq!(status, Status::Complete);
    }
    service.set_nonblocking(false).unwrap();
    let (mut peer, _) = service.accept().unwrap();
    if !heap::qualify(|| tls::exchange(client, &mut peer, mode)) {
        return 43;
    }
    if matches!(mode, 19 | 20) {
        let result = retire(client);
        peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
        assert_eq!(peer.read(&mut [0; 1]).unwrap(), 0);
        service.set_nonblocking(true).unwrap();
        assert_eq!(
            service.accept().unwrap_err().kind(),
            std::io::ErrorKind::WouldBlock
        );
        return result;
    }
    finish(client, &mut peer, mode)
}

fn finish(client: &mut Client, peer: &mut std::net::TcpStream, mode: i32) -> i32 {
    let mut buf = [0; 128];
    if !tls::consumes_eof(mode) {
        peer.shutdown(Shutdown::Write).unwrap();
        let ready = client.wait(Operation::Ready);
        if mode == 0 {
            assert_eq!(ready.ready, 5);
            assert_eq!(client.sample(1).ready, 5);
            assert_eq!(client.sample(2).ready, 2);
            assert_eq!(client.sample(3).ready, 7);
            // Read EOF is visible but both halves are not yet shut.
            assert_eq!(client.sample(protocol::EXACT_POLL).status, Status::Pending);
            assert_eq!(client.sample(protocol::EXACT_POLL | 7).ready, 3);
        }
        if ready.ready & 1 == 0 || client.call(Operation::Read, &[], &mut buf).status != Status::Eof
        {
            return 38;
        }
    }
    if client.control(Operation::ShutdownSend) != Status::Complete
        || client.session.phase.allows(Operation::Write)
        || !client.session.phase.allows(Operation::Read)
        || peer.read(&mut buf).unwrap() != 0
    {
        return 39;
    }
    client.session.phase.begin_close();
    if mode == 0 {
        client.expiry = 1; // Even an elapsed deadline must permit physical retirement.
    }
    retire(client)
}

fn timed_out(reply: &Response) -> bool {
    reply.status == Status::Failed
        && std::io::Error::from_raw_os_error(reply.errno as i32).kind()
            == std::io::ErrorKind::TimedOut
        && reply.count == 0
        && !reply.may_have_applied
}

fn operation_deadlines(client: &mut Client, peer: &mut std::net::TcpStream) {
    // Extending the birth deadline is unauthorized and consumes no sequence.
    let original = client.expiry;
    client.expiry = original + 1;
    let denied = client.exchange(Operation::Ready, &[], &mut []);
    assert!(denied.status == Status::Failed && denied.errno == 1);

    // Absolute monotonic time 1 has already passed. No timer race or retry.
    client.expiry = 1;
    assert!(timed_out(&client.call(
        Operation::Write,
        b"expired",
        &mut []
    )));
    let mut buffer = [0xaa; 5];
    peer.set_nonblocking(true).unwrap();
    assert_eq!(
        peer.read(&mut buffer).unwrap_err().kind(),
        std::io::ErrorKind::WouldBlock
    );
    peer.set_nonblocking(false).unwrap();

    // Data actually ready at the socket must survive an expired receive.
    peer.write_all(b"ready").unwrap();
    client.expiry = original;
    assert_ne!(client.wait(Operation::Ready).ready & 1, 0);
    client.expiry = 1;
    assert!(timed_out(&client.call(Operation::Read, &[], &mut buffer)));
    assert_eq!(buffer, [0xaa; 5]);
    client.expiry = original;
    let received = client.call(Operation::Read, &[], &mut buffer);
    assert_eq!(received.status, Status::Complete);
    assert_eq!(received.count, 5);
    assert_eq!(&buffer, b"ready");
}

fn retire(client: &mut Client) -> i32 {
    if client.session.phase.allows(Operation::Ready)
        || client.session.phase.allows(Operation::ShutdownSend)
        || client.control(Operation::Close) != Status::Complete
        || client.control(Operation::Retired) != Status::Pending
        || client.session.phase != SocketPhase::AwaitingRelease
        || client.wait(Operation::Retired).status != Status::Complete
        || client.session.phase != SocketPhase::Retired
    {
        return 40;
    }
    if client.session.phase.allows(Operation::Ready)
        || client.exchange(Operation::Ready, &[], &mut []).status != Status::Failed
    {
        return 41;
    }
    0
}

fn plaintext(client: &mut Client, peer: &mut std::net::TcpStream, resolver: bool) -> bool {
    let mut buf = [0; 128];
    let (request, reply) = frames(resolver);
    let sent = client.call(Operation::Write, &request, &mut []);
    if sent.status != Status::Complete
        || !sent.may_have_applied
        || sent.count as usize != request.len()
    {
        return false;
    }
    peer.read_exact(&mut buf[..request.len()]).unwrap();
    if buf[..request.len()] != request {
        return false;
    }
    for part in [&reply[..2], &reply[2..]] {
        peer.write_all(part).unwrap();
        if client.wait(Operation::Ready).ready & 1 == 0 {
            return false;
        }
        if !resolver {
            assert_eq!(client.sample(1).ready, 1);
            assert_eq!(client.sample(3).ready, 3);
            for mask in 0..8 {
                let poll = client.sample(protocol::EXACT_POLL | mask);
                assert_eq!(poll.ready, mask & 3);
                assert_eq!(poll.status == Status::Pending, mask & 3 == 0);
            }
        }
        let received = client.call(Operation::Read, &[], &mut buf);
        if received.status != Status::Complete || &buf[..received.count as usize] != part {
            return false;
        }
    }
    true
}
