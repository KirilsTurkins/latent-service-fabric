// SPDX-License-Identifier: MIT OR Apache-2.0
//! Closed guest-local symbols used by the captured futures-timer port. These
//! are defined Core functions, not ambient host imports. Full private-call and
//! pointer-origin authentication remains a separate compiler qualification gate.
use super::timer_driver::{self as driver, Handle};
use super::timer_registry::Readiness;
use crate::io;
use crate::task::Waker;

#[repr(C)]
pub(crate) struct Reply {
    status: u32,
    readiness: u32,
    handle: Handle,
}
impl Reply {
    fn success(handle: Handle, readiness: u32) -> Self {
        Self {
            status: 0,
            readiness,
            handle,
        }
    }
    fn error(error: io::Error) -> Self {
        let status = match error.kind() {
            io::ErrorKind::WouldBlock => 1,
            io::ErrorKind::Unsupported => 2,
            io::ErrorKind::PermissionDenied => 3,
            io::ErrorKind::Interrupted => 4,
            io::ErrorKind::TimedOut => 5,
            io::ErrorKind::InvalidInput => 6,
            io::ErrorKind::OutOfMemory => 7,
            _ => panic!("unmapped selected timer error"),
        };
        Self {
            status,
            readiness: 0,
            handle: Handle {
                generation: 0,
                service: 0,
                serial: 0,
            },
        }
    }
}
/// Validate the structural ABI boundary before accepting work or touching a
/// captured Waker. The complete compiler graph must still prove allocation
/// provenance and extent: a non-null aligned integer is not that proof.
struct Destination(*mut Reply);
impl Destination {
    unsafe fn new(out: *mut Reply) -> Self {
        assert!(
            !out.is_null() && out.is_aligned(),
            "invalid selected timer reply pointer"
        );
        Self(out)
    }
    unsafe fn write(self, result: io::Result<Reply>) {
        unsafe { self.0.write(result.unwrap_or_else(Reply::error)) };
    }
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn __lsf_rust_timer_create(nanos: u64, out: *mut Reply) {
    let destination = unsafe { Destination::new(out) };
    unsafe { destination.write(driver::create(nanos).map(|handle| Reply::success(handle, 0))) };
}

/// The pointer must be the captured port's current Context::waker, compiled
/// against this same owned std and pinned compiler. No application callback
/// registration or user-controlled byte serialization can supply this pointer.
#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn __lsf_rust_timer_poll(
    generation: u64,
    service: u64,
    serial: u64,
    waker: *const (),
    out: *mut Reply,
) {
    let destination = unsafe { Destination::new(out) };
    let handle = Handle {
        generation,
        service,
        serial,
    };
    // Reject a stale generation/key before dereferencing even the private
    // pointer. Completed/error states do not need to touch the Waker at all.
    let result = driver::readiness(handle)
        .and_then(|ready| {
            if ready != Readiness::Pending {
                return Ok(ready);
            }
            let waker = waker.cast::<Waker>();
            if waker.is_null() || !waker.is_aligned() {
                return Err(io::ErrorKind::InvalidInput.into());
            }
            // Non-null/alignment checks precede reference construction; the
            // private captured origin still supplies the live extent/lifetime.
            let waker = unsafe { &*waker };
            driver::poll(handle, waker)
        })
        .map(|ready| {
            Reply::success(
                handle,
                match ready {
                    Readiness::Pending => 0,
                    Readiness::Ready => 1,
                    Readiness::Failed => 2,
                },
            )
        });
    unsafe { destination.write(result) };
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn __lsf_rust_timer_reset(
    generation: u64,
    service: u64,
    serial: u64,
    nanos: u64,
    out: *mut Reply,
) {
    let destination = unsafe { Destination::new(out) };
    let handle = Handle {
        generation,
        service,
        serial,
    };
    unsafe { destination.write(driver::reset(handle, nanos).map(|()| Reply::success(handle, 0))) };
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn __lsf_rust_timer_cancel(
    generation: u64,
    service: u64,
    serial: u64,
    out: *mut Reply,
) {
    let destination = unsafe { Destination::new(out) };
    let handle = Handle {
        generation,
        service,
        serial,
    };
    unsafe { destination.write(driver::cancel(handle).map(|()| Reply::success(handle, 0))) };
}
