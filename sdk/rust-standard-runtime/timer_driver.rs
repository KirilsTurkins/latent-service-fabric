// SPDX-License-Identifier: MIT OR Apache-2.0
//! Bounded activation-local timers beneath the captured futures-timer Delay.
//!
//! There is one lazy, detached *logical* driver, not one native thread per timer.
//! Idle workers park on an untimed queue and are closed by actual root drain.
//! Its physical waits use the existing WaitQueue/WaitLease implementation, which
//! fences timer-stop and keeps pending host-await owners through actual return.
//! The fixed service allocation, user results, logical timers and wake records
//! all retain original activation owners. No global process timer is installed.
use super::current_task;
use super::executor_root::Progress as RootProgress;
use super::owner::{Kind, Owner, SystemOwned, Token};
use super::timer_platform as platform;
use super::timer_registry::{self as registry, Key, MAX_TIMERS, Readiness, Registry};
use super::timer_waker::OwnedWaker;
use crate::cell::UnsafeCell;
use crate::io;
use crate::mem::ManuallyDrop;
use crate::ptr::{self, NonNull};
use crate::task::Waker;
use crate::time::Duration;

/// Bound the driver's own ready loop even when callbacks repeatedly rearm an
/// immediately due timer. This is a scheduling quantum, not an owner quota or
/// proof of compiler checkpoints inside arbitrary user callbacks.
pub(crate) const MAX_DELIVERIES_PER_TURN: usize = 32;

/// The service identity is its real Native token, never a pointer exposed to a
/// captured dependency. A retained late key cannot alias a newly allocated PAL.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Handle {
    pub(crate) generation: u64,
    pub(crate) service: u64,
    pub(crate) serial: u64,
}
impl Handle {
    fn service(self) -> Token {
        Token {
            generation: self.generation,
            id: self.service,
        }
    }
}

struct Payload {
    result: Option<Owner>,
    timer: Option<Owner>,
    waker: Option<OwnedWaker>,
}
impl Payload {
    const fn new() -> Self {
        Self {
            result: None,
            timer: None,
            waker: None,
        }
    }
    fn empty(&self) -> bool {
        self.result.is_none() && self.timer.is_none() && self.waker.is_none()
    }
}

struct Service {
    token: Token,
    registry: UnsafeCell<Registry>,
    payloads: UnsafeCell<[Payload; MAX_TIMERS]>,
    changed: platform::Queue,
}
#[derive(Clone, Copy)]
struct Global {
    pointer: *mut Service,
    preparing: bool,
    constructors: usize,
}
struct Storage(UnsafeCell<Global>);
// Valid only in the captured unshared, cooperative, nonreentrant wasm profile.
// No mutable reference to any registry or payload survives a host/user call.
unsafe impl Sync for Storage {}
static SERVICE: Storage = Storage(UnsafeCell::new(Global {
    pointer: ptr::null_mut(),
    preparing: false,
    constructors: 0,
}));

fn global() -> Global {
    unsafe { *SERVICE.0.get() }
}
fn install(value: Global) {
    unsafe { *SERVICE.0.get() = value };
}
fn invalid() -> io::Error {
    io::Error::from(io::ErrorKind::InvalidInput)
}
fn registry_error(error: registry::Error) -> io::Error {
    io::Error::from(match error {
        registry::Error::Full | registry::Error::Busy => io::ErrorKind::WouldBlock,
        registry::Error::DriverFailed => io::ErrorKind::Interrupted,
        registry::Error::Stale
        | registry::Error::InvalidTransition
        | registry::Error::Overflow
        | registry::Error::ClockRegressed => io::ErrorKind::InvalidInput,
    })
}
fn pointer(id: Token) -> io::Result<*mut Service> {
    let current = global();
    if current.preparing || current.pointer.is_null() || !id.valid() {
        return Err(invalid());
    }
    if unsafe { (*current.pointer).token } != id {
        return Err(invalid());
    }
    Ok(current.pointer)
}
fn state<R>(id: Token, f: impl FnOnce(&mut Registry) -> R) -> R {
    let pointer = pointer(id).expect("live selected timer service identity");
    unsafe { f(&mut *(*pointer).registry.get()) }
}
fn payload<R>(id: Token, key: Key, f: impl FnOnce(&mut Payload) -> R) -> R {
    let pointer = pointer(id).expect("live selected timer payload identity");
    assert!(key.slot() < MAX_TIMERS);
    unsafe { f(&mut (*(*pointer).payloads.get())[key.slot()]) }
}
fn queue(id: Token) -> &'static platform::Queue {
    let pointer = pointer(id).expect("live selected timer queue identity");
    unsafe { &*ptr::addr_of!((*pointer).changed) }
}
fn resolve(handle: Handle) -> io::Result<Key> {
    pointer(handle.service())?;
    state(handle.service(), |registry| registry.resolve(handle.serial)).map_err(registry_error)
}

struct Acquisition(Token);
impl Drop for Acquisition {
    fn drop(&mut self) {
        let current = global();
        assert!(!current.preparing && !current.pointer.is_null());
        assert_eq!(unsafe { (*current.pointer).token }, self.0);
        assert!(current.constructors != 0);
        install(Global {
            constructors: current.constructors - 1,
            ..current
        });
        // No service pointer is used after notifying root: a failed constructor
        // may have left an empty allocation which root can now really release.
        platform::changed();
    }
}

fn ensure_service() -> io::Result<Acquisition> {
    let current = global();
    if current.preparing {
        return Err(io::Error::from(io::ErrorKind::WouldBlock));
    }
    if !current.pointer.is_null() {
        let constructors = current
            .constructors
            .checked_add(1)
            .ok_or_else(|| io::Error::from(io::ErrorKind::WouldBlock))?;
        install(Global {
            constructors,
            ..current
        });
        return Ok(Acquisition(unsafe { (*current.pointer).token }));
    }
    // Admission may transfer control. Publish construction before the first
    // broker operation so another constructor cannot allocate a second service.
    install(Global {
        pointer: ptr::null_mut(),
        preparing: true,
        constructors: 1,
    });
    let parent = current_task();
    let owned = match SystemOwned::try_new(
        Service {
            token: Token {
                generation: 0,
                id: 0,
            },
            registry: UnsafeCell::new(Registry::new()),
            payloads: UnsafeCell::new(crate::array::from_fn(|_| Payload::new())),
            changed: platform::Queue::new(),
        },
        Some(parent),
    ) {
        Ok(owned) => owned,
        Err(error) => {
            install(Global {
                pointer: ptr::null_mut(),
                preparing: false,
                constructors: 0,
            });
            return Err(super::allocation_error(error));
        }
    };
    let id = owned.token();
    let pointer = owned.pointer();
    unsafe { (*pointer.as_ptr()).token = id };
    // Registration's changed notification can enter root progress before it
    // returns. The root sees preparing and cannot release this provisional PAL.
    install(Global {
        pointer: pointer.as_ptr(),
        preparing: true,
        constructors: 1,
    });
    let owned = ManuallyDrop::new(owned);
    match unsafe { platform::register(pointer.cast()) } {
        Ok(()) => {
            // Root now owns the allocation; ManuallyDrop is its transfer, not a
            // leaked alternate reference. The release callback reconstructs it.
            install(Global {
                pointer: pointer.as_ptr(),
                preparing: false,
                constructors: 1,
            });
            platform::changed();
            Ok(Acquisition(id))
        }
        Err(error) => {
            install(Global {
                pointer: ptr::null_mut(),
                preparing: false,
                constructors: 0,
            });
            drop(ManuallyDrop::into_inner(owned));
            Err(error)
        }
    }
}

fn rollback(id: Token, key: Key, result: Option<Owner>, timer: Option<Owner>) {
    // Leave Reserved visible through both real settlements. A concurrent root
    // drain must not interpret a rolled-back slot as freed backing prematurely.
    drop(timer);
    drop(result);
    state(id, |r| r.abort(key)).expect("selected timer reservation rollback");
    platform::changed();
}

pub(crate) fn create(nanos: u64) -> io::Result<Handle> {
    if nanos == 0 {
        return Err(invalid()); // the public port keeps zero delays entirely local
    }
    let acquisition = ensure_service()?;
    let id = acquisition.0;
    let now = platform::now();
    let deadline = state(id, |r| r.deadline(now, nanos)).map_err(registry_error)?;
    let key = state(id, Registry::reserve).map_err(registry_error)?;
    drop(acquisition); // Reserved now pins the service through actual admission.
    platform::changed();
    let parent = current_task();
    let result = match Owner::admit(Kind::Result, Some(parent)) {
        Ok(owner) => owner,
        Err(error) => {
            rollback(id, key, None, None);
            return Err(super::io_error(error));
        }
    };
    let timer = match Owner::admit(Kind::Timer, Some(parent)) {
        Ok(owner) => owner,
        Err(error) => {
            rollback(id, key, Some(result), None);
            return Err(super::io_error(error));
        }
    };
    payload(id, key, |slot| {
        assert!(
            slot.empty(),
            "timer slot reused with actual retained payload"
        );
        slot.result = Some(result);
        slot.timer = Some(timer);
    });
    if let Err(error) = state(id, |r| r.commit(key, deadline)) {
        let (result, timer) = payload(id, key, |slot| (slot.result.take(), slot.timer.take()));
        rollback(id, key, result, timer);
        return Err(registry_error(error));
    }
    let handle = Handle {
        generation: id.generation,
        service: id.id,
        serial: key.serial(),
    };
    queue(id).notify_all();
    platform::changed();
    if let Err(error) = ensure_driver(id) {
        cancel(handle)?;
        return Err(error);
    }
    Ok(handle)
}

pub(crate) fn readiness(handle: Handle) -> io::Result<Readiness> {
    let key = resolve(handle)?;
    state(handle.service(), |r| r.readiness(key)).map_err(registry_error)
}

pub(crate) fn poll(handle: Handle, waker: &Waker) -> io::Result<Readiness> {
    let key = resolve(handle)?;
    let id = handle.service();
    let ready = state(id, |r| r.readiness(key)).map_err(registry_error)?;
    if ready != Readiness::Pending {
        return Ok(ready);
    }
    if payload(id, key, |slot| {
        slot.waker.as_ref().is_some_and(|old| old.will_wake(waker))
    }) {
        return Ok(Readiness::Pending);
    }
    // Both admission and RawWaker clone can transfer control. No field borrow
    // is live, and the still-live Delay handle retains this service/slot.
    let replacement = OwnedWaker::new(waker, current_task()).map_err(super::io_error)?;
    let ready = state(id, |r| r.readiness(key)).map_err(registry_error)?;
    if ready != Readiness::Pending {
        drop(replacement);
        return Ok(ready);
    }
    let previous = payload(id, key, |slot| slot.waker.replace(replacement));
    drop(previous);
    // If dropping the previous RawWaker resumed the timer driver, either the
    // installed replacement was woken or this second predicate sees readiness.
    state(id, |r| r.readiness(key)).map_err(registry_error)
}

pub(crate) fn reset(handle: Handle, nanos: u64) -> io::Result<()> {
    // Zero rearms at now, rather than cancelling a registered Waker. The
    // existing driver must still deliver readiness to the waiting executor.
    let key = resolve(handle)?;
    let id = handle.service();
    let now = platform::now();
    let deadline = state(id, |r| r.deadline(now, nanos)).map_err(registry_error)?;
    let request = state(id, |r| r.prepare_rearm(key)).map_err(registry_error)?;
    let next = Owner::admit(Kind::Timer, Some(current_task())).map_err(super::io_error)?;
    if let Err(error) = state(id, |r| r.rearm(request, deadline)) {
        drop(next);
        return Err(registry_error(error));
    }
    let previous = payload(id, key, |slot| slot.timer.replace(next));
    // The old Timer can be absent if it fired while admission yielded. Its
    // separate dispatch lease, not this new revision, retains that old owner.
    drop(previous);
    queue(id).notify_all();
    platform::changed();
    ensure_driver(id)
}

pub(crate) fn cancel(handle: Handle) -> io::Result<()> {
    let key = resolve(handle)?;
    let id = handle.service();
    let cancellation = state(id, |r| r.begin_cancel(key)).map_err(registry_error)?;
    let mut retired = ManuallyDrop::new(payload(id, key, |slot| {
        crate::mem::replace(slot, Payload::new())
    }));
    assert!(
        retired.result.is_some(),
        "live timer handle lost its Result owner"
    );
    // The cancellation marker pins the allocation while wake/stop/Drop can
    // suspend or reenter. WaitLease retains the separate physical host wait.
    queue(id).notify_all();
    drop(retired.waker.take());
    drop(retired.timer.take());
    drop(retired.result.take());
    drop(ManuallyDrop::into_inner(retired));
    let removed =
        state(id, |r| r.finish_cancel(cancellation)).expect("actual timer cancellation completion");
    if removed {
        assert!(payload(id, key, |slot| slot.empty()));
    }
    platform::changed();
    Ok(())
}

fn deliver(id: Token, dispatch: registry::Dispatch) {
    let key = dispatch.key();
    let (timer, waker) = payload(id, key, |slot| {
        (
            slot.timer
                .take()
                .expect("armed timer lost its original owner"),
            slot.waker.take(),
        )
    });
    let timer = ManuallyDrop::new(timer);
    if let Some(waker) = waker {
        waker.wake();
    }
    // Waker callbacks can reset/drop the very Delay being delivered. The old
    // Timer remains charged through that callback and its actual settlement.
    drop(ManuallyDrop::into_inner(timer));
    let removed = state(id, |r| r.finish_fire(dispatch)).expect("actual timer callback completion");
    if removed {
        assert!(payload(id, key, |slot| slot.empty()));
    }
    platform::changed();
}

fn ensure_driver(id: Token) -> io::Result<()> {
    let Some(generation) = state(id, Registry::reserve_driver).map_err(registry_error)? else {
        return Ok(());
    };
    platform::changed();
    if let Err(error) = platform::spawn(id, generation) {
        state(id, |r| r.driver_spawn_failed(generation)).expect("unstarted timer driver rollback");
        // Never report a fabricated elapsed result when worker admission fails.
        // Pending futures are made Failed and their existing wakers notified.
        while let Some(dispatch) =
            state(id, |r| r.begin_failure(generation)).expect("timer driver failure drain")
        {
            deliver(id, dispatch);
        }
        state(id, |r| r.failure_drained(generation)).expect("timer driver failure retirement");
        platform::changed();
        return Err(error);
    }
    Ok(())
}

pub(crate) fn run(id: Token, generation: u64) {
    state(id, |r| r.driver_started(generation)).expect("actual timer driver start");
    let mut delivered = 0;
    loop {
        if state(id, |r| r.stop_if_requested(generation)).expect("timer driver close identity") {
            // No service pointer is read after this notification. The selected
            // thread PAL still owns the child's Task, TLS and frames until the
            // real postlude and root reaping finish; Idle is not a Task refund.
            platform::changed();
            return;
        }
        let now = platform::now();
        if let Some(dispatch) =
            state(id, |r| r.begin_fire(now)).expect("selected timer clock/readiness contract")
        {
            deliver(id, dispatch);
            delivered += 1;
            if delivered == MAX_DELIVERIES_PER_TURN {
                // Publication, captured Waker execution and original Timer
                // settlement all completed before this cooperative handoff.
                // Running pins the service while a sibling can reset/cancel or
                // root can inspect progress. Re-read clock/heap after return.
                if state(id, |r| r.next_deadline().is_some()) {
                    platform::yield_now();
                }
                delivered = 0;
            }
            continue;
        }
        let Some(deadline) = state(id, |r| r.next_deadline()) else {
            let idle = state(id, |r| r.begin_idle(generation)).expect("timer idle publication");
            // Publish before admission: root must see real infrastructure, not
            // falsely quiescent work. Admission and notification may hand off.
            platform::changed();
            let wait = queue(id).prepare(None);
            let unchanged =
                state(id, |r| r.idle_unchanged(idle)).expect("original timer idle turn");
            if unchanged {
                assert!(wait.wait(), "untimed timer standby reported elapsed time");
            } else {
                wait.cancel();
            }
            // Actual unlink, node free and Wait settlement precede this ack.
            state(id, |r| r.end_idle(idle)).expect("timer idle wait returned");
            delivered = 0;
            continue;
        };
        let epoch = state(id, |r| r.epoch());
        let duration = Duration::from_nanos(
            deadline
                .checked_sub(now)
                .expect("due timer was not dispatched"),
        );
        let wait = queue(id).prepare(Some(duration));
        // Wait/Timer admission may have yielded BEFORE the node was linked.
        // Rechecking after publication closes that lost-notification window.
        let after_admission = platform::now();
        let unchanged = state(id, |r| {
            r.observe(after_admission)
                .expect("monotonic timer admission clock");
            r.epoch() == epoch && r.next_deadline() == Some(deadline) && after_admission < deadline
        });
        if !unchanged {
            wait.cancel();
            continue;
        }
        delivered = 0; // the physical wait is itself a scheduling boundary
        let _notified = wait.wait();
        // Notification, spurious canonical scheduling and elapsed timeout are
        // not interchangeable. The existing wait PAL checks global cancellation;
        // we then read the real monotonic clock and recompute actual due work.
    }
}

pub(crate) unsafe fn progress(pointer: NonNull<()>) -> RootProgress {
    let current = global();
    assert_eq!(current.pointer.cast::<()>(), pointer.as_ptr());
    if current.preparing || current.constructors != 0 {
        return RootProgress::Pending;
    }
    let id = unsafe { (*current.pointer).token };
    if state(id, Registry::request_idle_stop).expect("timer root drain request") {
        // Waking may resume the driver and even permit a nested root scan to
        // release the service. Do not dereference its pointer again here. This
        // pass remains Pending; only a fresh scan can observe actual closure.
        queue(id).notify_all();
        platform::changed();
        return RootProgress::Pending;
    }
    match state(id, |r| r.progress()) {
        registry::Progress::Pending => RootProgress::Pending,
        registry::Progress::Quiescent => RootProgress::Quiescent,
        registry::Progress::Empty => RootProgress::Releasable,
    }
}

pub(crate) unsafe fn release(pointer: NonNull<()>) {
    let current = global();
    assert!(!current.preparing && current.constructors == 0);
    assert_eq!(current.pointer.cast::<()>(), pointer.as_ptr());
    let id = unsafe { (*current.pointer).token };
    assert_eq!(state(id, |r| r.progress()), registry::Progress::Empty);
    assert!(
        queue(id).is_empty(),
        "timer service released with a real waiter"
    );
    assert!(
        unsafe { &*(*current.pointer).payloads.get() }
            .iter()
            .all(Payload::empty)
    );
    // Invalidate before actual free/settlement. A late key cannot address a new
    // allocation, even if the allocator reuses this precise linear address.
    install(Global {
        pointer: ptr::null_mut(),
        preparing: false,
        constructors: 0,
    });
    drop(unsafe { SystemOwned::from_raw(pointer.cast::<Service>()) });
}
