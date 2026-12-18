//! An outside application library using only the ordinary Rust resolver and sockets.
use std::io::{self, ErrorKind, Read, Write};
use std::net::{Ipv4Addr, Shutdown, SocketAddr, TcpStream, ToSocketAddrs};
use std::time::Duration;

pub fn exchange(port: u16, mode: &str) -> io::Result<String> {
    let expected = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut socket = match mode {
        "native" => TcpStream::connect(("localhost", port))?,
        "literal" => TcpStream::connect(expected)?,
        "echo" => TcpStream::connect(("harbor.test", port))?,
        _ => {
            let mut addresses = format!("harbor.test:{port}").to_socket_addrs()?;
            let addr = addresses.next().ok_or(ErrorKind::AddrNotAvailable)?;
            if addr != expected || addresses.next().is_some() {
                return Err(io::Error::other("unexpected DNS result"));
            }
            if mode == "timeout" {
                TcpStream::connect_timeout(&addr, Duration::from_secs(1))?
            } else if mode == "other-port" {
                TcpStream::connect((addr.ip(), port ^ 1))?
            } else if mode == "other-address" {
                TcpStream::connect((Ipv4Addr::new(127, 0, 0, 2), port))?
            } else {
                TcpStream::connect(addr)?
            }
        }
    };
    if socket.peer_addr()? != expected {
        return Err(io::Error::other("unexpected peer"));
    }
    socket.write_all(b"ping")?;
    socket.shutdown(Shutdown::Write)?;
    let mut reply = [0; 4];
    socket.read_exact(&mut reply)?;
    if mode == "copy"
        && TcpStream::connect(expected).unwrap_err().kind() != ErrorKind::QuotaExceeded
    {
        return Err(io::Error::other("reused address reference"));
    }
    String::from_utf8(reply.to_vec()).map_err(io::Error::other)
}
