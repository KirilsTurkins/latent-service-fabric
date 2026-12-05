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
    let limit = Duration::from_secs(2);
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
    if mode == "clones" || mode == "last-drop" {
        return shared_handles(socket, mode == "last-drop");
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
    if mode == "timeout" {
        socket.set_read_timeout(Some(Duration::from_millis(80)))?;
    }
    let mut first = [0; 2];
    socket.read_exact(&mut first)?;
    let mut rest = Vec::new();
    socket.read_to_end(&mut rest)?;
    if first != *b"po" || rest != b"ng" {
        return Err(io::Error::other("unexpected response"));
    }
    Ok(String::from("pong"))
}

fn shared_handles(original: TcpStream, last_drop: bool) -> io::Result<String> {
    let mut first = original.try_clone()?;
    let mut second = first.try_clone()?;
    let timeout = Some(Duration::from_secs(1));
    first.set_read_timeout(timeout)?;
    second.set_write_timeout(None)?;
    if original.read_timeout()? != timeout
        || original.write_timeout()?.is_some()
        || second.read_timeout()? != timeout
        || first.peer_addr()? != second.peer_addr()?
    {
        return Err(io::Error::other(
            "cloned handles lost shared socket options",
        ));
    }
    drop(original);
    first.write_all(b"pi")?;
    second.write_all(b"ng")?;
    if last_drop {
        drop(first);
        drop(second);
        return Ok(String::from("last handle closed"));
    }
    first.shutdown(Shutdown::Write)?;
    let mut reply = [0; 4];
    second.read_exact(&mut reply[..2])?;
    first.read_exact(&mut reply[2..])?;
    drop(first);
    if reply != *b"pong" || second.read(&mut [0])? != 0 {
        return Err(io::Error::other("cloned readers lost bytes or EOF"));
    }
    Ok(String::from("shared pong"))
}
