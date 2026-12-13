use super::{heap, Client, Operation, Purpose, Status};
use latent_network::{dns::Resolver, AddressPolicy, NetworkError};
use std::io::{Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpListener, TcpStream, UdpSocket};
use std::time::Duration;
use tokio::time::Instant;

#[path = "../../../../crates/latent-streams/src/kernel/native/dns_packets.rs"]
mod packets;

// The peer observes actual accepted suffixes. The resolver uses the same
// framing and fallback state machine as a protected provider session.
struct Loopback<'a> {
    udp: Option<UdpSocket>,
    frame: [u8; 514],
    filled: usize,
    client: &'a mut Client,
    listener: &'a TcpListener,
    peer: Option<TcpStream>,
    mode: i32,
    questions: usize,
}

pub(super) const HOST: &str = "lookup.sdk.test";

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
    if matches!(mode, 12 | 15..=17 | 19 | 20) && index == 0 {
        reply.extend_from_slice(&[0xc0, 12, 0, 5, 0, 1, 0, 0, 0, 30, 0, 7]);
        reply.extend_from_slice(b"\x04edge\xc0\x13");
    } else {
        if index != 0 {
            assert!(matches!(mode, 12 | 15..=17 | 19 | 20));
            assert_eq!(&packet[12..packet.len() - 4], b"\x04edge\x03sdk\x04test\0");
        }
        reply.extend_from_slice(&[0xc0, 12, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4]);
        reply.extend_from_slice(if mode >= 15 {
            &[127, 0, 0]
        } else {
            &[192, 0, 2]
        });
        reply.push(if matches!(mode, 11 | 18) { 2 } else { 1 });
    }
    reply
}

impl packets::DnsIo for Loopback<'_> {
    async fn connect(&mut self, server: SocketAddr) -> Result<(), NetworkError> {
        assert_eq!(server, self.listener.local_addr().unwrap());
        if self.peer.is_some() {
            return Ok(());
        }
        let status = self.client.control(Operation::Connect);
        if status == Status::Pending {
            assert_eq!(
                self.client.wait(Operation::FinishConnect).status,
                Status::Complete
            );
        } else {
            assert_eq!(status, Status::Complete);
        }
        if self.udp.is_none() {
            self.peer = Some(self.listener.accept().unwrap().0);
        }
        Ok(())
    }

    fn try_write(&mut self, input: &[u8]) -> Result<Option<usize>, NetworkError> {
        let limit = if self.udp.is_some() {
            input.len()
        } else {
            input.len().min(11)
        };
        let sent = self.client.call(Operation::Write, &input[..limit], &mut []);
        assert_eq!(sent.status, Status::Complete);
        let count = sent.count as usize;
        assert!((1..=limit).contains(&count));
        if let Some(server) = self.udp.as_ref() {
            let mut query = [0; 512];
            let (size, sender) = server.recv_from(&mut query).unwrap();
            assert_eq!(&query[..size], input);
            assert_eq!(&query[12..size], &super::QUERY[12..]);
            query[2..4].copy_from_slice(&[0x83, 0x80]);
            server.send_to(&query[..size], sender).unwrap();
        } else {
            let peer = self.peer.as_mut().unwrap();
            let part = &mut self.frame[self.filled..self.filled + count];
            peer.read_exact(part).unwrap();
            assert_eq!(part, &input[..count]);
            self.filled += count;
            if self.filled >= 2 {
                let size = usize::from(u16::from_be_bytes([self.frame[0], self.frame[1]]));
                assert!(self.filled <= size + 2);
                if self.filled == size + 2 {
                    heap::peer(|| {
                        let reply = answer(&self.frame[2..self.filled], self.mode, self.questions);
                        peer.write_all(&(reply.len() as u16).to_be_bytes()).unwrap();
                        peer.write_all(&reply).unwrap();
                    });
                    self.filled = 0;
                    self.questions += 1;
                }
            }
        }
        Ok(Some(count))
    }

    fn try_read(&mut self, output: &mut [u8]) -> Result<Option<usize>, NetworkError> {
        assert_ne!(self.client.wait(Operation::Ready).ready & 1, 0);
        let limit = if self.udp.is_some() {
            output.len()
        } else {
            output.len().min(13)
        };
        let read = self.client.call(Operation::Read, &[], &mut output[..limit]);
        assert_eq!(read.status, Status::Complete);
        assert!((1..=limit).contains(&(read.count as usize)));
        Ok(Some(read.count as usize))
    }

    fn fallback(&mut self) -> Result<bool, NetworkError> {
        drop(self.udp.take().unwrap());
        let owner = self.client.key;
        self.client.purpose = Purpose::DnsTcp;
        assert_eq!(
            self.client.control(Operation::DnsTcpFallback),
            Status::Complete
        );
        assert!(owner == self.client.key);
        Ok(true)
    }
}

pub(super) fn exercise(
    client: &mut Client,
    listener: &TcpListener,
    mode: i32,
) -> (TcpStream, Option<Ipv4Addr>) {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap();
    runtime.block_on(async {
        let server = listener.local_addr().unwrap();
        let (network, expected) = if mode >= 15 {
            ("127.0.0.0/8", IpAddr::V4(Ipv4Addr::LOCALHOST))
        } else {
            ("192.0.2.0/24", IpAddr::V4(Ipv4Addr::new(192, 0, 2, 1)))
        };
        let mut selected = None;
        let mut exchange = packets::Framed::bind(
            Loopback {
                udp: Some(UdpSocket::bind(server).unwrap()),
                frame: [0; 514],
                filled: 0,
                client,
                listener,
                mode,
                questions: 0,
                peer: None,
            },
            server,
        );
        heap::resolver(|| {
            let resolver = Resolver::new(
                format!("{HOST}."),
                server,
                120,
                AddressPolicy {
                    networks: vec![network.parse().unwrap()],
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
                if !matches!(mode, 11 | 18) || *cause != NetworkError::PermissionDenied {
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
                    std::process::exit(code + exchange.io.questions.min(9) as i32);
                }
            }
            if matches!(mode, 11 | 18) {
                assert_eq!(first.unwrap_err(), NetworkError::PermissionDenied);
                assert_eq!(resolver.usage().cached_answers, 0);
            } else {
                let first = first.unwrap();
                assert!(first.answers.iter().eq([expected]));
                assert_eq!(resolver.usage().cached_answers, 1);
                let second = lookup().unwrap();
                assert_eq!(second.valid_until, first.valid_until);
                assert!(second.answers.iter().eq([expected]));
                if let Some(IpAddr::V4(address)) = second.answers.iter().next() {
                    selected = Some(address);
                };
            }
            assert_eq!(owners, 1);
            assert_eq!(
                exchange.io.questions,
                match mode {
                    11 | 18 => 1,
                    12 | 15..=17 | 19 | 20 => 3,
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
        (exchange.io.peer.unwrap(), selected)
    })
}
