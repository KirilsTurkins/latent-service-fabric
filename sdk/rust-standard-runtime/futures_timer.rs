// SPDX-License-Identifier: MIT OR Apache-2.0
//! Maintained selected-target Delay implementation. The captured upstream crate
//! keeps its ordinary public API; host builds and wasm-bindgen keep upstream.
use std::convert::TryFrom;
use std::fmt;
use std::future::Future;
use std::pin::Pin;
use std::task::{Context, Poll, Waker};
use std::time::Duration;

#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
struct Handle {
    generation: u64,
    service: u64,
    serial: u64,
}
impl Handle {
    fn valid(self) -> bool {
        self.generation != 0 && self.service != 0 && self.serial != 0
    }
}
#[repr(C)]
struct Reply {
    status: u32,
    readiness: u32,
    handle: Handle,
}
impl Reply {
    fn empty() -> Self {
        Self {
            status: u32::MAX,
            readiness: u32::MAX,
            handle: Handle {
                generation: 0,
                service: 0,
                serial: 0,
            },
        }
    }
    fn validate(&self) {
        assert!(self.status <= 7, "invalid selected timer status");
        if self.status == 0 {
            assert!(
                self.handle.valid() && self.readiness <= 2,
                "invalid selected timer success"
            );
        } else {
            assert_eq!(self.readiness, 0, "invalid selected timer error readiness");
            assert!(
                self.handle.generation == 0 && self.handle.service == 0 && self.handle.serial == 0,
                "selected timer error returned an owner"
            );
        }
    }
}

enum State {
    Ready,
    Live(Handle),
    Failed,
}

/// A future which completes after the requested duration has elapsed.
///
/// This selected profile uses the maintained activation-local timer driver.
/// Native and wasm-bindgen configurations retain the published implementation.
/// Timers are invocation-local, bounded by original activation limits, and do
/// not grant networking, durable scheduling or a process-global runtime.
pub struct Delay {
    state: State,
}

impl Delay {
    /// Creates a delay. A zero duration requires no driver, allocation or owner.
    /// Unsupported ranges and refused admission create an inert delay whose
    /// poll panics, as for the published crate's unavailable timer service.
    pub fn new(duration: Duration) -> Self {
        if duration.is_zero() {
            return Self {
                state: State::Ready,
            };
        }
        let Ok(nanos) = u64::try_from(duration.as_nanos()) else {
            return Self {
                state: State::Failed,
            };
        };
        let mut reply = Reply::empty();
        unsafe { __lsf_rust_timer_create(nanos, &mut reply) };
        reply.validate();
        Self {
            state: if reply.status == 0 {
                assert_eq!(reply.readiness, 0);
                State::Live(reply.handle)
            } else {
                State::Failed
            },
        }
    }

    /// Rearms this delay relative to the call, including after completion.
    /// Refusal invalidates the delay instead of silently reporting elapsed time.
    pub fn reset(&mut self, duration: Duration) {
        let old = std::mem::replace(&mut self.state, State::Failed);
        match old {
            State::Failed => {} // an unavailable published Delay stays inert
            State::Ready => *self = Self::new(duration),
            State::Live(handle) => {
                let Ok(nanos) = u64::try_from(duration.as_nanos()) else {
                    cancel(handle);
                    return;
                };
                let mut reply = Reply::empty();
                unsafe {
                    __lsf_rust_timer_reset(
                        handle.generation,
                        handle.service,
                        handle.serial,
                        nanos,
                        &mut reply,
                    )
                };
                reply.validate();
                if reply.status == 0 {
                    assert!(reply.handle == handle && reply.readiness == 0);
                    self.state = State::Live(handle);
                } else {
                    cancel(handle);
                }
            }
        }
    }
}

impl Future for Delay {
    type Output = ();
    fn poll(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<()> {
        match self.state {
            State::Ready => Poll::Ready(()),
            State::Failed => panic!("timer has gone away"),
            State::Live(handle) => {
                let mut reply = Reply::empty();
                unsafe {
                    __lsf_rust_timer_poll(
                        handle.generation,
                        handle.service,
                        handle.serial,
                        (cx.waker() as *const Waker).cast(),
                        &mut reply,
                    )
                };
                reply.validate();
                assert_eq!(reply.status, 0, "selected timer poll refused");
                assert!(reply.handle == handle, "selected timer changed identity");
                match reply.readiness {
                    0 => Poll::Pending,
                    1 => Poll::Ready(()),
                    2 => panic!("timer has gone away"),
                    _ => unreachable!(),
                }
            }
        }
    }
}

fn cancel(handle: Handle) {
    let mut reply = Reply::empty();
    unsafe {
        __lsf_rust_timer_cancel(handle.generation, handle.service, handle.serial, &mut reply)
    };
    reply.validate();
    assert_eq!(reply.status, 0, "selected timer cancellation refused");
    assert!(reply.handle == handle && reply.readiness == 0);
}
impl Drop for Delay {
    fn drop(&mut self) {
        if let State::Live(handle) = std::mem::replace(&mut self.state, State::Failed) {
            cancel(handle);
        }
    }
}
impl fmt::Debug for Delay {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.debug_struct("Delay").finish()
    }
}

unsafe extern "C" {
    fn __lsf_rust_timer_create(nanos: u64, out: *mut Reply);
    fn __lsf_rust_timer_poll(
        generation: u64,
        service: u64,
        serial: u64,
        waker: *const (),
        out: *mut Reply,
    );
    fn __lsf_rust_timer_reset(
        generation: u64,
        service: u64,
        serial: u64,
        nanos: u64,
        out: *mut Reply,
    );
    fn __lsf_rust_timer_cancel(generation: u64, service: u64, serial: u64, out: *mut Reply);
}
