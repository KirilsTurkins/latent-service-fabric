// SPDX-License-Identifier: MIT OR Apache-2.0
//! Actual guest-local C ABI; explicit native host ports remain unqualified for
//! canonical execution. An independent repr(C) view checks the public wire image.
#![allow(dead_code)]
include!("timer_driver_support.rs.inc");
use std::mem::{align_of, offset_of, size_of};
use std::process::Command;
use std::rc::Rc;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Wire {
    status: u32,
    readiness: u32,
    generation: u64,
    service: u64,
    serial: u64,
}
impl Wire {
    fn handle(self) -> Handle {
        Handle {
            generation: self.generation,
            service: self.service,
            serial: self.serial,
        }
    }
    fn success(self, handle: Handle, readiness: u32) {
        assert_eq!(self.status, 0);
        assert_eq!(self.readiness, readiness);
        assert_eq!(self.handle(), handle);
    }
    fn refused(self, status: u32) {
        assert_eq!(
            self,
            Self {
                status,
                readiness: 0,
                generation: 0,
                service: 0,
                serial: 0
            }
        );
    }
}
fn invoke(call: impl FnOnce(*mut timer_bridge::Reply)) -> Wire {
    let mut area = [u64::MAX; 4];
    assert_eq!(size_of::<Wire>(), size_of::<timer_bridge::Reply>());
    assert_eq!(align_of::<Wire>(), align_of::<timer_bridge::Reply>());
    call(area.as_mut_ptr().cast());
    unsafe { ptr::read(area.as_ptr().cast::<Wire>()) }
}
fn create(nanos: u64) -> Wire {
    invoke(|out| unsafe { timer_bridge::__lsf_rust_timer_create(nanos, out) })
}
fn poll(handle: Handle, waker: *const ()) -> Wire {
    invoke(|out| unsafe {
        timer_bridge::__lsf_rust_timer_poll(
            handle.generation,
            handle.service,
            handle.serial,
            waker,
            out,
        )
    })
}
fn reset(handle: Handle, nanos: u64) -> Wire {
    invoke(|out| unsafe {
        timer_bridge::__lsf_rust_timer_reset(
            handle.generation,
            handle.service,
            handle.serial,
            nanos,
            out,
        )
    })
}
fn cancel(handle: Handle) -> Wire {
    invoke(|out| unsafe {
        timer_bridge::__lsf_rust_timer_cancel(handle.generation, handle.service, handle.serial, out)
    })
}

#[test]
fn reply_layout_and_identity_are_exactly_the_closed_scalar_abi() {
    assert_eq!(size_of::<Wire>(), 32);
    assert_eq!(align_of::<Wire>(), 8);
    assert_eq!(offset_of!(Wire, status), 0);
    assert_eq!(offset_of!(Wire, readiness), 4);
    assert_eq!(offset_of!(Wire, generation), 8);
    assert_eq!(offset_of!(Wire, service), 16);
    assert_eq!(offset_of!(Wire, serial), 24);
    assert_eq!(size_of::<Handle>(), 24);
    let installed = Installed::new();
    let reply = create(10);
    assert_eq!((reply.status, reply.readiness), (0, 0));
    let handle = reply.handle();
    assert!(handle.generation != 0 && handle.service != 0 && handle.serial != 0);
    reset(handle, 20).success(handle, 0);
    cancel(handle).success(handle, 0);
    installed.finish();
}

#[test]
fn all_original_broker_refusals_return_canonical_empty_error_images() {
    // Unavailable, PermissionDenied, ResourceExhausted, Cancelled, Deadline,
    // InvalidState and InvalidToken map onto the closed bridge error domain.
    for (original, status) in [(0, 2), (1, 3), (2, 1), (3, 4), (4, 5), (5, 6), (6, 6)] {
        let installed = Installed::new();
        deny_error(Kind::Result, original);
        create(10).refused(status);
        assert_eq!(count(Kind::Result), 0);
        assert_eq!(count(Kind::Timer), 0);
        assert_eq!(count(Kind::Task), 0);
        installed.finish();
    }
}

#[test]
fn raw_zero_creation_is_invalid_while_public_zero_delay_is_entirely_local() {
    let installed = Installed::new();
    create(0).refused(6);
    assert!(with_host(|host| host.events.is_empty()));
    let (_, waker) = waker();
    let mut delay = futures_timer::Delay::new(Duration::ZERO);
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
    assert!(with_host(|host| host.events.is_empty()));
    drop(delay);
    installed.finish();
}

#[test]
fn pending_poll_refuses_null_and_unaligned_wakers_before_reference_construction() {
    let installed = Installed::new();
    let handle = create(10).handle();
    let before = with_host(|host| host.events.len());
    poll(handle, ptr::null()).refused(6);
    poll(handle, ptr::without_provenance(1)).refused(6);
    assert_eq!(with_host(|host| host.events.len()), before);
    assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Pending);
    cancel(handle).success(handle, 0);
    installed.finish();
}

#[test]
fn stale_identity_is_rejected_before_touching_even_an_aligned_invalid_pointer() {
    let installed = Installed::new();
    let handle = create(10).handle();
    let poison = ptr::without_provenance::<()>(4096);
    for invalid in [
        Handle {
            generation: 0,
            ..handle
        },
        Handle {
            service: 0,
            ..handle
        },
        Handle {
            serial: 0,
            ..handle
        },
        Handle {
            generation: handle.generation + 1,
            ..handle
        },
        Handle {
            service: handle.service + 1,
            ..handle
        },
        Handle {
            serial: handle.serial + 1,
            ..handle
        },
    ] {
        poll(invalid, poison).refused(6);
        reset(invalid, 1).refused(6);
        cancel(invalid).refused(6);
    }
    assert_eq!(count(Kind::Result), 1);
    assert_eq!(count(Kind::Timer), 1);
    cancel(handle).success(handle, 0);
    poll(handle, poison).refused(6);
    installed.finish();
}

#[test]
fn completed_poll_uses_no_waker_pointer_or_new_native_admission() {
    let installed = Installed::new();
    let handle = create(10).handle();
    drive_all();
    let before = with_host(|host| host.events.len());
    poll(handle, ptr::null()).success(handle, 1);
    poll(handle, ptr::without_provenance(1)).success(handle, 1);
    poll(handle, ptr::without_provenance(4096)).success(handle, 1);
    assert_eq!(with_host(|host| host.events.len()), before);
    cancel(handle).success(handle, 0);
    installed.finish();
}

#[test]
fn successful_pending_poll_clones_current_waker_and_elapsed_poll_keeps_identity() {
    let installed = Installed::new();
    let handle = create(7).handle();
    let (observed, waker) = waker();
    poll(handle, (&waker as *const Waker).cast()).success(handle, 0);
    assert_eq!(observed.cloned.get(), 1);
    drive_all();
    poll(handle, ptr::null()).success(handle, 1);
    assert_eq!(observed.woken.get(), 1);
    cancel(handle).success(handle, 0);
    installed.finish();
}

#[test]
fn worker_start_failure_is_failed_readiness_for_previously_accepted_sibling() {
    let installed = Installed::new();
    let sibling = Rc::new(Cell::new(None));
    let shared = sibling.clone();
    let (observed, waker) = waker();
    with_host(|host| host.spawn_error = true);
    hook(Boundary::Spawn, move || {
        let accepted = create(20);
        assert_eq!(accepted.status, 0);
        let handle = accepted.handle();
        poll(handle, (&waker as *const Waker).cast()).success(handle, 0);
        shared.set(Some(handle));
    });
    create(10).refused(1);
    let handle = sibling.get().unwrap();
    assert_eq!(observed.woken.get(), 1);
    assert_eq!(count(Kind::Result), 1);
    assert_eq!(count(Kind::Timer), 0);
    assert_eq!(count(Kind::Task), 0);
    poll(handle, ptr::without_provenance(4096)).success(handle, 2);
    reset(handle, 1).refused(4);
    cancel(handle).success(handle, 0);
    installed.finish();
}

#[test]
fn overflowing_deadline_refuses_without_changing_the_live_revision() {
    let installed = Installed::new();
    let handle = create(10).handle();
    advance(u64::MAX - 1);
    reset(handle, 2).refused(6);
    create(2).refused(6);
    assert_eq!(count(Kind::Result), 1);
    assert_eq!(count(Kind::Timer), 1);
    drive_all();
    poll(handle, ptr::null()).success(handle, 1);
    cancel(handle).success(handle, 0);
    installed.finish();
}

#[test]
fn error_poll_does_not_replace_a_previous_successful_registration() {
    let installed = Installed::new();
    let handle = create(10).handle();
    let (first, wa) = waker();
    let (second, wb) = waker();
    poll(handle, (&wa as *const Waker).cast()).success(handle, 0);
    deny_error(Kind::Native, 3);
    poll(handle, (&wb as *const Waker).cast()).refused(4);
    assert_eq!(second.cloned.get(), 0);
    drive_all();
    assert_eq!(first.woken.get(), 1);
    cancel(handle).success(handle, 0);
    installed.finish();
}

#[test]
fn malformed_reply_destination_aborts_before_any_accepted_operation() {
    const CHILD: &str = "LSF_TIMER_NATIVE_REPLY_CONTROL";
    if let Ok(case) = std::env::var(CHILD) {
        let _installed = Installed::new();
        hook(Boundary::Admit(Kind::Native), || {
            eprintln!("UNEXPECTED-TIMER-ADMISSION");
        });
        let out = if case.ends_with(":null") {
            ptr::null_mut()
        } else {
            ptr::without_provenance_mut(1)
        };
        unsafe {
            match case.split(':').next().unwrap() {
                "create" => timer_bridge::__lsf_rust_timer_create(1, out),
                "poll" => timer_bridge::__lsf_rust_timer_poll(1, 1, 1, ptr::null(), out),
                "reset" => timer_bridge::__lsf_rust_timer_reset(1, 1, 1, 1, out),
                "cancel" => timer_bridge::__lsf_rust_timer_cancel(1, 1, 1, out),
                _ => panic!("unknown explicit refusal control"),
            }
        }
        panic!("invalid reply pointer returned instead of aborting");
    }
    // C ABI panic cannot unwind through the caller. Each invalid destination
    // is therefore a real child-process refusal, not catch_unwind fiction.
    for operation in ["create", "poll", "reset", "cancel"] {
        for pointer in ["null", "unaligned"] {
            let result = Command::new(std::env::current_exe().unwrap())
                .args([
                    "--exact",
                    "malformed_reply_destination_aborts_before_any_accepted_operation",
                    "--nocapture",
                ])
                .env(CHILD, format!("{operation}:{pointer}"))
                .env("RUST_BACKTRACE", "0")
                .output()
                .unwrap();
            assert!(!result.status.success());
            let stderr = String::from_utf8_lossy(&result.stderr);
            assert!(
                stderr.contains("invalid selected timer reply pointer"),
                "{stderr}"
            );
            assert!(!stderr.contains("UNEXPECTED-TIMER-ADMISSION"), "{stderr}");
            assert!(
                !stderr.contains("invalid reply pointer returned"),
                "{stderr}"
            );
        }
    }
}
