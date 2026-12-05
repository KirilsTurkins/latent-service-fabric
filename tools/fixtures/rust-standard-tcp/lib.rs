//! Ordinary std networking used unchanged by the host and guest builds.
use std::io::{self, ErrorKind, Read, Write};
use std::net::{Ipv4Addr, Shutdown, SocketAddr, TcpStream};
use std::time::Duration;

pub fn exchange(port: u16, mode: &str) -> io::Result<String> {
    let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut socket = if mode == "timeout" {
        TcpStream::connect_timeout(&addr, Duration::from_secs(1))?
    } else {
        TcpStream::connect(addr)?
    };
    if socket.peer_addr()? != addr {
        return Err(io::Error::other("unexpected remote endpoint"));
    }
    let limit = Duration::from_millis(if mode == "timeout" { 80 } else { 500 });
    socket.set_read_timeout(Some(limit))?;
    socket.set_write_timeout(Some(limit))?;
    if socket.read_timeout()? != Some(limit) || socket.write_timeout()? != Some(limit) {
        return Err(io::Error::other("unexpected socket timeouts"));
    }
    if socket
        .set_read_timeout(Some(Duration::ZERO))
        .unwrap_err()
        .kind()
        != ErrorKind::InvalidInput
    {
        return Err(io::Error::other("invalid timeout accepted"));
    }
    if mode == "windows" {
        let request: Vec<u8> = (0..16_403).map(|i| (i % 251) as u8).collect();
        socket.write_all(&request)?;
        socket.shutdown(Shutdown::Write)?;
        let mut reply = vec![0; request.len()];
        socket.read_exact(&mut reply)?;
        if reply != request || socket.read(&mut [0])? != 0 {
            return Err(io::Error::other("multi-window bytes or EOF differed"));
        }
        return Ok(format!("echoed {}", reply.len()));
    }
    socket.write_all(b"ping")?;
    socket.shutdown(Shutdown::Write)?;
    let mut first = [0; 2];
    socket.read_exact(&mut first)?;
    let mut rest = Vec::new();
    socket.read_to_end(&mut rest)?;
    if first != *b"po" || rest != b"ng" {
        return Err(io::Error::other("unexpected response"));
    }
    Ok(String::from("pong"))
}
