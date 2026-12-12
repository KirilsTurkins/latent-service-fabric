use super::{heap, truncated_udp, Client, Operation, Status};
use latent_network::{
    dns::{decode, PacketExchange, Resolver},
    AddressPolicy, NetworkError,
};
use std::io::{Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpListener, TcpStream};
use std::time::Duration;
use tokio::time::Instant;

struct Exchange<'a> {
    client: &'a mut Client,
    listener: &'a TcpListener,
    peer: Option<TcpStream>,
    mode: i32,
    questions: usize,
}

fn answer(packet: &[u8], mode: i32, index: usize) -> Vec<u8> {
    let mut reply = packet.to_vec();
    reply[2..4].copy_from_slice(&[0x81, 0x80]);
    let query = &packet[packet.len() - 4..];
    if query == [0, 28, 0, 1] {
        assert_eq!(
            &packet[12..packet.len() - 4],
            b"\x06lookup\x03sdk\x04test\0"
        );
        return reply;
    }
    assert_eq!(query, [0, 1, 0, 1]);
    reply[7] = 1;
    if mode == 12 && index == 0 {
        reply.extend_from_slice(&[0xc0, 12, 0, 5, 0, 1, 0, 0, 0, 30, 0, 7]);
        reply.extend_from_slice(b"\x04edge\xc0\x13");
    } else {
        if index != 0 {
            assert_eq!(mode, 12);
            assert_eq!(&packet[12..packet.len() - 4], b"\x04edge\x03sdk\x04test\0");
        }
        reply.extend_from_slice(&[0xc0, 12, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4, 192, 0, 2]);
        reply.push(if mode == 11 { 2 } else { 1 });
    }
    reply
}

impl PacketExchange for Exchange<'_> {
    async fn exchange<'a>(
        &'a mut self,
        server: SocketAddr,
        packet: &'a [u8],
        _allocated: &'a mut (dyn FnMut() + Send),
    ) -> Result<Vec<u8>, NetworkError> {
        assert_eq!(server, self.listener.local_addr().unwrap());
        if self.questions == 0 {
            assert_eq!(&packet[12..], &super::QUERY[12..]);
            assert!(truncated_udp(self.client, packet));
            let status = self.client.control(Operation::Connect);
            if status == Status::Pending {
                assert_eq!(
                    self.client.wait(Operation::FinishConnect).status,
                    Status::Complete
                );
            } else {
                assert_eq!(status, Status::Complete);
            }
            self.peer = Some(self.listener.accept().unwrap().0);
        }
        let peer = self.peer.as_mut().unwrap();
        let mut frame = (packet.len() as u16).to_be_bytes().to_vec();
        frame.extend_from_slice(packet);
        let sent = self.client.call(Operation::Write, &frame, &mut []);
        assert_eq!(sent.status, Status::Complete);
        assert_eq!(sent.count as usize, frame.len());
        let reply = heap::peer(|| {
            let mut observed = vec![0; frame.len()];
            peer.read_exact(&mut observed).unwrap();
            assert_eq!(frame, observed);
            answer(&observed[2..], self.mode, self.questions)
        });
        self.questions += 1;
        peer.write_all(&(reply.len() as u16).to_be_bytes()).unwrap();
        let mut prefix = [0; 2];
        read_exact(self.client, &mut prefix);
        let length = usize::from(u16::from_be_bytes(prefix));
        assert!((12..=4096).contains(&length));
        peer.write_all(&reply).unwrap();
        let mut received = vec![0; length];
        read_exact(self.client, &mut received);
        decode::preflight(&received)?;
        Ok(received)
    }
}

fn read_exact(client: &mut Client, mut output: &mut [u8]) {
    while !output.is_empty() {
        assert_ne!(client.wait(Operation::Ready).ready & 1, 0);
        let limit = output.len().min(13);
        let read = client.call(Operation::Read, &[], &mut output[..limit]);
        assert_eq!(read.status, Status::Complete);
        assert!((1..=limit).contains(&(read.count as usize)));
        output = &mut output[read.count as usize..];
    }
}

pub(super) fn exercise(client: &mut Client, listener: &TcpListener, mode: i32) -> TcpStream {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap();
    runtime.block_on(async {
        let server = listener.local_addr().unwrap();
        let expected = IpAddr::V4(Ipv4Addr::new(192, 0, 2, 1));
        let mut exchange = Exchange {
            client,
            listener,
            mode,
            questions: 0,
            peer: None,
        };
        heap::resolver(|| {
            let resolver = Resolver::new(
                "lookup.sdk.test.".into(),
                server,
                120,
                AddressPolicy {
                    networks: vec!["192.0.2.0/24".parse().unwrap()],
                    special_addresses: vec![expected],
                },
                1,
            )
            .unwrap();
            let deadline = Instant::now() + Duration::from_secs(8);
            let mut owners = 0;
            let mut lookup = || {
                use std::future::Future;
                use std::task::{Context, Poll, Waker};
                let mut witness = || owners += 1;
                let operation =
                    resolver.resolve_with_expiry_using(deadline, &mut witness, &mut exchange);
                let mut future = std::pin::pin!(operation);
                match future
                    .as_mut()
                    .poll(&mut Context::from_waker(Waker::noop()))
                {
                    Poll::Ready(value) => value,
                    Poll::Pending => {
                        panic!("controlled resolver did not finish its synchronous exchange")
                    }
                }
            };
            let first = lookup();
            if let Err(cause) = &first {
                if mode != 11 || *cause != NetworkError::PermissionDenied {
                    // This helper has no stderr. Report just the failure class
                    // and completed exchange count to its KUnit parent.
                    let code = match cause {
                        NetworkError::InvalidConfiguration => 50,
                        NetworkError::PermissionDenied => 60,
                        NetworkError::DnsFailed => 70,
                        NetworkError::DeadlineExceeded => 80,
                        NetworkError::ResourceExhausted => 90,
                        NetworkError::Closed => 100,
                    };
                    std::process::exit(code + exchange.questions.min(9) as i32);
                }
            }
            if mode == 11 {
                assert_eq!(first.unwrap_err(), NetworkError::PermissionDenied);
                assert_eq!(resolver.usage().cached_answers, 0);
            } else {
                let first = first.unwrap();
                assert!(first.answers.iter().eq([expected]));
                assert_eq!(resolver.usage().cached_answers, 1);
                let second = lookup().unwrap();
                assert_eq!(second.valid_until, first.valid_until);
                assert!(second.answers.iter().eq([expected]));
            }
            assert_eq!(owners, 1);
            assert_eq!(
                exchange.questions,
                match mode {
                    11 => 1,
                    12 => 3,
                    _ => 2,
                }
            );
            resolver.close().unwrap();
            let usage = resolver.usage();
            assert!(usage.closed);
            assert_eq!(
                (usage.active, usage.waiting, usage.cached_answers),
                (0, 0, 0)
            );
        });
        exchange.peer.unwrap()
    })
}
