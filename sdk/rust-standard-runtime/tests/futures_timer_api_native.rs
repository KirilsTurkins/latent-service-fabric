// SPDX-License-Identifier: MIT OR Apache-2.0
//! Actual selected Delay API against an adversarial reply port. These are
//! caller-side protocol controls, NOT a replacement for the actual-driver tests.
#![allow(dead_code)]
#[path = "../futures_timer.rs"]
mod selected;
use selected::Delay;
use std::cell::RefCell;
use std::collections::BTreeMap;
use std::future::Future;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::pin::Pin;
use std::task::{Context, Poll, Waker};
use std::time::Duration;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
#[repr(C)]
struct Handle {
    generation: u64,
    service: u64,
    serial: u64,
}
const ZERO: Handle = Handle {
    generation: 0,
    service: 0,
    serial: 0,
};
#[derive(Clone, Copy, Debug)]
#[repr(C)]
struct Reply {
    status: u32,
    readiness: u32,
    handle: Handle,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Call {
    Create(u64),
    Poll(Handle),
    Reset(Handle, u64),
    Cancel(Handle),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Operation {
    Create,
    Poll,
    Reset,
    Cancel,
}
#[derive(Default)]
struct Port {
    next: u64,
    calls: Vec<Call>,
    live: BTreeMap<Handle, u32>,
    corrupt: Option<(Operation, Reply)>,
    last_waker: Option<usize>,
}
thread_local! { static PORT: RefCell<Port> = RefCell::new(Port::default()); }
fn port<R>(f: impl FnOnce(&mut Port) -> R) -> R {
    PORT.with(|port| f(&mut port.borrow_mut()))
}
fn begin() {
    port(|port| {
        assert!(
            port.live.is_empty(),
            "successful control must retire every public handle"
        );
        assert!(port.corrupt.is_none());
        *port = Port::default();
    });
}
fn calls() -> Vec<Call> {
    port(|port| port.calls.clone())
}
fn handle() -> Handle {
    port(|port| {
        assert_eq!(port.live.len(), 1);
        *port.live.keys().next().unwrap()
    })
}
fn complete(ready: u32) {
    port(|port| {
        assert!(ready <= 2);
        for state in port.live.values_mut() {
            *state = ready;
        }
    });
}
fn corrupt(operation: Operation, reply: Reply) {
    port(|port| {
        assert!(port.corrupt.is_none());
        port.corrupt = Some((operation, reply));
    });
}
fn injected(operation: Operation) -> Option<Reply> {
    port(|port| {
        if port.corrupt.is_some_and(|(at, _)| at == operation) {
            port.corrupt.take().map(|(_, reply)| reply)
        } else {
            None
        }
    })
}
fn refusal(status: u32) -> Reply {
    Reply {
        status,
        readiness: 0,
        handle: ZERO,
    }
}
unsafe fn write(out: *mut Reply, reply: Reply) {
    unsafe {
        out.write(reply);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn __lsf_rust_timer_create(nanos: u64, out: *mut Reply) {
    port(|port| port.calls.push(Call::Create(nanos)));
    let reply = injected(Operation::Create).unwrap_or_else(|| {
        port(|port| {
            port.next += 1;
            let handle = Handle {
                generation: 2,
                service: 5,
                serial: port.next,
            };
            assert!(port.live.insert(handle, 0).is_none());
            Reply {
                status: 0,
                readiness: 0,
                handle,
            }
        })
    });
    unsafe {
        write(out, reply);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn __lsf_rust_timer_poll(
    generation: u64,
    service: u64,
    serial: u64,
    waker: *const (),
    out: *mut Reply,
) {
    let handle = Handle {
        generation,
        service,
        serial,
    };
    port(|port| {
        port.calls.push(Call::Poll(handle));
        port.last_waker = Some(waker.addr());
    });
    let reply = injected(Operation::Poll).unwrap_or_else(|| {
        port(|port| Reply {
            status: 0,
            readiness: *port.live.get(&handle).unwrap(),
            handle,
        })
    });
    unsafe {
        write(out, reply);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn __lsf_rust_timer_reset(
    generation: u64,
    service: u64,
    serial: u64,
    nanos: u64,
    out: *mut Reply,
) {
    let handle = Handle {
        generation,
        service,
        serial,
    };
    port(|port| port.calls.push(Call::Reset(handle, nanos)));
    let reply = injected(Operation::Reset).unwrap_or_else(|| {
        port(|port| {
            *port.live.get_mut(&handle).unwrap() = 0;
            Reply {
                status: 0,
                readiness: 0,
                handle,
            }
        })
    });
    unsafe {
        write(out, reply);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn __lsf_rust_timer_cancel(
    generation: u64,
    service: u64,
    serial: u64,
    out: *mut Reply,
) {
    let handle = Handle {
        generation,
        service,
        serial,
    };
    port(|port| port.calls.push(Call::Cancel(handle)));
    let reply = injected(Operation::Cancel).unwrap_or_else(|| {
        port(|port| {
            assert!(port.live.remove(&handle).is_some());
            Reply {
                status: 0,
                readiness: 0,
                handle,
            }
        })
    });
    unsafe {
        write(out, reply);
    }
}
fn poll(delay: &mut Delay) -> Poll<()> {
    Pin::new(delay).poll(&mut Context::from_waker(Waker::noop()))
}
fn panics(message: &str, action: impl FnOnce()) {
    let failure =
        catch_unwind(AssertUnwindSafe(action)).expect_err("malformed protocol must not succeed");
    let text = failure
        .downcast_ref::<String>()
        .map(String::as_str)
        .or_else(|| failure.downcast_ref::<&str>().copied())
        .unwrap_or("non-string panic");
    assert!(text.contains(message), "expected {message:?}, got {text:?}");
}
fn discard_failed_protocol_state(expected_handles: usize) {
    // Selected panic=abort cannot continue. Native catch_unwind only allows
    // observation of retained handles; clearing this mock is NOT settlement.
    port(|port| {
        assert_eq!(port.live.len(), expected_handles);
        assert!(port.corrupt.is_none());
        port.live.clear();
    });
}

#[test]
fn public_type_retains_send_sync_unpin_and_unwind_trait_surface() {
    fn require<T: Send + Sync + Unpin + std::panic::UnwindSafe + std::panic::RefUnwindSafe>() {}
    require::<Delay>();
    fn future(_: impl Future<Output = ()>) {}
    begin();
    future(Delay::new(Duration::ZERO));
    assert!(calls().is_empty());
}

#[test]
fn zero_construction_poll_reset_debug_and_drop_make_no_private_call() {
    begin();
    let mut delay = Delay::new(Duration::ZERO);
    for _ in 0..3 {
        assert_eq!(poll(&mut delay), Poll::Ready(()));
        delay.reset(Duration::ZERO);
    }
    assert_eq!(format!("{delay:?}"), "Delay");
    drop(delay);
    assert!(calls().is_empty());
}

#[test]
fn pending_and_repeated_ready_polls_keep_the_original_identity_until_drop() {
    begin();
    let mut delay = Delay::new(Duration::from_nanos(5));
    let original = handle();
    assert_eq!(poll(&mut delay), Poll::Pending);
    assert_eq!(
        port(|port| port.last_waker),
        Some((Waker::noop() as *const Waker).addr())
    );
    complete(1);
    assert_eq!(poll(&mut delay), Poll::Ready(()));
    assert_eq!(poll(&mut delay), Poll::Ready(()));
    assert_eq!(handle(), original);
    drop(delay);
    assert_eq!(
        calls(),
        [
            Call::Create(5),
            Call::Poll(original),
            Call::Poll(original),
            Call::Poll(original),
            Call::Cancel(original)
        ]
    );
    assert!(port(|port| port.live.is_empty()));
}

#[test]
fn reset_from_local_zero_allocates_once_and_later_resets_retain_identity() {
    begin();
    let mut delay = Delay::new(Duration::ZERO);
    delay.reset(Duration::from_nanos(8));
    let original = handle();
    assert_eq!(poll(&mut delay), Poll::Pending);
    complete(1);
    assert_eq!(poll(&mut delay), Poll::Ready(()));
    delay.reset(Duration::from_nanos(12));
    assert_eq!(handle(), original);
    assert_eq!(poll(&mut delay), Poll::Pending);
    delay.reset(Duration::ZERO);
    assert_eq!(poll(&mut delay), Poll::Pending); // the live service owns dispatch
    complete(1);
    assert_eq!(poll(&mut delay), Poll::Ready(()));
    drop(delay);
    assert_eq!(
        calls()
            .iter()
            .filter(|call| matches!(call, Call::Create(_)))
            .count(),
        1
    );
    assert!(calls().contains(&Call::Reset(original, 12)));
    assert!(calls().contains(&Call::Reset(original, 0)));
}

#[test]
fn unsupported_duration_is_inert_without_truncation_or_a_driver_call() {
    begin();
    let mut delay = Delay::new(Duration::from_secs(u64::MAX));
    panics("timer has gone away", || {
        let _ = poll(&mut delay);
    });
    delay.reset(Duration::ZERO);
    delay.reset(Duration::from_nanos(1));
    panics("timer has gone away", || {
        let _ = poll(&mut delay);
    });
    drop(delay);
    assert!(calls().is_empty());
}

#[test]
fn maximum_nanosecond_duration_is_transferred_without_signed_or_unit_conversion() {
    begin();
    let delay = Delay::new(Duration::from_nanos(u64::MAX));
    let original = handle();
    assert_eq!(calls(), [Call::Create(u64::MAX)]);
    drop(delay);
    assert_eq!(calls().last(), Some(&Call::Cancel(original)));
}

#[test]
fn overflowing_reset_cancels_original_handle_once_and_cannot_recover_silently() {
    begin();
    let mut delay = Delay::new(Duration::from_nanos(1));
    let original = handle();
    delay.reset(Duration::from_secs(u64::MAX));
    assert_eq!(calls(), [Call::Create(1), Call::Cancel(original)]);
    panics("timer has gone away", || {
        let _ = poll(&mut delay);
    });
    delay.reset(Duration::from_nanos(3));
    drop(delay);
    assert_eq!(
        calls()
            .iter()
            .filter(|call| matches!(call, Call::Cancel(_)))
            .count(),
        1
    );
    assert!(port(|port| port.live.is_empty()));
}

#[test]
fn each_constructor_refusal_is_inert_and_never_reported_as_elapsed_success() {
    for status in 1..=7 {
        begin();
        corrupt(Operation::Create, refusal(status));
        let mut delay = Delay::new(Duration::from_nanos(2));
        panics("timer has gone away", || {
            let _ = poll(&mut delay);
        });
        delay.reset(Duration::from_nanos(4));
        panics("timer has gone away", || {
            let _ = poll(&mut delay);
        });
        drop(delay);
        assert_eq!(calls(), [Call::Create(2)]);
    }
}

#[test]
fn each_reset_refusal_cancels_the_old_owner_once_and_preserves_inert_state() {
    for status in 1..=7 {
        begin();
        let mut delay = Delay::new(Duration::from_nanos(2));
        let original = handle();
        corrupt(Operation::Reset, refusal(status));
        delay.reset(Duration::from_nanos(7));
        assert_eq!(
            calls(),
            [
                Call::Create(2),
                Call::Reset(original, 7),
                Call::Cancel(original)
            ]
        );
        panics("timer has gone away", || {
            let _ = poll(&mut delay);
        });
        delay.reset(Duration::ZERO);
        drop(delay);
        assert_eq!(calls().len(), 3);
        assert!(port(|port| port.live.is_empty()));
    }
}

#[test]
fn each_poll_refusal_panics_without_claiming_the_timer_elapsed() {
    for status in 1..=7 {
        begin();
        let mut delay = Delay::new(Duration::from_nanos(2));
        let original = handle();
        corrupt(Operation::Poll, refusal(status));
        panics("selected timer poll refused", || {
            let _ = poll(&mut delay);
        });
        assert_eq!(handle(), original);
        drop(delay);
        assert_eq!(calls().last(), Some(&Call::Cancel(original)));
    }
}

#[test]
fn terminal_failed_readiness_is_not_interchangeable_with_elapsed_or_pending() {
    begin();
    let mut delay = Delay::new(Duration::from_nanos(2));
    let original = handle();
    complete(2);
    panics("timer has gone away", || {
        let _ = poll(&mut delay);
    });
    assert_eq!(handle(), original);
    drop(delay);
    assert_eq!(calls().last(), Some(&Call::Cancel(original)));
}

#[test]
fn unknown_status_error_readiness_and_error_ownership_are_refused() {
    for (reply, message) in [
        (
            Reply {
                status: 8,
                readiness: 0,
                handle: ZERO,
            },
            "invalid selected timer status",
        ),
        (
            Reply {
                status: u32::MAX,
                readiness: 0,
                handle: ZERO,
            },
            "invalid selected timer status",
        ),
        (
            Reply {
                status: 1,
                readiness: 1,
                handle: ZERO,
            },
            "invalid selected timer error readiness",
        ),
        (
            Reply {
                status: 2,
                readiness: 0,
                handle: Handle {
                    generation: 1,
                    ..ZERO
                },
            },
            "selected timer error returned an owner",
        ),
        (
            Reply {
                status: 3,
                readiness: 0,
                handle: Handle { service: 1, ..ZERO },
            },
            "selected timer error returned an owner",
        ),
        (
            Reply {
                status: 4,
                readiness: 0,
                handle: Handle { serial: 1, ..ZERO },
            },
            "selected timer error returned an owner",
        ),
    ] {
        begin();
        corrupt(Operation::Create, reply);
        panics(message, || {
            Delay::new(Duration::from_nanos(1));
        });
        assert!(port(|port| port.live.is_empty()));
    }
}

#[test]
fn success_requires_every_identity_field_and_a_known_readiness_tag() {
    let valid = Handle {
        generation: 2,
        service: 5,
        serial: 1,
    };
    for identity in [
        ZERO,
        Handle {
            generation: 0,
            ..valid
        },
        Handle {
            service: 0,
            ..valid
        },
        Handle { serial: 0, ..valid },
    ] {
        begin();
        corrupt(
            Operation::Create,
            Reply {
                status: 0,
                readiness: 0,
                handle: identity,
            },
        );
        panics("invalid selected timer success", || {
            Delay::new(Duration::from_nanos(1));
        });
    }
    for readiness in [3, u32::MAX] {
        begin();
        corrupt(
            Operation::Create,
            Reply {
                status: 0,
                readiness,
                handle: valid,
            },
        );
        panics("invalid selected timer success", || {
            Delay::new(Duration::from_nanos(1));
        });
    }
}

#[test]
fn constructor_cannot_publish_an_already_terminal_success_reply() {
    for readiness in [1, 2] {
        begin();
        corrupt(
            Operation::Create,
            Reply {
                status: 0,
                readiness,
                handle: Handle {
                    generation: 1,
                    service: 2,
                    serial: 3,
                },
            },
        );
        panics("assertion", || {
            Delay::new(Duration::from_nanos(1));
        });
        assert!(port(|port| port.live.is_empty()));
    }
}

#[test]
fn successful_poll_cannot_change_generation_service_or_public_serial() {
    for field in 0..3 {
        begin();
        let mut delay = Delay::new(Duration::from_nanos(2));
        let mut changed = handle();
        match field {
            0 => changed.generation += 1,
            1 => changed.service += 1,
            _ => changed.serial += 1,
        }
        corrupt(
            Operation::Poll,
            Reply {
                status: 0,
                readiness: 1,
                handle: changed,
            },
        );
        panics("selected timer changed identity", || {
            let _ = poll(&mut delay);
        });
        drop(delay);
        assert!(port(|port| port.live.is_empty()));
    }
}

#[test]
fn malformed_reset_success_does_not_invent_a_replacement_handle_during_unwind() {
    for variant in 0..4 {
        begin();
        let mut delay = Delay::new(Duration::from_nanos(2));
        let original = handle();
        let mut changed = original;
        let mut readiness = 0;
        match variant {
            0 => changed.generation += 1,
            1 => changed.service += 1,
            2 => changed.serial += 1,
            _ => readiness = 1,
        }
        corrupt(
            Operation::Reset,
            Reply {
                status: 0,
                readiness,
                handle: changed,
            },
        );
        panics("assertion", || {
            delay.reset(Duration::from_nanos(4));
        });
        assert_eq!(handle(), original);
        drop(delay);
        assert!(!calls().iter().any(|call| matches!(call, Call::Cancel(_))));
        discard_failed_protocol_state(1);
    }
}

#[test]
fn malformed_cancellation_never_silently_refunds_an_unconfirmed_owner() {
    for variant in 0..3 {
        begin();
        let delay = Delay::new(Duration::from_nanos(2));
        let original = handle();
        let reply = match variant {
            0 => refusal(1),
            1 => Reply {
                status: 0,
                readiness: 1,
                handle: original,
            },
            _ => Reply {
                status: 0,
                readiness: 0,
                handle: Handle {
                    serial: original.serial + 1,
                    ..original
                },
            },
        };
        corrupt(Operation::Cancel, reply);
        panics(
            if variant == 0 {
                "selected timer cancellation refused"
            } else {
                "assertion"
            },
            || drop(delay),
        );
        assert_eq!(
            calls()
                .iter()
                .filter(|call| matches!(call, Call::Cancel(_)))
                .count(),
            1
        );
        discard_failed_protocol_state(1);
    }
}
