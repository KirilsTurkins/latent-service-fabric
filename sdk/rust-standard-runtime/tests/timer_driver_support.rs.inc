// SPDX-License-Identifier: MIT OR Apache-2.0
// Native source-control ports only. The production timer, root, owner, waker,
// physical wait driver and fixed-node queue are imported without rewriting.
// This harness is single-threaded: it does not claim canonical preemption,
// private-pointer authentication, selected-sysroot execution or byte accounting.
use std::cell::{Cell, RefCell, UnsafeCell};
use std::collections::{BTreeMap, VecDeque};
use std::future::Future;
use std::pin::Pin;
use std::ptr::NonNull;
use std::sync::Arc;
use std::task::{Context, Poll, RawWaker, RawWakerVTable, Waker};
use std::time::Duration;
pub use std::{array, cell, io, mem, ptr, task, time};
pub mod alloc {
    pub use std::alloc::{GlobalAlloc, Layout, System};
}
#[path = "../executor_root.rs"]
mod executor_root;
#[path = "../futures_timer.rs"]
mod futures_timer;
#[path = "../runtime_owner.rs"]
mod owner;
#[path = "../timer_bridge.rs"]
mod timer_bridge;
#[path = "../timer_driver.rs"]
mod timer_driver;
#[path = "../timer_registry.rs"]
mod timer_registry;
#[path = "../timer_waker.rs"]
mod timer_waker;
#[path = "../thread_wait.rs"]
pub mod wait;
#[path = "../thread_wait_driver.rs"]
mod wait_driver;
#[path = "../thread_wait_registry.rs"]
mod wait_registry;
use owner::{AllocationError, Error, Kind, Owner, Token};
use timer_driver::Handle;
use timer_registry::Readiness;

pub mod sys {
    pub mod thread {
        pub mod lsf {
            pub use crate::wait;
            pub mod runtime {
                pub(crate) use crate::wait_driver::*;
                pub(crate) use crate::{Token, current_index};
            }
        }
    }
}
mod executor_control {
    // Pool workers are outside these timer controls; the real executor-root
    // source still compiles and owns its ordinary Source registrations.
    pub(crate) struct Control(u8);
    impl Control {
        pub(crate) fn new() -> Self {
            Self(0)
        }
        pub(crate) fn worker_tls_drained(&self, _: u64) -> Result<(), ()> {
            unreachable!()
        }
        pub(crate) fn worker_frames_exited(&self, _: u64) -> Result<(), ()> {
            unreachable!()
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Boundary {
    Admit(Kind),
    Settle(Kind),
    StartTimer,
    AwaitTimer,
    IdleWait,
    IdleReturn,
    StopTimer,
    Changed,
    Spawn,
    Yield,
    CloneWaker,
    WakeWaker,
    DropWaker,
}
struct Hook {
    boundary: Boundary,
    callback: Box<dyn FnOnce()>,
}
#[derive(Clone, Copy, Debug)]
struct Row {
    kind: Kind,
    parent: Token,
}
struct Physical {
    deadline: u64,
    stopped: bool,
    awaiting: bool,
}
struct Worker {
    service: Token,
    generation: u64,
    task: Owner,
}
struct Host {
    generation: u64,
    next: u64,
    now: u64,
    owners: BTreeMap<u64, Row>,
    timers: BTreeMap<u64, Physical>,
    queued: VecDeque<Worker>,
    hooks: VecDeque<Hook>,
    events: Vec<Boundary>,
    deny: Option<(Kind, u8)>,
    spawn_error: bool,
    spawned: usize,
    timer_starts: usize,
    timer_awaits: usize,
    canonical_resumes: usize,
    canonical_suspends: usize,
    suspended: Option<u32>,
    resume_pending: bool,
    current: Token,
    index: u32,
}
impl Host {
    fn new(generation: u64) -> Self {
        Self {
            generation,
            next: 99,
            now: 0,
            owners: BTreeMap::new(),
            timers: BTreeMap::new(),
            queued: VecDeque::new(),
            hooks: VecDeque::new(),
            events: Vec::new(),
            deny: None,
            spawn_error: false,
            spawned: 0,
            timer_starts: 0,
            timer_awaits: 0,
            canonical_resumes: 0,
            canonical_suspends: 0,
            suspended: None,
            resume_pending: false,
            current: Token { generation, id: 99 },
            index: 0,
        }
    }
    fn admit(&mut self, kind: Kind, parent: Token) -> Token {
        assert_eq!(parent.generation, self.generation);
        assert!(
            parent.id == 99 || self.owners.contains_key(&parent.id),
            "live original parent required"
        );
        self.next += 1;
        let id = self.next;
        assert!(self.owners.insert(id, Row { kind, parent }).is_none());
        Token {
            generation: self.generation,
            id,
        }
    }
    fn retire(&mut self, token: Token) -> Kind {
        assert_eq!(token.generation, self.generation);
        assert!(
            !self.owners.values().any(|row| row.parent == token),
            "live child refunded with parent"
        );
        self.owners
            .remove(&token.id)
            .expect("one affine live owner")
            .kind
    }
}
thread_local! {
    static HOST: RefCell<Host> = RefCell::new(Host::new(1));
    static RUNTIME: Cell<*mut Runtime> = const { Cell::new(ptr::null_mut()) };
}
fn with_host<R>(f: impl FnOnce(&mut Host) -> R) -> R {
    HOST.with(|host| f(&mut host.borrow_mut()))
}
fn boundary(boundary: Boundary) {
    let callback = with_host(|host| {
        host.events.push(boundary);
        host.hooks
            .iter()
            .position(|hook| hook.boundary == boundary)
            .map(|index| host.hooks.remove(index).unwrap().callback)
    });
    if let Some(callback) = callback {
        callback();
    }
}
fn hook(boundary: Boundary, callback: impl FnOnce() + 'static) {
    with_host(|host| {
        host.hooks.push_back(Hook {
            boundary,
            callback: Box::new(callback),
        })
    });
}
fn count(kind: Kind) -> usize {
    with_host(|host| host.owners.values().filter(|row| row.kind == kind).count())
}
fn advance(now: u64) {
    with_host(|host| {
        assert!(now >= host.now);
        host.now = now;
    });
}
fn now() -> u64 {
    with_host(|host| host.now)
}
fn deny_error(kind: Kind, error: u8) {
    with_host(|host| {
        assert!(host.deny.is_none());
        host.deny = Some((kind, error));
    });
}
fn deny(kind: Kind) {
    deny_error(kind, 2);
}
pub(crate) fn current_task() -> Token {
    with_host(|host| host.current)
}
pub(crate) fn current_index() -> u32 {
    with_host(|host| host.index)
}
fn existing() -> *mut Runtime {
    RUNTIME.get()
}
fn ensure_runtime() -> io::Result<()> {
    assert!(!existing().is_null());
    Ok(())
}
fn io_error(error: Error) -> io::Error {
    io::Error::from(match error {
        Error::Unavailable => io::ErrorKind::Unsupported,
        Error::PermissionDenied => io::ErrorKind::PermissionDenied,
        Error::ResourceExhausted => io::ErrorKind::WouldBlock,
        Error::Cancelled => io::ErrorKind::Interrupted,
        Error::Deadline => io::ErrorKind::TimedOut,
        Error::InvalidState | Error::InvalidToken => io::ErrorKind::InvalidInput,
    })
}
fn allocation_error(error: AllocationError) -> io::Error {
    match error {
        AllocationError::Admission(error) => io_error(error),
        AllocationError::Allocation => io::ErrorKind::OutOfMemory.into(),
    }
}
struct Completion;
impl Completion {
    fn notify_all(&self) {
        boundary(Boundary::Changed);
    }
}
struct Runtime {
    executors: UnsafeCell<executor_root::Registry>,
    completed: Completion,
}
fn completed_queue() -> &'static Completion {
    unsafe { &*ptr::addr_of!((*existing()).completed) }
}
fn scan() -> bool {
    unsafe { executor_root::progress_all() }.is_some()
}
fn as_root<R>(f: impl FnOnce() -> R) -> R {
    let previous = with_host(|host| {
        let previous = (host.current, host.index);
        host.current = Token {
            generation: host.generation,
            id: 99,
        };
        host.index = 0;
        previous
    });
    struct Restore(Token, u32);
    impl Drop for Restore {
        fn drop(&mut self) {
            with_host(|host| {
                host.current = self.0;
                host.index = self.1;
            });
        }
    }
    let _restore = Restore(previous.0, previous.1);
    f()
}
struct Installed(Box<Runtime>);
impl Installed {
    fn new() -> Self {
        assert!(existing().is_null());
        assert!(wait_driver::quiescent());
        with_host(|host| {
            assert!(host.owners.is_empty() && host.timers.is_empty() && host.queued.is_empty());
            let generation = host.generation + 1;
            *host = Host::new(generation);
        });
        let mut runtime = Box::new(Runtime {
            executors: UnsafeCell::new(executor_root::Registry::new()),
            completed: Completion,
        });
        RUNTIME.set(ptr::from_mut(runtime.as_mut()));
        Self(runtime)
    }
    fn finish(&self) {
        drive_all();
        for _ in 0..4 {
            if scan() {
                break;
            }
        }
        assert!(
            unsafe { &*self.0.executors.get() }.is_empty(),
            "actual root allocation still registered"
        );
        assert!(wait_driver::quiescent());
        with_host(|host| {
            assert!(host.owners.is_empty(), "retained owners: {:?}", host.owners);
            assert!(host.timers.is_empty());
            assert!(host.queued.is_empty());
            assert!(
                host.hooks.is_empty(),
                "test did not reach its intended boundary"
            );
            assert!(host.deny.is_none());
            assert!(host.suspended.is_none() && !host.resume_pending);
            assert_eq!(
                host.canonical_resumes, host.canonical_suspends,
                "every explicit idle suspension must receive one fenced resume"
            );
        });
    }
}
impl Drop for Installed {
    fn drop(&mut self) {
        if !std::thread::panicking() {
            self.finish();
        }
        assert_eq!(
            RUNTIME.replace(ptr::null_mut()),
            ptr::from_mut(self.0.as_mut())
        );
    }
}

mod timer_platform {
    use super::*;
    pub(crate) use crate::wait::WaitQueue as Queue;
    pub(crate) fn now() -> u64 {
        super::now()
    }
    pub(crate) fn yield_now() {
        boundary(Boundary::Yield);
    }
    pub(crate) fn changed() {
        executor_root::changed();
    }
    pub(crate) unsafe fn register(pointer: NonNull<()>) -> io::Result<()> {
        unsafe {
            executor_root::register(
                pointer,
                executor_root::Callbacks {
                    progress: timer_driver::progress,
                    release: timer_driver::release,
                },
            )
        }
        .map(|_| ())
    }
    pub(crate) fn spawn(service: Token, generation: u64) -> io::Result<()> {
        // Explicit native scheduling port, NOT a stand-in qualification of
        // thread::Builder or canonical continuation/frame ownership.
        boundary(Boundary::Spawn);
        if with_host(|host| std::mem::take(&mut host.spawn_error)) {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        let task = Owner::admit(Kind::Task, Some(current_task())).map_err(io_error)?;
        with_host(|host| {
            host.spawned += 1;
            host.queued.push_back(Worker {
                service,
                generation,
                task,
            });
        });
        Ok(())
    }
}
fn drive_one() -> bool {
    let Some(worker) = with_host(|host| host.queued.pop_front()) else {
        return false;
    };
    let previous = with_host(|host| {
        let previous = (host.current, host.index);
        host.current = worker.task.token();
        host.index = 1;
        previous
    });
    timer_driver::run(worker.service, worker.generation);
    with_host(|host| {
        host.current = previous.0;
        host.index = previous.1;
    });
    drop(worker.task);
    true
}
fn drive_all() {
    for _ in 0..256 {
        if !drive_one() {
            return;
        }
    }
    panic!("native control exceeded its finite driver budget");
}
unsafe fn token_reply(out: *mut u8, token: Token) {
    unsafe {
        out.write(0);
        ptr::copy_nonoverlapping(token.generation.to_le_bytes().as_ptr(), out.add(8), 8);
        ptr::copy_nonoverlapping(token.id.to_le_bytes().as_ptr(), out.add(16), 8);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn register(kind: u32, present: u32, generation: u64, parent: u64, out: *mut u8) {
    assert_eq!(present, 1);
    let kind = match kind {
        0 => Kind::Task,
        2 => Kind::Executor,
        4 => Kind::Wait,
        5 => Kind::Timer,
        6 => Kind::Result,
        7 => Kind::Native,
        _ => panic!("unexpected timer owner kind"),
    };
    boundary(Boundary::Admit(kind));
    if let Some(error) = with_host(|host| {
        if host.deny.is_some_and(|(selected, _)| selected == kind) {
            host.deny.take().map(|(_, error)| error)
        } else {
            None
        }
    }) {
        unsafe {
            out.write(1);
            out.add(8).write(error);
        }
        return;
    }
    let token = with_host(|host| {
        host.admit(
            kind,
            Token {
                generation,
                id: parent,
            },
        )
    });
    unsafe {
        token_reply(out, token);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn settle(generation: u64, id: u64, out: *mut u8) {
    let kind = with_host(|host| host.owners.get(&id).unwrap().kind);
    // The real admission remains visible THROUGH the settlement callback.
    boundary(Boundary::Settle(kind));
    assert_eq!(
        with_host(|host| host.retire(Token { generation, id })),
        kind
    );
    unsafe {
        out.write(0);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn park(generation: u64, id: u64, out: *mut u8) {
    assert_eq!(Token { generation, id }, current_task());
    unsafe {
        out.write(0);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn wake(generation: u64, id: u64, out: *mut u8) {
    assert_eq!(Token { generation, id }, current_task());
    unsafe {
        out.write(0);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn suspend() -> u32 {
    // Explicit deterministic scheduling port, not a canonical engine. The real
    // queue/WaitLease/registry must have published the one untimed idle wait.
    // Timed waits still use the host-await domain and cannot reach this port.
    with_host(|host| {
        assert!(
            host.timers.is_empty(),
            "timed await used canonical suspension"
        );
        assert!(host.suspended.replace(host.index).is_none());
        assert!(!host.resume_pending);
        host.canonical_suspends += 1;
    });
    boundary(Boundary::IdleWait);
    if !with_host(|host| host.resume_pending) {
        // Unscripted standby is closed by an actual production root scan,
        // never by a fake elapsed deadline or an unearned successful resume.
        assert!(!as_root(scan));
    }
    assert!(
        with_host(|host| host.resume_pending),
        "idle wait lost its wakeup"
    );
    boundary(Boundary::IdleReturn);
    with_host(|host| {
        assert_eq!(host.suspended.take(), Some(host.index));
        assert!(std::mem::take(&mut host.resume_pending));
    });
    0
}
#[unsafe(no_mangle)]
unsafe extern "C" fn resume_later(index: u32) {
    with_host(|host| {
        assert_eq!(
            host.suspended,
            Some(index),
            "resume without original idle suspension"
        );
        assert!(!host.resume_pending, "duplicate canonical resume");
        host.resume_pending = true;
        host.canonical_resumes += 1;
    });
}
#[unsafe(no_mangle)]
unsafe extern "C" fn start_timer(
    nanos: u64,
    periodic: u32,
    period: u64,
    present: u32,
    generation: u64,
    parent: u64,
    out: *mut u8,
) {
    assert_eq!((periodic, period, present), (0, 0, 1));
    assert!(nanos > 0);
    boundary(Boundary::StartTimer);
    let token = with_host(|host| {
        assert_eq!(host.owners.get(&parent).unwrap().kind, Kind::Wait);
        let token = host.admit(
            Kind::Timer,
            Token {
                generation,
                id: parent,
            },
        );
        host.timers.insert(
            token.id,
            Physical {
                deadline: host.now.checked_add(nanos).unwrap(),
                stopped: false,
                awaiting: false,
            },
        );
        host.timer_starts += 1;
        token
    });
    unsafe {
        token_reply(out, token);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn next_timer(generation: u64, id: u64, out: *mut u8) {
    let await_owner = with_host(|host| {
        assert!(!host.timers.get_mut(&id).unwrap().awaiting);
        host.timers.get_mut(&id).unwrap().awaiting = true;
        host.timer_awaits += 1;
        host.admit(Kind::Wait, Token { generation, id })
    });
    boundary(Boundary::AwaitTimer);
    let stopped = with_host(|host| {
        let timer = host.timers.get_mut(&id).unwrap();
        assert!(timer.awaiting);
        timer.awaiting = false;
        let stopped = timer.stopped;
        if !stopped {
            host.now = host.now.max(timer.deadline);
        }
        host.retire(await_owner);
        if stopped {
            host.timers.remove(&id);
            host.retire(Token { generation, id });
        }
        stopped
    });
    unsafe {
        out.write(u8::from(stopped));
        ptr::write_unaligned(out.add(8).cast::<u64>(), if stopped { 3 } else { 0 });
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn stop_timer(generation: u64, id: u64, out: *mut u8) {
    with_host(|host| {
        let timer = host
            .timers
            .get_mut(&id)
            .expect("stop original physical timer once");
        assert!(!timer.stopped);
        timer.stopped = true;
    });
    boundary(Boundary::StopTimer);
    with_host(|host| {
        if !host.timers.get(&id).unwrap().awaiting {
            host.timers.remove(&id);
            host.retire(Token { generation, id });
        }
    });
    unsafe {
        out.write(0);
    }
}

#[derive(Default)]
struct WakeState {
    cloned: Cell<usize>,
    woken: Cell<usize>,
    dropped: Cell<usize>,
}
// Single-thread controls use the exact RawWaker vtable so that clone/drop can
// enter the selected source. No native concurrency is implied by these hooks.
unsafe fn clone_waker(pointer: *const ()) -> RawWaker {
    let state = unsafe { &*pointer.cast::<WakeState>() };
    state.cloned.set(state.cloned.get() + 1);
    boundary(Boundary::CloneWaker);
    unsafe {
        Arc::increment_strong_count(pointer.cast::<WakeState>());
    }
    RawWaker::new(pointer, &VTABLE)
}
unsafe fn wake_waker(pointer: *const ()) {
    let state = unsafe { Arc::from_raw(pointer.cast::<WakeState>()) };
    state.woken.set(state.woken.get() + 1);
    boundary(Boundary::WakeWaker);
}
unsafe fn wake_by_ref(pointer: *const ()) {
    let state = unsafe { &*pointer.cast::<WakeState>() };
    state.woken.set(state.woken.get() + 1);
    boundary(Boundary::WakeWaker);
}
unsafe fn drop_waker(pointer: *const ()) {
    let state = unsafe { Arc::from_raw(pointer.cast::<WakeState>()) };
    state.dropped.set(state.dropped.get() + 1);
    boundary(Boundary::DropWaker);
}
static VTABLE: RawWakerVTable =
    RawWakerVTable::new(clone_waker, wake_waker, wake_by_ref, drop_waker);
fn waker() -> (Arc<WakeState>, Waker) {
    let state = Arc::new(WakeState::default());
    let pointer = Arc::into_raw(state.clone()).cast();
    let waker = unsafe { Waker::from_raw(RawWaker::new(pointer, &VTABLE)) };
    (state, waker)
}
fn poll_delay(delay: &mut futures_timer::Delay, waker: &Waker) -> Poll<()> {
    Pin::new(delay).poll(&mut Context::from_waker(waker))
}
