#[path = "../../../../crates/latent-streams/src/kernel/native/stream_protocol.rs"]
mod protocol;

use protocol::{Family, Identity, Operation, Purpose, Request, Response, Scope, Status};
use std::fs::File;
use std::io::{Read, Write};
use std::net::{Ipv4Addr, Shutdown, TcpListener};
use std::os::fd::FromRawFd;
use std::time::{Duration, Instant};

struct Client {
    file: File,
    key: Identity,
    sequence: u64,
    port: u16,
    expiry: u64,
    scope: Scope,
}

impl Client {
    fn call(&mut self, operation: Operation, input: &[u8], output: &mut [u8]) -> Response {
        let mut address = [0; 16];
        let mut port = 0;
        if operation == Operation::Connect {
            address[..4].copy_from_slice(&Ipv4Addr::LOCALHOST.octets());
            port = self.port.into();
        }
        let request = Request {
            operation,
            family: Family::Ipv4,
            identity: self.key,
            sequence: self.sequence,
            expiry_nanos: self.expiry,
            scope: &self.scope,
            payload_bytes: (input.len() + output.len()) as u32,
            address,
            port,
            purpose: Purpose::Tcp,
            interest: u32::from(operation == Operation::Ready),
        };
        let wire = request.encode().unwrap();
        let data = (!output.is_empty()).then_some(output);
        let reply = request
            .exchange(&mut self.file, &wire, input, data)
            .unwrap();
        if reply.status != Status::Failed {
            self.sequence += 1;
            self.key = reply.identity;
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

#[no_mangle]
pub extern "C" fn lsf_provider_roundtrip(expiry: u64) -> i32 {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let mut client = Client {
        file: unsafe { File::from_raw_fd(3) },
        key: Identity {
            slot: 4,
            generation: 0,
            lease: 1,
        },
        sequence: 1,
        expiry,
        port: listener.local_addr().unwrap().port(),
        scope: Scope([1, 2, 3, 4, 5, 6, 7, 19]),
    };
    if client.control(Operation::Create) != Status::Complete {
        return 31;
    }
    client.scope.0[7] += 1;
    let rejected = client.call(Operation::Connect, &[], &mut []);
    if rejected.status != Status::Failed || rejected.errno != 1 {
        return 32;
    }
    client.scope.0[7] -= 1;
    let connected = client.control(Operation::Connect);
    if connected != Status::Complete
        && (connected != Status::Pending
            || client.wait(Operation::FinishConnect).status != Status::Complete)
    {
        return 33;
    }
    let (mut peer, _) = listener.accept().unwrap();
    let mut buf = [0; 8];
    if client.control(Operation::Ready) != Status::Pending
        || client.call(Operation::Read, &[], &mut buf).status != Status::Pending
    {
        return 34;
    }
    let sent = client.call(Operation::Write, b"request!", &mut []);
    if sent.status != Status::Complete || !sent.may_have_applied || sent.count != 8 {
        return 35;
    }
    peer.read_exact(&mut buf).unwrap();
    if &buf != b"request!" {
        return 36;
    }
    peer.write_all(b"reply").unwrap();
    peer.shutdown(Shutdown::Write).unwrap();
    if client.wait(Operation::Ready).ready & 1 == 0 {
        return 37;
    }
    let read = client.call(Operation::Read, &[], &mut buf);
    if read.status != Status::Complete
        || read.count != 5
        || &buf[..5] != b"reply"
        || client.wait(Operation::Ready).ready & 1 == 0
        || client.call(Operation::Read, &[], &mut buf).status != Status::Eof
    {
        return 38;
    }
    if client.control(Operation::ShutdownSend) != Status::Complete
        || peer.read(&mut buf).unwrap() != 0
    {
        return 39;
    }
    if client.control(Operation::Close) != Status::Complete
        || client.control(Operation::Retired) != Status::Pending
        || client.wait(Operation::Retired).status != Status::Complete
    {
        return 40;
    }
    if client.control(Operation::Ready) != Status::Failed {
        return 41;
    }
    0
}
