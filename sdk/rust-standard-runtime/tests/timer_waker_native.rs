// SPDX-License-Identifier: MIT OR Apache-2.0
//! Actual affine owner and RawWaker source, with an explicit original-ledger
//! port. Panic controls observe retained owners; they do not prove that the
//! production Store teardown has reclaimed allocations or native host frames.
#![allow(dead_code)]
use std::cell::{Cell, RefCell};
use std::collections::BTreeMap;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::Arc;
use std::task::{RawWaker, RawWakerVTable, Waker};
pub use std::{mem, ptr, task};
pub mod alloc {
    pub use std::alloc::{GlobalAlloc, Layout, System};
}
#[path = "../runtime_owner.rs"]
mod owner;
#[path = "../timer_waker.rs"]
mod timer_waker;
use owner::{Error, Kind, Token};
use timer_waker::OwnedWaker;

const PARENT: Token = Token {
    generation: 71,
    id: 8,
};
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Event {
    Admit,
    Clone,
    Wake,
    WakeByRef,
    Drop,
    Settle,
}
#[derive(Default)]
struct Ledger {
    next: u64,
    live: BTreeMap<u64, Token>,
    events: Vec<Event>,
    refuse: bool,
    callback: Option<(Event, Box<dyn FnOnce()>)>,
}
thread_local! { static LEDGER: RefCell<Ledger> = RefCell::new(Ledger::default()); }
fn ledger<R>(f: impl FnOnce(&mut Ledger) -> R) -> R {
    LEDGER.with(|ledger| f(&mut ledger.borrow_mut()))
}
fn event(event: Event) {
    let callback = ledger(|ledger| {
        ledger.events.push(event);
        if ledger.callback.as_ref().is_some_and(|(at, _)| *at == event) {
            ledger.callback.take().map(|(_, callback)| callback)
        } else {
            None
        }
    });
    if let Some(callback) = callback {
        callback();
    }
}
fn on(at: Event, callback: impl FnOnce() + 'static) {
    ledger(|ledger| {
        assert!(ledger.callback.is_none());
        ledger.callback = Some((at, Box::new(callback)));
    });
}
fn live() -> usize {
    ledger(|ledger| ledger.live.len())
}
fn events() -> Vec<Event> {
    ledger(|ledger| ledger.events.clone())
}
fn reset() {
    ledger(|ledger| {
        assert!(
            ledger.live.is_empty(),
            "previous native control retained actual owners"
        );
        assert!(ledger.callback.is_none());
        *ledger = Ledger::default();
    });
}
// Deliberately separate from settle. Native unwind is used to inspect the
// failed-generation retention policy. Only the test's ledger view is discarded
// at this explicit simulated Store boundary; production deallocation is NOT
// claimed by removing these observations.
fn discard_failed_observations(expected: usize) {
    ledger(|ledger| {
        assert_eq!(ledger.live.len(), expected);
        assert!(ledger.callback.is_none());
        assert!(!ledger.events.contains(&Event::Settle));
        ledger.live.clear();
    });
}

#[unsafe(no_mangle)]
unsafe extern "C" fn register(kind: u32, present: u32, generation: u64, parent: u64, out: *mut u8) {
    assert_eq!(kind, Kind::Native as u32);
    assert_eq!(present, 1);
    assert_eq!(
        Token {
            generation,
            id: parent
        },
        PARENT
    );
    event(Event::Admit);
    if ledger(|ledger| ledger.refuse) {
        unsafe {
            out.write(1);
            out.add(8).write(2);
        }
        return;
    }
    let id = ledger(|ledger| {
        ledger.next += 1;
        let id = ledger.next;
        assert!(ledger.live.insert(id, PARENT).is_none());
        id
    });
    unsafe {
        out.write(0);
        ptr::copy_nonoverlapping(generation.to_le_bytes().as_ptr(), out.add(8), 8);
        ptr::copy_nonoverlapping(id.to_le_bytes().as_ptr(), out.add(16), 8);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn settle(generation: u64, id: u64, out: *mut u8) {
    assert_eq!(generation, PARENT.generation);
    assert!(ledger(|ledger| ledger.live.contains_key(&id)));
    event(Event::Settle);
    assert_eq!(ledger(|ledger| ledger.live.remove(&id)), Some(PARENT));
    unsafe {
        out.write(0);
    }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn park(_: u64, _: u64, _: *mut u8) {
    unreachable!()
}
#[unsafe(no_mangle)]
unsafe extern "C" fn wake(_: u64, _: u64, _: *mut u8) {
    unreachable!()
}

#[derive(Default)]
struct Counts {
    clones: Cell<usize>,
    wakes: Cell<usize>,
    drops: Cell<usize>,
}
unsafe fn clone_raw(pointer: *const ()) -> RawWaker {
    let counts = unsafe { &*pointer.cast::<Counts>() };
    counts.clones.set(counts.clones.get() + 1);
    event(Event::Clone);
    unsafe {
        Arc::increment_strong_count(pointer.cast::<Counts>());
    }
    RawWaker::new(pointer, &VTABLE)
}
unsafe fn wake_raw(pointer: *const ()) {
    let counts = unsafe { Arc::from_raw(pointer.cast::<Counts>()) };
    counts.wakes.set(counts.wakes.get() + 1);
    event(Event::Wake);
}
unsafe fn wake_ref_raw(pointer: *const ()) {
    let counts = unsafe { &*pointer.cast::<Counts>() };
    counts.wakes.set(counts.wakes.get() + 1);
    event(Event::WakeByRef);
}
unsafe fn drop_raw(pointer: *const ()) {
    let counts = unsafe { Arc::from_raw(pointer.cast::<Counts>()) };
    counts.drops.set(counts.drops.get() + 1);
    event(Event::Drop);
}
static VTABLE: RawWakerVTable = RawWakerVTable::new(clone_raw, wake_raw, wake_ref_raw, drop_raw);
fn waker() -> (Arc<Counts>, Waker) {
    let counts = Arc::new(Counts::default());
    let pointer = Arc::into_raw(counts.clone()).cast();
    (counts, unsafe {
        Waker::from_raw(RawWaker::new(pointer, &VTABLE))
    })
}

#[test]
fn actual_owner_is_admitted_before_raw_clone_and_settled_after_raw_drop() {
    reset();
    let (counts, waker) = waker();
    on(Event::Clone, || assert_eq!(live(), 1));
    let owned = OwnedWaker::new(&waker, PARENT).unwrap();
    assert_eq!(events(), [Event::Admit, Event::Clone]);
    on(Event::Drop, || assert_eq!(live(), 1));
    drop(owned);
    assert_eq!(
        events(),
        [Event::Admit, Event::Clone, Event::Drop, Event::Settle]
    );
    assert_eq!(live(), 0);
    assert_eq!(counts.clones.get(), 1);
    assert_eq!(counts.drops.get(), 1);
    assert_eq!(Arc::strong_count(&counts), 2);
    drop(waker);
    assert_eq!(Arc::strong_count(&counts), 1);
}

#[test]
fn consuming_wake_retains_original_owner_through_the_entire_callback() {
    reset();
    let (counts, waker) = waker();
    let owned = OwnedWaker::new(&waker, PARENT).unwrap();
    on(Event::Wake, || {
        assert_eq!(live(), 1);
        assert!(!events().contains(&Event::Settle));
    });
    owned.wake();
    assert_eq!(
        events(),
        [Event::Admit, Event::Clone, Event::Wake, Event::Settle]
    );
    assert_eq!(counts.wakes.get(), 1);
    assert_eq!(counts.drops.get(), 0);
    assert_eq!(live(), 0);
    drop(waker);
}

#[test]
fn identity_comparison_never_executes_raw_clone_drop_or_wake() {
    reset();
    let (_, first) = waker();
    let (_, second) = waker();
    let owned = OwnedWaker::new(&first, PARENT).unwrap();
    let before = events();
    for _ in 0..100 {
        assert!(owned.will_wake(&first));
        assert!(!owned.will_wake(&second));
    }
    assert_eq!(events(), before);
    assert_eq!(live(), 1);
    drop(owned);
    drop(first);
    drop(second);
    assert_eq!(live(), 0);
}

#[test]
fn refused_admission_never_clones_or_consumes_the_callers_waker() {
    reset();
    let (counts, waker) = waker();
    ledger(|ledger| ledger.refuse = true);
    assert!(matches!(
        OwnedWaker::new(&waker, PARENT),
        Err(Error::ResourceExhausted)
    ));
    assert_eq!(events(), [Event::Admit]);
    assert_eq!(live(), 0);
    assert_eq!(counts.clones.get(), 0);
    assert_eq!(Arc::strong_count(&counts), 2);
    waker.wake_by_ref();
    assert_eq!(counts.wakes.get(), 1);
    drop(waker);
}

#[test]
fn invalid_parent_is_rejected_without_even_calling_the_original_broker() {
    reset();
    let (counts, waker) = waker();
    for parent in [
        Token {
            generation: 0,
            id: 1,
        },
        Token {
            generation: 1,
            id: 0,
        },
        Token {
            generation: 0,
            id: 0,
        },
    ] {
        assert!(matches!(
            OwnedWaker::new(&waker, parent),
            Err(Error::InvalidToken)
        ));
    }
    assert!(events().is_empty());
    assert_eq!(counts.clones.get(), 0);
    drop(waker);
}

#[test]
fn clone_panic_retains_the_admitted_owner_instead_of_refunding_unknown_capture() {
    reset();
    let (counts, waker) = waker();
    on(Event::Clone, || {
        assert_eq!(live(), 1);
        panic!("clone control failure after admission");
    });
    let failed = catch_unwind(AssertUnwindSafe(|| OwnedWaker::new(&waker, PARENT)));
    assert!(failed.is_err());
    assert_eq!(live(), 1);
    assert_eq!(events(), [Event::Admit, Event::Clone]);
    assert_eq!(counts.clones.get(), 1);
    assert_eq!(Arc::strong_count(&counts), 2);
    drop(waker);
    discard_failed_observations(1);
}

#[test]
fn consuming_wake_panic_does_not_run_owner_drop_during_native_unwind() {
    reset();
    let (counts, waker) = waker();
    let owned = OwnedWaker::new(&waker, PARENT).unwrap();
    on(Event::Wake, || {
        assert_eq!(live(), 1);
        panic!("wake callback did not return normally");
    });
    assert!(catch_unwind(AssertUnwindSafe(|| owned.wake())).is_err());
    assert_eq!(live(), 1);
    assert_eq!(events(), [Event::Admit, Event::Clone, Event::Wake]);
    assert_eq!(counts.wakes.get(), 1);
    assert_eq!(counts.drops.get(), 0);
    drop(waker);
    discard_failed_observations(1);
}

#[test]
fn raw_destructor_panic_keeps_native_ownership_after_actual_drop_started() {
    reset();
    let (counts, waker) = waker();
    let owned = OwnedWaker::new(&waker, PARENT).unwrap();
    on(Event::Drop, || {
        assert_eq!(live(), 1);
        panic!("raw destructor interrupted");
    });
    assert!(catch_unwind(AssertUnwindSafe(|| drop(owned))).is_err());
    assert_eq!(live(), 1);
    assert_eq!(counts.drops.get(), 1);
    assert_eq!(events(), [Event::Admit, Event::Clone, Event::Drop]);
    drop(waker);
    discard_failed_observations(1);
}

#[test]
fn nested_registration_during_clone_has_distinct_affine_ownership() {
    reset();
    let (_, first) = waker();
    let (_, second) = waker();
    on(Event::Clone, move || {
        assert_eq!(live(), 1);
        let inner = OwnedWaker::new(&second, PARENT).unwrap();
        assert_eq!(live(), 2);
        inner.wake();
        assert_eq!(live(), 1);
    });
    let outer = OwnedWaker::new(&first, PARENT).unwrap();
    assert_eq!(live(), 1);
    drop(outer);
    assert_eq!(live(), 0);
    assert_eq!(events().iter().filter(|&&e| e == Event::Admit).count(), 2);
    assert_eq!(events().iter().filter(|&&e| e == Event::Settle).count(), 2);
    drop(first);
}

#[test]
fn a_raw_waker_shared_by_many_timers_keeps_one_owner_per_registration() {
    reset();
    let (counts, waker) = waker();
    let mut owned: Vec<_> = (0..64)
        .map(|_| OwnedWaker::new(&waker, PARENT).unwrap())
        .collect();
    assert_eq!(live(), 64);
    assert_eq!(counts.clones.get(), 64);
    assert_eq!(Arc::strong_count(&counts), 66);
    for _ in 0..32 {
        owned.pop().unwrap().wake();
    }
    assert_eq!(live(), 32);
    assert_eq!(counts.wakes.get(), 32);
    drop(owned);
    assert_eq!(live(), 0);
    assert_eq!(counts.drops.get(), 32);
    assert_eq!(Arc::strong_count(&counts), 2);
    drop(waker);
}
