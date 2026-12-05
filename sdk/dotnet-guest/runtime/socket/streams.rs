use crate::latent::{network::streams as v1, network_nonblocking::streams as v2};
use crate::{
    io,
    poll::Pollable,
    quota::Slot,
    tcp::{self, Error},
};
use std::{
    cell::{Cell, RefCell},
    rc::Rc,
};

const WINDOW: usize = 16 * 1024;
type WasiError = io::streams::StreamError;

pub struct StreamFailure {
    _slot: Slot,
}
fn failed() -> WasiError {
    WasiError::LastOperationFailed(io::error::Error::new(StreamFailure { _slot: Slot::new() }))
}

struct Pending {
    bytes: Vec<u8>,
    written: usize,
}

pub struct Session {
    pub connection: v1::Connection,
    pub eof: Cell<bool>,
    send_closed: Cell<bool>,
    failed_write: Cell<Option<Error>>,
    sending: Cell<bool>,
    pending: RefCell<Option<Pending>>,
}

struct Writing<'a>(&'a Cell<bool>);
impl Drop for Writing<'_> {
    fn drop(&mut self) {
        self.0.set(false);
    }
}

impl Session {
    pub fn new(connection: v1::Connection) -> Self {
        Self {
            connection,
            eof: Cell::new(false),
            send_closed: Cell::new(false),
            failed_write: Cell::new(None),
            sending: Cell::new(false),
            pending: RefCell::new(None),
        }
    }
    pub fn pending(&self) -> bool {
        self.sending.get() || self.pending.borrow().is_some()
    }
    pub fn output_ready(&self) -> bool {
        self.send_closed.get() || self.failed_write.get().is_some() || !self.pending()
    }
    /// Keep a short send's suffix and freeze the original terminal outcome before returning.
    pub fn progress(&self, block: bool) -> Result<(), Error> {
        if let Some(error) = self.failed_write.get() {
            return Err(error);
        }
        if self.sending.replace(true) {
            return Err(Error::ConcurrencyConflict);
        }
        let _entered = Writing(&self.sending);
        let Some(mut pending) = self.pending.take() else {
            return Ok(());
        };
        while pending.written < pending.bytes.len() {
            let suffix = &pending.bytes[pending.written..];
            let result = if block {
                v1::write(&self.connection, suffix, None).map(Some)
            } else {
                v2::try_write(&self.connection, suffix).map(|result| match result {
                    v2::WriteResult::Written(count) => Some(count),
                    v2::WriteResult::WouldBlock => None,
                })
            };
            match result {
                Ok(Some(n)) if n > 0 && n as usize <= suffix.len() => pending.written += n as usize,
                Ok(None) => {
                    self.pending.replace(Some(pending));
                    return Ok(());
                }
                other => {
                    let failure = match other {
                        Err(e) => tcp::error(&e),
                        _ => Error::Unknown,
                    };
                    self.failed_write.set(Some(failure));
                    return Err(failure);
                }
            }
            if !block && pending.written < pending.bytes.len() {
                self.pending.replace(Some(pending));
                return Ok(());
            }
        }
        Ok(())
    }
    pub fn shutdown(&self, how: v1::ShutdownMode) -> Result<(), Error> {
        let send = matches!(how, v1::ShutdownMode::Send | v1::ShutdownMode::Both);
        let receive = matches!(how, v1::ShutdownMode::Receive | v1::ShutdownMode::Both);
        if send {
            self.progress(true)?;
        }
        v1::shutdown(&self.connection, how).map_err(|e| tcp::error(&e))?;
        if send {
            self.send_closed.set(true);
        }
        if receive {
            self.eof.set(true);
        }
        Ok(())
    }
}

pub struct Input {
    socket: Option<Rc<Session>>,
    _slot: Slot,
}
impl Input {
    pub fn closed() -> Self {
        Self {
            socket: None,
            _slot: Slot::new(),
        }
    }
    pub fn socket(s: Rc<Session>) -> io::streams::InputStream {
        io::streams::InputStream::new(Self {
            socket: Some(s),
            _slot: Slot::new(),
        })
    }
    fn receive(&self, len: u64, block: bool) -> Result<Vec<u8>, WasiError> {
        if len == 0 {
            return Ok(Vec::new());
        }
        let s = self.socket.as_ref().ok_or(WasiError::Closed)?;
        if s.eof.get() {
            return Err(WasiError::Closed);
        }
        s.progress(block).map_err(|_| failed())?;
        let limit = len.min(WINDOW as u64) as u32;
        let chunk = if block {
            v1::read(&s.connection, limit, None).map_err(|_| failed())?
        } else {
            match v2::try_read(&s.connection, limit).map_err(|_| failed())? {
                v2::ReadResult::Bytes(chunk) => Some(chunk),
                v2::ReadResult::WouldBlock => return Ok(Vec::new()),
                v2::ReadResult::Eof => None,
            }
        };
        let Some(chunk) = chunk else {
            s.eof.set(true);
            return Err(WasiError::Closed);
        };
        let data = v1::chunk_bytes(&chunk).map_err(|_| failed())?;
        if data.is_empty() || data.len() > limit as usize {
            return Err(failed());
        }
        Ok(data)
    }
}
impl io::streams::GuestInputStream for Input {
    fn read(&self, len: u64) -> Result<Vec<u8>, WasiError> {
        self.receive(len, false)
    }
    fn blocking_read(&self, len: u64) -> Result<Vec<u8>, WasiError> {
        self.receive(len, true)
    }
    fn subscribe(&self) -> io::poll::Pollable {
        self.socket
            .as_ref()
            .map_or_else(Pollable::closed, |s| Pollable::input(s.clone()))
    }
}

pub struct Output {
    socket: Option<Rc<Session>>,
    permit: Cell<usize>,
    _slot: Slot,
}
impl Output {
    pub fn stdout() -> Self {
        Self {
            socket: None,
            permit: Cell::new(0),
            _slot: Slot::new(),
        }
    }
    pub fn stderr() -> Self {
        Self::stdout()
    }
    pub fn socket(s: Rc<Session>) -> io::streams::OutputStream {
        io::streams::OutputStream::new(Self {
            socket: Some(s),
            permit: Cell::new(0),
            _slot: Slot::new(),
        })
    }
}
impl io::streams::GuestOutputStream for Output {
    fn check_write(&self) -> Result<u64, WasiError> {
        let s = self.socket.as_ref().ok_or(WasiError::Closed)?;
        if s.send_closed.get() {
            return Err(WasiError::Closed);
        }
        self.permit.set(0);
        s.progress(false).map_err(|_| failed())?;
        let allowance = if s.pending() { 0 } else { WINDOW };
        self.permit.set(allowance);
        Ok(allowance as u64)
    }
    fn write(&self, data: Vec<u8>) -> Result<(), WasiError> {
        let s = self.socket.as_ref().ok_or(WasiError::Closed)?;
        if s.send_closed.get() {
            return Err(WasiError::Closed);
        }
        if data.len() > self.permit.replace(0) || s.pending() {
            return Err(failed());
        }
        if data.is_empty() {
            return Ok(());
        }
        s.pending.replace(Some(Pending {
            bytes: data,
            written: 0,
        }));
        s.progress(false).map_err(|_| failed())
    }
    fn flush(&self) -> Result<(), WasiError> {
        self.permit.set(0);
        self.socket
            .as_ref()
            .ok_or(WasiError::Closed)?
            .progress(false)
            .map_err(|_| failed())
    }
    fn blocking_flush(&self) -> Result<(), WasiError> {
        self.permit.set(0);
        self.socket
            .as_ref()
            .ok_or(WasiError::Closed)?
            .progress(true)
            .map_err(|_| failed())
    }
    fn subscribe(&self) -> io::poll::Pollable {
        self.socket
            .as_ref()
            .map_or_else(Pollable::closed, |s| Pollable::output(s.clone()))
    }
}
