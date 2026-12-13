// SPDX-License-Identifier: MIT OR Apache-2.0
// Rust 1.97.1 std platform implementation for the explicit TCP profiles.
use crate::any::Any;
use crate::collections::VecDeque;
use crate::sync::Arc;
use crate::sync::atomic::{AtomicBool, AtomicU32, Ordering};

// The pinned SDK bridge and this sysroot use the same Rust compiler and ABI.
// Only the bridge constructs or downcasts this connection owner.
type Owner = dyn Any + Send + Sync;
unsafe extern "Rust" {
    safe fn __lsf_std_tcp_lookup_v1(host: &str, port: u16) -> io::Result<SocketAddr>;
    safe fn __lsf_std_tcp_connect_v1(
        addr: SocketAddr,
        timeout: Option<u32>,
    ) -> io::Result<Box<Owner>>;
    safe fn __lsf_std_tcp_read_v1(
        owner: &Owner,
        bytes: &mut [u8],
        timeout: Option<u32>,
    ) -> io::Result<usize>;
    safe fn __lsf_std_tcp_write_v1(
        owner: &Owner,
        bytes: &[u8],
        timeout: Option<u32>,
    ) -> io::Result<usize>;
    safe fn __lsf_std_tcp_read_vectored_v1(
        owner: &Owner,
        buffers: &mut [IoSliceMut<'_>],
        timeout: Option<u32>,
    ) -> io::Result<usize>;
    safe fn __lsf_std_tcp_write_vectored_v1(
        owner: &Owner,
        buffers: &[IoSlice<'_>],
        timeout: Option<u32>,
    ) -> io::Result<usize>;
    safe fn __lsf_std_tcp_set_nonblocking_v1(owner: &Owner, nonblocking: bool) -> io::Result<()>;
    safe fn __lsf_std_tcp_shutdown_send_v1(owner: &Owner) -> io::Result<()>;
    safe fn __lsf_std_tcp_shutdown_both_v1(owner: &Owner) -> io::Result<()>;
}

pub struct LookupHost(Option<SocketAddr>);

impl Iterator for LookupHost {
    type Item = SocketAddr;

    fn next(&mut self) -> Option<SocketAddr> {
        self.0.take()
    }
}

pub fn lookup_host(host: &str, port: u16) -> io::Result<LookupHost> {
    __lsf_std_tcp_lookup_v1(host, port).map(|address| LookupHost(Some(address)))
}

pub struct TcpStream {
    shared: Arc<SharedSocket>,
}

// Duplicated std handles refer to the same connection and socket options.
// Dropping the final handle releases the bridge owner and closes the stream.
struct SharedSocket {
    owner: Box<Owner>,
    remote: SocketAddr,
    read_millis: AtomicU32,
    write_millis: AtomicU32,
    closed: AtomicBool,
    // The stream ABI delivers a chunk once. Keep only the unread prefix
    // returned by peek in guest memory, shared by every cloned reader.
    prefix: crate::sync::Mutex<VecDeque<u8>>,
}

fn millis(timeout: Duration) -> io::Result<u32> {
    let count = timeout.as_nanos().div_ceil(1_000_000);
    u32::try_from(count)
        .ok()
        .filter(|v| *v != 0)
        .ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                "TCP timeout outside the supported millisecond range",
            )
        })
}

fn timeout_value(value: &AtomicU32) -> Option<u32> {
    let ms = value.load(Ordering::Relaxed);
    (ms != 0).then_some(ms)
}

impl TcpStream {
    fn open(remote: &SocketAddr, timeout: Option<u32>) -> io::Result<Self> {
        if !remote.is_ipv4() {
            return unsupported();
        }
        let owner = __lsf_std_tcp_connect_v1(*remote, timeout)?;
        Ok(Self {
            shared: Arc::new(SharedSocket {
                owner,
                remote: *remote,
                read_millis: AtomicU32::new(0),
                write_millis: AtomicU32::new(0),
                closed: AtomicBool::new(false),
                prefix: crate::sync::Mutex::new(VecDeque::new()),
            }),
        })
    }

    pub fn connect<A: ToSocketAddrs>(addr: A) -> io::Result<Self> {
        super::each_addr(addr, |remote| Self::open(remote, None))
    }

    pub fn connect_timeout(addr: &SocketAddr, timeout: Duration) -> io::Result<Self> {
        Self::open(addr, Some(millis(timeout)?))
    }

    pub fn set_read_timeout(&self, value: Option<Duration>) -> io::Result<()> {
        self.shared.read_millis.store(
            value.map(millis).transpose()?.unwrap_or(0),
            Ordering::Relaxed,
        );
        Ok(())
    }

    pub fn set_write_timeout(&self, value: Option<Duration>) -> io::Result<()> {
        self.shared.write_millis.store(
            value.map(millis).transpose()?.unwrap_or(0),
            Ordering::Relaxed,
        );
        Ok(())
    }

    pub fn read_timeout(&self) -> io::Result<Option<Duration>> {
        Ok(timeout_value(&self.shared.read_millis).map(|ms| Duration::from_millis(u64::from(ms))))
    }

    pub fn write_timeout(&self) -> io::Result<Option<Duration>> {
        Ok(timeout_value(&self.shared.write_millis).map(|ms| Duration::from_millis(u64::from(ms))))
    }

    pub fn read(&self, buf: &mut [u8]) -> io::Result<usize> {
        if buf.is_empty() || self.shared.closed.load(Ordering::Acquire) {
            return Ok(0);
        }
        let mut prefix = self.prefix()?;
        if !prefix.is_empty() {
            return io::Read::read(&mut *prefix, buf);
        }
        __lsf_std_tcp_read_v1(
            &*self.shared.owner,
            buf,
            timeout_value(&self.shared.read_millis),
        )
    }

    pub fn read_buf(&self, buf: BorrowedCursor<'_>) -> io::Result<()> {
        io::default_read_buf(|bytes| self.read(bytes), buf)
    }

    pub fn read_vectored(&self, bufs: &mut [IoSliceMut<'_>]) -> io::Result<usize> {
        if self.shared.closed.load(Ordering::Acquire) {
            return Ok(0);
        }
        let mut prefix = self.prefix()?;
        if !prefix.is_empty() {
            return io::Read::read_vectored(&mut *prefix, bufs);
        }
        __lsf_std_tcp_read_vectored_v1(
            &*self.shared.owner,
            bufs,
            timeout_value(&self.shared.read_millis),
        )
    }

    pub fn is_read_vectored(&self) -> bool {
        true
    }

    pub fn write(&self, buf: &[u8]) -> io::Result<usize> {
        if buf.is_empty() {
            return Ok(0);
        }
        if self.shared.closed.load(Ordering::Acquire) {
            return Err(io::ErrorKind::BrokenPipe.into());
        }
        __lsf_std_tcp_write_v1(
            &*self.shared.owner,
            buf,
            timeout_value(&self.shared.write_millis),
        )
    }

    pub fn write_vectored(&self, bufs: &[IoSlice<'_>]) -> io::Result<usize> {
        if self.shared.closed.load(Ordering::Acquire) {
            return if bufs.iter().all(|buf| buf.is_empty()) {
                Ok(0)
            } else {
                Err(io::ErrorKind::BrokenPipe.into())
            };
        }
        __lsf_std_tcp_write_vectored_v1(
            &*self.shared.owner,
            bufs,
            timeout_value(&self.shared.write_millis),
        )
    }

    pub fn is_write_vectored(&self) -> bool {
        true
    }
    pub fn peer_addr(&self) -> io::Result<SocketAddr> {
        Ok(self.shared.remote)
    }

    pub fn shutdown(&self, how: Shutdown) -> io::Result<()> {
        if self.shared.closed.load(Ordering::Acquire) {
            return Err(io::ErrorKind::NotConnected.into());
        }
        match how {
            Shutdown::Write => __lsf_std_tcp_shutdown_send_v1(&*self.shared.owner),
            Shutdown::Both => {
                let mut prefix = self.prefix()?;
                __lsf_std_tcp_shutdown_both_v1(&*self.shared.owner)?;
                *prefix = VecDeque::new();
                self.shared.closed.store(true, Ordering::Release);
                Ok(())
            }
            Shutdown::Read => unsupported(),
        }
    }

    pub fn set_nonblocking(&self, nonblocking: bool) -> io::Result<()> {
        __lsf_std_tcp_set_nonblocking_v1(&*self.shared.owner, nonblocking)
    }

    pub fn socket_addr(&self) -> io::Result<SocketAddr> {
        unsupported()
    }
    // These profiles run in an unshared Store. Never block a reentrant
    // caller on another reader while the synchronous bridge is suspended.
    fn prefix(&self) -> io::Result<crate::sync::MutexGuard<'_, VecDeque<u8>>> {
        self.shared.prefix.try_lock().map_err(|error| match error {
            crate::sync::TryLockError::WouldBlock => io::ErrorKind::WouldBlock.into(),
            crate::sync::TryLockError::Poisoned(_) => io::ErrorKind::InvalidData.into(),
        })
    }

    pub fn peek(&self, buf: &mut [u8]) -> io::Result<usize> {
        if buf.is_empty() || self.shared.closed.load(Ordering::Acquire) {
            return Ok(0);
        }
        let mut prefix = self.prefix()?;
        if prefix.is_empty() {
            // The bridge caps every single transfer at 16 KiB, including
            // nonblocking reads. An error never publishes a partial prefix.
            let count = __lsf_std_tcp_read_v1(
                &*self.shared.owner,
                buf,
                timeout_value(&self.shared.read_millis),
            )?;
            prefix.extend(&buf[..count]);
            Ok(count)
        } else {
            let count = buf.len().min(prefix.len());
            buf[..count].copy_from_slice(&prefix.make_contiguous()[..count]);
            Ok(count)
        }
    }
    pub fn duplicate(&self) -> io::Result<Self> {
        Ok(Self {
            shared: Arc::clone(&self.shared),
        })
    }
    pub fn set_linger(&self, _: Option<Duration>) -> io::Result<()> {
        unsupported()
    }
    pub fn linger(&self) -> io::Result<Option<Duration>> {
        unsupported()
    }
    pub fn set_keepalive(&self, _: bool) -> io::Result<()> {
        unsupported()
    }
    pub fn keepalive(&self) -> io::Result<bool> {
        unsupported()
    }
    pub fn set_nodelay(&self, _: bool) -> io::Result<()> {
        unsupported()
    }
    pub fn nodelay(&self) -> io::Result<bool> {
        unsupported()
    }
    pub fn set_ttl(&self, _: u32) -> io::Result<()> {
        unsupported()
    }
    pub fn ttl(&self) -> io::Result<u32> {
        unsupported()
    }
    pub fn take_error(&self) -> io::Result<Option<io::Error>> {
        unsupported()
    }
}

impl fmt::Debug for TcpStream {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("TcpStream")
            .field("peer", &self.shared.remote)
            .finish_non_exhaustive()
    }
}
