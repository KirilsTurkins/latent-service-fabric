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
    if mode == "peek" {
        return peek_exchange(socket);
    }
    if mode == "shutdown-both" {
        let mut alias = socket.try_clone()?;
        socket.write_all(b"pi")?;
        alias.write_all(b"ng")?;
        alias.shutdown(Shutdown::Both)?;
        let mut byte = [0; 1];
        if socket.read(&mut byte)? != 0
            || alias.peek(&mut byte)? != 0
            || socket.read_vectored(&mut [io::IoSliceMut::new(&mut byte)])? != 0
            || alias.write(b"x").unwrap_err().kind() != ErrorKind::BrokenPipe
            || socket
                .write_vectored(&[io::IoSlice::new(b"y")])
                .unwrap_err()
                .kind()
                != ErrorKind::BrokenPipe
        {
            return Err(io::Error::other("shutdown did not reach both handles"));
        }
        return Ok(String::from("both directions closed"));
    }
    if mode == "clones" || mode == "last-drop" {
        return shared_handles(socket, mode == "last-drop");
    }
    if mode == "nonblocking" || mode == "nonblocking-eof" {
        return nonblocking_handles(socket, mode == "nonblocking-eof");
    }
    if mode == "vectored" || mode == "vectored-nonblocking" {
        return vectored_exchange(socket, mode == "vectored-nonblocking");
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

fn peek_exchange(mut original: TcpStream) -> io::Result<String> {
    let mut alias = original.try_clone()?;
    original.write_all(b"pi")?;
    alias.write_all(b"ng")?;
    original.shutdown(Shutdown::Write)?;
    let mut first = [0; 4];
    let size = original.peek(&mut first)?;
    let mut one = [0; 1];
    if size == 0 || first[..size] != b"pong"[..size] || alias.peek(&mut one)? != 1 || one != *b"p" {
        return Err(io::Error::other("peek changed the response"));
    }
    let mut reply = [0; 4];
    let mut slices = [
        io::IoSliceMut::new(&mut []),
        io::IoSliceMut::new(&mut reply[..1]),
    ];
    if original.read_vectored(&mut slices)? != 1 || alias.peek(&mut one)? != 1 || one != *b"o" {
        return Err(io::Error::other("peek lost the next byte"));
    }
    drop(original);
    alias.read_exact(&mut reply[1..])?;
    if reply != *b"pong" || alias.peek(&mut one)? != 0 || alias.read(&mut one)? != 0 {
        return Err(io::Error::other("peek changed the final bytes or EOF"));
    }
    Ok(String::from("peeked pong"))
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

fn nonblocking_handles(mut original: TcpStream, eof_only: bool) -> io::Result<String> {
    let mut alias = original.try_clone()?;
    alias.set_nonblocking(true)?;
    let mut byte = [0; 1];
    // The peer waits for the request and its FIN before sending any bytes.
    // The other handle shares the mode even with a configured blocking timeout.
    if alias.peek(&mut byte).unwrap_err().kind() != ErrorKind::WouldBlock
        || original.read(&mut byte).unwrap_err().kind() != ErrorKind::WouldBlock
    {
        return Err(io::Error::other(
            "a pending nonblocking read had the wrong outcome",
        ));
    }
    alias.write_all(b"pi")?;
    original.write_all(b"ng")?;
    original.shutdown(Shutdown::Write)?;
    original.set_nonblocking(false)?;
    if !eof_only {
        alias.read_exact(&mut byte)?;
        if byte != *b"p" {
            return Err(io::Error::other(
                "nonblocking stream lost its response prefix",
            ));
        }
        original.set_nonblocking(true)?;
        let mut tail = [0; 3];
        let mut received = 0;
        for _ in 0..32 {
            match alias.read(&mut tail[received..]) {
                Ok(0) => break,
                Ok(n) => {
                    received += n;
                    if received == tail.len() {
                        break;
                    }
                }
                Err(error) if error.kind() == ErrorKind::WouldBlock => continue,
                Err(error) => return Err(error),
            }
        }
        if received != tail.len() || tail != *b"ong" {
            return Err(io::Error::other(
                "nonblocking stream lost its response suffix",
            ));
        }
        original.set_nonblocking(false)?;
    }
    if alias.read(&mut byte)? != 0 {
        return Err(io::Error::other("expected peer EOF in blocking mode"));
    }
    alias.set_nonblocking(true)?;
    if original.read(&mut byte)? != 0 {
        return Err(io::Error::other("nonblocking read lost peer EOF"));
    }
    Ok(String::from(if eof_only {
        "nonblocking EOF"
    } else {
        "nonblocking pong"
    }))
}

fn vectored_exchange(mut socket: TcpStream, probe_nonblocking: bool) -> io::Result<String> {
    let mut reader = socket.try_clone()?;
    if reader.read_vectored(&mut [io::IoSliceMut::new(&mut [])])? != 0
        || socket.write_vectored(&[io::IoSlice::new(&[])])? != 0
    {
        return Err(io::Error::other("empty vectors transferred bytes"));
    }
    if probe_nonblocking {
        socket.set_nonblocking(true)?;
        let mut first = [0xaa];
        let mut second = [0xbb];
        let mut buffers = [
            io::IoSliceMut::new(&mut first),
            io::IoSliceMut::new(&mut second),
        ];
        let error = reader.read_vectored(&mut buffers).unwrap_err();
        if error.kind() != ErrorKind::WouldBlock || first != [0xaa] || second != [0xbb] {
            return Err(io::Error::other("pending vectored read changed the output"));
        }
        reader.set_nonblocking(false)?;
    }

    let payload: Vec<u8> = (0..16_403).map(|i| (i % 251) as u8).collect();
    let mut send = [
        io::IoSlice::new(&[]),
        io::IoSlice::new(&payload[..3]),
        io::IoSlice::new(&[]),
        io::IoSlice::new(&payload[3..16_400]),
        io::IoSlice::new(&payload[16_400..]),
    ];
    let mut pending = &mut send[..];
    let mut sent = 0;
    while sent < payload.len() {
        let count = socket.write_vectored(pending)?;
        if count == 0 || (sent == 0 && count <= 3) {
            return Err(io::Error::other(
                "vectored write did not span the first slice",
            ));
        }
        io::IoSlice::advance_slices(&mut pending, count);
        sent += count;
    }
    socket.shutdown(Shutdown::Write)?;

    let mut output = vec![0xff; payload.len() + 3];
    let (prefix, suffix) = output.split_at_mut(2);
    let mut receive = [
        io::IoSliceMut::new(&mut []),
        io::IoSliceMut::new(prefix),
        io::IoSliceMut::new(&mut []),
        io::IoSliceMut::new(suffix),
    ];
    let mut available = &mut receive[..];
    let mut read = 0;
    loop {
        let count = reader.read_vectored(available)?;
        if count == 0 {
            break;
        }
        io::IoSliceMut::advance_slices(&mut available, count);
        read += count;
    }
    if read != payload.len() || output[..read] != payload || output[read..] != [0xff; 3] {
        return Err(io::Error::other(
            "vectored response or untouched suffix differed",
        ));
    }
    Ok(format!("vectored {read}"))
}
