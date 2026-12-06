// SPDX-License-Identifier: MIT OR Apache-2.0
// Exercise the real timer driver, registry, owners and Waker. The native ports
// provide a controllable monotonic clock and an explicitly scheduled worker.
pub use std::{array, cell, io, time};
#[path = "../timer_driver.rs"]
mod timer_driver;
#[path = "../timer_registry.rs"]
mod timer_registry;

mod executor_root {
    #[derive(Debug, PartialEq, Eq)]
    pub(crate) enum Progress {
        Pending,
        Quiescent,
        Releasable,
    }
}

#[derive(Default)]
struct TimerPorts {
    now: u64,
    task: Option<Token>,
    service: Option<ptr::NonNull<()>>,
    worker: Option<(Owner, Token, u64)>,
    rearm_on_wait: Option<(timer_driver::Handle, u64)>,
    fail_spawn: bool,
    completed_waits: usize,
    cancelled_waits: usize,
    idle_waits: usize,
}
std::thread_local! { static TIMERS: RefCell<TimerPorts> = RefCell::new(TimerPorts::default()); }

fn current_task() -> Token {
    TIMERS.with(|t| t.borrow().task.unwrap())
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
        AllocationError::Allocation => io::Error::from(io::ErrorKind::OutOfMemory),
    }
}

mod timer_platform {
    use super::*;
    pub(crate) fn now() -> u64 {
        TIMERS.with(|t| t.borrow().now)
    }
    pub(crate) fn changed() {}
    pub(crate) fn yield_now() {
        // This finite legacy fixture has fewer than one delivery quantum.
        panic!("unexpected batch yield in single-delivery owner control");
    }
    pub(crate) unsafe fn register(p: ptr::NonNull<()>) -> io::Result<()> {
        assert_eq!(
            unsafe { timer_driver::progress(p) },
            executor_root::Progress::Pending
        );
        TIMERS.with(|t| assert!(t.borrow_mut().service.replace(p).is_none()));
        Ok(())
    }
    pub(crate) fn spawn(service: Token, generation: u64) -> io::Result<()> {
        if TIMERS.with(|t| t.borrow().fail_spawn) {
            return Err(io::Error::from(io::ErrorKind::WouldBlock));
        }
        let task = Owner::admit(Kind::Task, Some(current_task())).map_err(io_error)?;
        TIMERS.with(|t| {
            assert!(
                t.borrow_mut()
                    .worker
                    .replace((task, service, generation))
                    .is_none()
            )
        });
        Ok(())
    }

    pub(crate) struct Queue(cell::Cell<bool>, cell::Cell<bool>);
    impl Queue {
        pub(crate) fn new() -> Self {
            Self(cell::Cell::new(false), cell::Cell::new(false))
        }
        pub(crate) fn notify_all(&self) {
            if self.0.get() {
                self.1.set(true);
            }
        }
        pub(crate) fn is_empty(&self) -> bool {
            !self.0.get()
        }
        pub(crate) fn prepare(&self, delay: Option<time::Duration>) -> Wait<'_> {
            assert!(!self.0.replace(true));
            self.1.set(false);
            let rearm = TIMERS.with(|t| t.borrow_mut().rearm_on_wait.take());
            if let Some((handle, nanos)) = rearm {
                timer_driver::reset(handle, nanos).unwrap();
            }
            Wait(
                self,
                delay.map(|value| value.as_nanos().try_into().unwrap()),
            )
        }
    }

    pub(crate) struct Wait<'a>(&'a Queue, Option<u64>);
    impl Wait<'_> {
        pub(crate) fn cancel(self) {
            assert!(self.0.0.replace(false));
            TIMERS.with(|t| t.borrow_mut().cancelled_waits += 1);
        }
        pub(crate) fn wait(self) -> bool {
            if let Some(duration) = self.1 {
                assert!(self.0.0.replace(false));
                TIMERS.with(|t| {
                    let mut t = t.borrow_mut();
                    t.now += duration;
                    t.completed_waits += 1;
                });
                false
            } else {
                // Explicit source-control root scheduling, not a canonical
                // engine: an empty timer driver requests an untimed wait and
                // real production progress must notify that wait before exit.
                let pointer = TIMERS.with(|t| t.borrow().service.unwrap());
                assert_eq!(
                    unsafe { timer_driver::progress(pointer) },
                    executor_root::Progress::Pending
                );
                assert!(self.0.1.replace(false), "idle stop was not notified");
                assert!(self.0.0.replace(false));
                TIMERS.with(|t| t.borrow_mut().idle_waits += 1);
                true
            }
        }
    }
}

fn run_timer_worker() {
    let (worker, service, generation) = TIMERS.with(|t| t.borrow_mut().worker.take().unwrap());
    let previous = TIMERS.with(|t| t.borrow_mut().task.replace(worker.token()));
    timer_driver::run(service, generation);
    TIMERS.with(|t| t.borrow_mut().task = previous);
    drop(worker);
}

fn release_timer_service() {
    let p = TIMERS.with(|t| t.borrow_mut().service.take().unwrap());
    assert_eq!(
        unsafe { timer_driver::progress(p) },
        executor_root::Progress::Releasable
    );
    unsafe { timer_driver::release(p) };
}

fn live_kind(kind: Kind) -> usize {
    PORTS.with(|p| {
        p.borrow()
            .live
            .values()
            .filter(|v| **v == kind as u32)
            .count()
    })
}

struct CancelOnWake(timer_driver::Handle, std::sync::atomic::AtomicUsize);
impl task::Wake for CancelOnWake {
    fn wake(self: std::sync::Arc<Self>) {
        assert_eq!(timer_platform::now(), 105);
        assert_eq!(live_kind(Kind::Timer), 1);
        assert_eq!(live_kind(Kind::Native), 2);
        timer_driver::cancel(self.0).unwrap();
        assert_eq!(live_kind(Kind::Result), 0);
        assert_eq!(
            live_kind(Kind::Timer),
            1,
            "the current dispatch still owns its timer"
        );
        self.1.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    }
}

#[test]
fn actual_timer_driver_rechecks_wait_admission_and_retains_owners_through_reentrant_wake() {
    use executor_root::Progress;
    use std::sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    };
    use timer_registry::Readiness;
    reset();
    let task = Owner::admit(Kind::Task, None).unwrap();
    TIMERS.with(|t| {
        let mut t = t.borrow_mut();
        t.now = 100;
        t.task = Some(task.token());
    });

    let pending = timer_driver::create(70).unwrap();
    let abandoned = timer_driver::create(12).unwrap();
    timer_driver::cancel(abandoned).unwrap();
    assert!(timer_driver::readiness(abandoned).is_err());
    let observer = Arc::new(CancelOnWake(pending, AtomicUsize::new(0)));
    let waker = task::Waker::from(observer.clone());
    for _ in 0..2 {
        assert_eq!(
            timer_driver::poll(pending, &waker).unwrap(),
            Readiness::Pending
        );
        assert_eq!(
            live_kind(Kind::Native),
            2,
            "repeat polls retain a single Waker owner"
        );
    }
    TIMERS.with(|t| t.borrow_mut().rearm_on_wait = Some((pending, 5)));
    run_timer_worker();
    assert_eq!(observer.1.load(Ordering::SeqCst), 1);
    TIMERS.with(|t| {
        let t = t.borrow();
        assert_eq!((t.cancelled_waits, t.completed_waits), (1, 1));
        assert_eq!(t.idle_waits, 1);
    });
    assert!(timer_driver::readiness(pending).is_err());
    release_timer_service();
    assert_eq!(live(), 1);

    let next = timer_driver::create(3).unwrap();
    assert_ne!(pending.service, next.service);
    run_timer_worker();
    assert_eq!(timer_driver::readiness(next).unwrap(), Readiness::Ready);
    let p = TIMERS.with(|t| t.borrow().service.unwrap());
    assert_eq!(unsafe { timer_driver::progress(p) }, Progress::Quiescent);
    timer_driver::cancel(next).unwrap();
    release_timer_service();

    TIMERS.with(|t| t.borrow_mut().fail_spawn = true);
    assert_eq!(
        timer_driver::create(5).unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    release_timer_service();
    drop(task);
    assert_eq!(live(), 0);
    assert!(PORTS.with(|p| p.borrow().allocations.is_empty()));
}
