mod condition;

use std::cell::{Cell, RefCell};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::sync::{mpsc, Condvar, Mutex};
use std::thread::{self, ThreadId};
use std::time::{Duration, Instant};

thread_local! { static LOCAL: Cell<u32> = const { Cell::new(0) }; }

/// The application can discard its JoinHandle. The host still owns the worker.
pub fn worker_exit(kind: &str, observe_join: bool) -> String {
    struct Finish(bool);
    impl Drop for Finish {
        fn drop(&mut self) {
            if self.0 {
                panic!("worker destructor failed");
            }
        }
    }

    let in_drop = kind == "drop-panic";
    let in_body = matches!(kind, "worker-panic" | "detached-panic");
    let (release, gate) = mpsc::channel::<()>();
    let (started, ready) = mpsc::sync_channel(0);
    let worker = thread::spawn(move || {
        let _finish = Finish(in_drop);
        started.send(()).unwrap();
        assert!(gate.recv().is_err());
        if in_body {
            panic!("accepted worker failed");
        }
        42
    });
    ready.recv().unwrap();
    if observe_join {
        drop(release);
        match worker.join() {
            Ok(value) => format!("joined={value}"),
            Err(_) => "observed worker panic".into(),
        }
    } else {
        drop(worker);
        // The sender is destroyed on return, after the handle is gone.
        "handle dropped".into()
    }
}

/// No runtime-visible pool or queue. The original buffered write must settle
/// even after the only handle that could join its thread has been dropped.
pub fn buffered_worker(fail: bool, observe_join: bool) -> String {
    use std::io::{self, BufWriter, Write};

    struct Output {
        entered: mpsc::SyncSender<()>,
        release: mpsc::Receiver<()>,
        written: usize,
        fail: bool,
    }

    impl Write for Output {
        fn write(&mut self, data: &[u8]) -> io::Result<usize> {
            // Short writes make a replay or a skipped suffix observable.
            assert_eq!(data, &b"accepted"[self.written..]);
            let n = 3.min(data.len());
            self.written += n;
            Ok(n)
        }

        fn flush(&mut self) -> io::Result<()> {
            assert_eq!(self.written, 8);
            self.entered.send(()).unwrap();
            assert!(self.release.recv().is_err());
            if self.fail {
                return Err(io::ErrorKind::BrokenPipe.into());
            }
            Ok(())
        }
    }

    let (entered, ready) = mpsc::sync_channel(0);
    let (release, wait) = mpsc::channel();
    let worker = thread::spawn(move || {
        let mut output = BufWriter::with_capacity(64, Output {
            entered, release: wait, written: 0, fail,
        });
        output.write_all(b"accepted").unwrap();
        assert_eq!(output.buffer().len(), 8);
        output.flush().expect("late flush failed");
        output.get_ref().written
    });
    ready.recv().unwrap();
    if observe_join {
        drop(release);
        match worker.join() {
            Ok(bytes) => format!("flushed={bytes}"),
            Err(_) => "observed flush panic".into(),
        }
    } else {
        drop(worker);
        // Only scope exit can release flush. The root has chosen the same
        // result for both paths and can no longer inspect the worker.
        "flush pending".into()
    }
}

pub fn rendezvous(kind: &str) -> String {
    use std::sync::{Barrier, OnceLock};

    match kind {
        "barrier" => {
            let barrier = Barrier::new(3);
            let leaders = [const { AtomicUsize::new(0) }; 16];
            let participate = || {
                for round in &leaders {
                    if barrier.wait().is_leader() {
                        round.fetch_add(1, Ordering::Relaxed);
                    }
                }
            };
            thread::scope(|scope| {
                scope.spawn(participate);
                scope.spawn(participate);
                participate();
            });
            assert!(leaders.iter().all(|count| count.load(Ordering::Relaxed) == 1));
            "16 generations, one leader each".into()
        }
        "once-wait" => {
            let value = OnceLock::<String>::new();
            let (entered, ready) = mpsc::channel();
            thread::scope(|scope| {
                let reader = || {
                    assert!(value.get().is_none());
                    entered.send(()).unwrap();
                    value.wait().clone()
                };
                let first = scope.spawn(reader);
                let second = scope.spawn(reader);
                ready.recv().unwrap();
                ready.recv().unwrap();
                value.set("published".into()).unwrap();
                assert_eq!(value.set("second".into()).unwrap_err(), "second");
                format!("{}:{}", first.join().unwrap(), second.join().unwrap())
            })
        }
        "channel-timeout" => {
            let (send, receive) = mpsc::sync_channel(0);
            let (start, go) = mpsc::channel();
            let worker = thread::spawn(move || {
                go.recv().unwrap();
                send.send(42).unwrap();
            });
            let wait = Duration::from_millis(8);
            let before = Instant::now();
            assert_eq!(receive.recv_timeout(wait), Err(mpsc::RecvTimeoutError::Timeout));
            assert!(before.elapsed() >= wait);
            start.send(()).unwrap();
            let value = receive.recv_timeout(Duration::from_secs(1)).unwrap();
            worker.join().unwrap();
            assert_eq!(receive.recv_timeout(wait), Err(mpsc::RecvTimeoutError::Disconnected));
            format!("timeout, received {value}, disconnected")
        }
        _ => panic!("unexpected rendezvous"),
    }
}

/// The first allocation stays live across the second worker's allocation.
/// The rendezvous also keeps the compiler from eliminating either buffer.
pub fn shared_heap(pair: bool) -> String {
    fn allocate() -> Vec<u8> {
        let mut pages = vec![0_u8; 16 * 1024 * 1024];
        for byte in pages.iter_mut().step_by(4096) {
            *byte = 1;
        }
        std::hint::black_box(pages)
    }

    fn checksum(pages: &[u8]) -> usize {
        pages.iter().step_by(4096).map(|&v| usize::from(v)).sum()
    }

    let (ready, entered) = mpsc::sync_channel(0);
    let (release, held) = mpsc::sync_channel(0);
    let first = thread::spawn(move || {
        let buffer = allocate();
        ready.send(()).unwrap();
        held.recv().unwrap();
        checksum(&buffer)
    });
    entered.recv().unwrap();
    let other = if pair {
        thread::spawn(|| checksum(&allocate())).join().unwrap()
    } else {
        0
    };
    release.send(()).unwrap();
    format!("touched 4KiB blocks={}", first.join().unwrap() + other)
}

/// The first stack remains live while Builder requests another one. Neither
/// worker needs a large heap allocation. A stock process can start both.
pub fn requested_stacks(pair: bool) -> String {
    let builder = || thread::Builder::new().stack_size(16 * 1024 * 1024);
    let (ready, entered) = mpsc::sync_channel(0);
    let (release, held) = mpsc::sync_channel(0);
    let first = builder()
        .spawn(move || {
            ready.send(()).unwrap();
            held.recv().unwrap();
            1
        })
        .unwrap();
    entered.recv().unwrap();
    let other = if pair {
        builder().spawn(|| 1).unwrap().join().unwrap()
    } else {
        0
    };
    release.send(()).unwrap();
    format!("joined 16MiB stacks={}", first.join().unwrap() + other)
}

pub fn worker_handoff(trap: bool) -> Result<String, String> {
    let (ready, entered) = mpsc::channel();
    let (release, held) = mpsc::channel();
    if LOCAL.with(|v| v.replace(71)) != 0 {
        return Err("root local reused".into());
    }
    let worker = thread::Builder::new()
        .spawn(move || {
            let original = LOCAL.with(|v| v.replace(93));
            ready.send(original).ok()?;
            held.recv().ok()?;
            Some(LOCAL.with(Cell::get))
        })
        .map_err(|e| e.to_string())?;
    if entered.recv() != Ok(0) || LOCAL.with(Cell::get) != 71 {
        return Err("worker local reused".into());
    }
    if trap {
        panic!("root interrupted with accepted worker");
    }
    release.send(()).map_err(|e| e.to_string())?;
    let value = worker.join().map_err(|_| "worker failed")?;
    if value != Some(93) {
        return Err("worker local changed".into());
    }
    Ok("root=71, worker=93, initial=0".into())
}

#[derive(Default)]
pub struct Exchange {
    value: Mutex<u32>,
    changed: Condvar,
}

impl Exchange {
    pub fn wait(&self, entered: mpsc::Sender<ThreadId>) -> u32 {
        LOCAL.with(|v| assert_eq!(v.replace(31), 0));
        let guard = self.value.lock().unwrap();
        entered.send(thread::current().id()).unwrap();
        let (guard, wake) = self
            .changed
            .wait_timeout_while(guard, Duration::from_secs(2), |value| *value == 0)
            .unwrap();
        assert!(!wake.timed_out());
        let published = *guard;
        let interval = Duration::from_millis(12);
        let start = Instant::now();
        let (guard, timeout) = self
            .changed
            .wait_timeout_while(guard, interval, |v| *v == published)
            .unwrap();
        assert!(timeout.timed_out() && start.elapsed() >= interval);
        drop(guard);
        let start = Instant::now();
        thread::sleep(interval);
        assert!(start.elapsed() >= interval);
        published + LOCAL.get()
    }

    pub fn signal(&self, entered: mpsc::Receiver<ThreadId>) {
        let waiting = entered.recv().unwrap();
        assert_ne!(thread::current().id(), waiting);
        LOCAL.with(|v| assert_eq!(v.replace(7), 0));
        let mut guard = self.value.lock().unwrap();
        *guard = 50 + LOCAL.get();
        self.changed.notify_one();
    }
}

struct OnWorkerExit(Arc<AtomicUsize>);

impl Drop for OnWorkerExit {
    fn drop(&mut self) {
        self.0.fetch_add(1, Ordering::SeqCst);
    }
}

thread_local! {
    static ON_EXIT: RefCell<Option<OnWorkerExit>> = const { RefCell::new(None) };
}

/// Borrow the caller's stack across two scoped workers and a channel rendezvous.
pub fn scoped_workers() -> String {
    let mut samples = [2_u32, 3, 7];
    let (first, last) = samples.split_at_mut(2);
    let exited = Arc::new(AtomicUsize::new(0));
    let caller = thread::current().id();
    let joined = thread::scope(|scope| {
        let (entered, observed) = mpsc::sync_channel(0);
        let (release, advance) = mpsc::sync_channel(0);
        let counter = Arc::clone(&exited);
        let worker = thread::Builder::new()
            .name(String::from("samples"))
            .spawn_scoped(scope, move || {
                assert_eq!(thread::current().name(), Some("samples"));
                ON_EXIT.with(|slot| {
                    assert!(slot.borrow_mut().replace(OnWorkerExit(counter)).is_none());
                });
                entered.send(thread::current().id()).unwrap();
                let factor = advance.recv().unwrap();
                for sample in first.iter_mut() {
                    *sample = *sample * factor + 1;
                }
                first.iter().sum::<u32>()
            })
            .unwrap();
        assert_ne!(observed.recv().unwrap(), caller);
        assert_eq!(exited.load(Ordering::SeqCst), 0);
        release.send(3).unwrap();
        let sum = worker.join().unwrap();
        assert_eq!(exited.load(Ordering::SeqCst), 1);
        // Returning from scope joins this second worker even without its handle.
        scope.spawn(move || last[0] += sum);
        sum
    });
    let count = exited.load(Ordering::SeqCst);
    format!("joined={joined}, samples={samples:?}, TLS drops={count}")
}

/// A caller and a scoped worker exchange 32 turns without an explicit yield.
pub fn guard_progress() -> String {
    use std::sync::{Mutex, RwLock};

    fn alternate<F: Fn(u32) -> bool + Sync>(advance: F) {
        let turns = |parity| {
            for turn in (parity..32).step_by(2) {
                assert!((0..1_000_000).any(|_| advance(turn)), "sibling did not release its guard");
            }
        };
        std::thread::scope(|scope| {
            scope.spawn(|| turns(1));
            turns(0);
        });
    }

    let mutex = Mutex::new(0);
    alternate(|turn| {
        let mut current = mutex.lock().unwrap();
        if *current != turn { return false; }
        *current += 1;
        true
    });
    let shared = RwLock::new(0);
    alternate(|turn| {
        if *shared.read().unwrap() != turn { return false; }
        let mut current = shared.write().unwrap();
        assert_eq!(*current, turn);
        *current += 1;
        true
    });
    format!("mutex={}, rwlock={}", mutex.into_inner().unwrap(), shared.into_inner().unwrap())
}

/// Exercise one failed nonblocking std operation while another thread owns the lock.
pub fn contended_probe(kind: &str) -> String {
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::{Mutex, RwLock, TryLockError, TryLockResult};

    const REQUIRED_MISSES: usize = 128;

    fn exercise<H, G>(held: H, probe: impl Fn() -> TryLockResult<G> + Sync) {
        let misses = AtomicUsize::new(0);
        std::thread::scope(|scope| {
            let observer = scope.spawn(|| {
                for _ in 0..1_000_000 {
                    match probe() {
                        Ok(_) => return,
                        Err(TryLockError::WouldBlock) => { misses.fetch_add(1, Ordering::Release); }
                        Err(TryLockError::Poisoned(_)) => panic!("unexpected poisoned probe"),
                    }
                }
                panic!("try-lock did not allow its owner to resume");
            });
            let turn = Mutex::new(());
            for _ in 0..1_000_000 {
                if misses.load(Ordering::Acquire) >= REQUIRED_MISSES { break; }
                drop(turn.lock().unwrap());
            }
            assert!(misses.load(Ordering::Acquire) >= REQUIRED_MISSES);
            drop(held);
            observer.join().unwrap();
        });
    }

    let mutex = Mutex::new(());
    let rwlock = RwLock::new(());
    match kind {
        "try-lock" => exercise(mutex.lock().unwrap(), || mutex.try_lock()),
        "try-read" => exercise(rwlock.write().unwrap(), || rwlock.try_read()),
        "try-write" => exercise(rwlock.read().unwrap(), || rwlock.try_write()),
        _ => panic!("unknown contention workload"),
    }
    format!("{kind}: owner released after {REQUIRED_MISSES} or more busy probes")
}

/// Retain a caller-sized Vec on a scoped worker until the caller observes its
/// capacity. The zero-capacity channels provide the two rendezvous points.
pub fn parked_capacity(bytes: usize) -> String {
    thread::scope(|scope| {
        let (ready, observe) = mpsc::sync_channel(0);
        let (release, parked) = mpsc::sync_channel(0);
        let worker = scope.spawn(move || {
            let mut payload = vec![0x5a_u8; bytes];
            for index in (0..payload.len()).step_by(4096) {
                payload[index] = (index / 4096) as u8;
            }
            ready.send(payload.capacity()).unwrap();
            parked.recv().unwrap();
            payload.into_iter().map(u64::from).sum::<u64>()
        });
        let capacity = observe.recv().unwrap();
        // Keep the worker's capture owned long enough for an independent
        // process to measure the live cell. Both reference and guest execute
        // the same blocking wait, including the empty and fresh baselines.
        thread::sleep(Duration::from_millis(1500));
        release.send(()).unwrap();
        let checksum = worker.join().unwrap();
        format!("length={bytes}, capacity={capacity}, checksum={checksum}")
    })
}

pub fn worker_owned_probe(kind: &str) {
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::{Mutex, RwLock, TryLockError, TryLockResult, mpsc};

    const REQUIRED_MISSES: usize = 128;

    fn poll<G>(misses: &AtomicUsize, mut probe: impl FnMut() -> TryLockResult<G>) {
        for _ in 0..1_000_000 {
            match probe() {
                Ok(_) => {
                    assert!(misses.load(Ordering::Acquire) >= REQUIRED_MISSES);
                    return;
                }
                Err(TryLockError::WouldBlock) => { misses.fetch_add(1, Ordering::Release); }
                Err(TryLockError::Poisoned(_)) => panic!("unexpected poisoned probe"),
            }
        }
        panic!("try-lock did not give the guard owner a turn");
    }

    let mutex = Mutex::new(());
    let rwlock = RwLock::new(());
    let misses = AtomicUsize::new(0);
    let (ready, receive) = mpsc::channel();
    std::thread::scope(|scope| {
        let signal = || {
            // The owner retains its guard until the other thread observed real
            // contention. Use ordinary guard releases to let the observer run.
            ready.send(()).unwrap();
            let turn = Mutex::new(());
            for _ in 0..1_000_000 {
                if misses.load(Ordering::Acquire) >= REQUIRED_MISSES { return; }
                drop(turn.lock().unwrap());
            }
            panic!("guard owner did not observe failed probes");
        };
        let (mutex, rwlock) = (&mutex, &rwlock);
        let worker = scope.spawn(move || match kind {
            "child-mutex" => { let _guard = mutex.lock().unwrap(); signal(); }
            "child-write" => { let _guard = rwlock.write().unwrap(); signal(); }
            _ => { let _guard = rwlock.read().unwrap(); signal(); }
        });
        receive.recv().unwrap();
        match kind {
            "child-mutex" => poll(&misses, || mutex.try_lock()),
            "child-write" => poll(&misses, || rwlock.try_read()),
            _ => poll(&misses, || rwlock.try_write()),
        }
        worker.join().unwrap();
    });
}

/// Finish every child before asking the platform for the next physical stack.
pub fn sequential_worker_starts() -> String {
    let mut joined = 0;
    for sequence in 0..16 {
        let start = || thread::Builder::new().spawn(move || sequence);
        match start() {
            Ok(worker) => {
                assert_eq!(worker.join().unwrap(), sequence);
                joined += 1;
            }
            Err(error) => {
                let retry = match start() {
                    Err(refused) => format!("{:?}", refused.kind()),
                    Ok(worker) => format!("joined-{}", worker.join().unwrap()),
                };
                return format!("joined={joined}, refused={:?}, retry={retry}", error.kind());
            }
        }
    }
    format!("joined={joined}, refused=none")
}

/// The initializer and observer both poll without spin hints, waits or yields.
/// Hold initialization open until the observer sees the in-progress state.
fn publication(kind: &str) {
    use std::sync::{LazyLock, Once, OnceLock};

    fn until(ready: impl Fn() -> bool) {
        for _ in 0..10_000_000 {
            if ready() {
                return;
            }
        }
        panic!("publisher did not resume");
    }

    let started = Once::new();
    let release = Once::new();
    let calls = AtomicUsize::new(0);
    let initialize = || {
        assert_eq!(calls.fetch_add(1, Ordering::Relaxed), 0);
        started.call_once(|| {});
        until(|| release.is_completed());
        String::from("published")
    };
    let once = Once::new();
    let cell = OnceLock::new();
    let lazy = LazyLock::new(initialize);
    let published = || match kind {
        "once-poll" => once.is_completed(),
        "once-lock-poll" => cell.get().is_some(),
        "lazy-lock-poll" => LazyLock::get(&lazy).is_some(),
        _ => unreachable!(),
    };
    thread::scope(|scope| {
        let worker = scope.spawn(|| match kind {
            "once-poll" => once.call_once(|| drop(initialize())),
            "once-lock-poll" => assert_eq!(cell.get_or_init(initialize), "published"),
            "lazy-lock-poll" => assert_eq!(LazyLock::force(&lazy), "published"),
            _ => unreachable!(),
        });
        until(|| started.is_completed());
        for _ in 0..128 {
            assert!(!published());
        }
        release.call_once(|| {});
        until(published);
        match kind {
            "once-poll" => once.call_once(|| panic!("duplicate initializer")),
            "once-lock-poll" => assert_eq!(cell.get().unwrap(), "published"),
            "lazy-lock-poll" => assert_eq!(LazyLock::get(&lazy).unwrap(), "published"),
            _ => unreachable!(),
        }
        assert_eq!(calls.load(Ordering::Relaxed), 1);
        worker.join().unwrap();
    });
}

/// Exercise completed std operations in an ordinary dependency. The atomics
/// publish progress only. None of the loops calls a scheduler API.
pub fn polling_workers(kind: &str) -> String {
    use std::sync::mpsc::{TryRecvError, TrySendError};

    const SAMPLES: usize = 128;

    fn wait_until(test: impl Fn() -> bool) {
        for _ in 0..10_000_000 {
            if test() {
                return;
            }
            std::hint::spin_loop();
        }
        panic!("sibling did not resume");
    }

    let observed = AtomicUsize::new(0);
    match kind {
        "exchange" | "weak-exchange" | "swap" | "read-before-retry" => {
            use std::sync::atomic::AtomicBool;
            let locked = AtomicBool::new(true);
            let entered = AtomicBool::new(false);
            thread::scope(|scope| {
                let worker = scope.spawn(|| {
                    entered.store(true, Ordering::Release);
                    match kind {
                        "swap" => condition::acquire_swap(&locked),
                        "read-before-retry" => condition::acquire_read_first(&locked),
                        "exchange" => condition::acquire(&locked),
                        _ => condition::acquire_weak(&locked),
                    }
                    assert_eq!(observed.load(Ordering::Relaxed), 71);
                    observed.store(93, Ordering::Relaxed);
                    locked.store(false, Ordering::Release);
                });
                condition::started(&entered);
                assert!(locked.load(Ordering::Acquire));
                observed.store(71, Ordering::Relaxed);
                locked.store(false, Ordering::Release);
                worker.join().unwrap();
                assert!(!locked.load(Ordering::Acquire));
                assert_eq!(observed.load(Ordering::Relaxed), 93);
            });
        }
        "ticket-lock" => {
            // Start with the caller holding MAX-1. The first worker queues
            // for MAX, then the second queues for zero. Neither may pass
            // the caller, even if the second worker runs first after release.
            let next = AtomicUsize::new(usize::MAX);
            let serving = AtomicUsize::new(usize::MAX - 1);
            let advance = || {
                let ticket = next.fetch_add(1, Ordering::Relaxed);
                condition::wait_turn(&serving, ticket);
                let expected = if ticket == usize::MAX { 71 } else { 82 };
                assert_eq!(observed.load(Ordering::Relaxed), expected);
                observed.store(expected + 11, Ordering::Relaxed);
                serving.fetch_add(1, Ordering::Release);
            };
            thread::scope(|scope| {
                let first = scope.spawn(advance);
                condition::wait_turn(&next, 0);
                let second = scope.spawn(advance);
                condition::wait_turn(&next, 1);
                assert_eq!(observed.load(Ordering::Relaxed), 0);
                observed.store(71, Ordering::Relaxed);
                serving.fetch_add(1, Ordering::Release);
                condition::wait_turn(&serving, 1);
                assert_eq!(observed.load(Ordering::Relaxed), 93);
                first.join().unwrap();
                second.join().unwrap();
            });
        }
        "word-lock" => {
            let word = AtomicUsize::new(1);
            thread::scope(|scope| {
                let worker = scope.spawn(|| {
                    observed.store(1, Ordering::Release);
                    condition::acquire_word(&word);
                    assert_eq!(observed.load(Ordering::Relaxed), 71);
                    observed.store(93, Ordering::Relaxed);
                    word.store(0, Ordering::Release);
                });
                condition::wait_turn(&observed, 1);
                observed.store(71, Ordering::Relaxed);
                word.store(0, Ordering::Release);
                condition::wait_turn(&word, 0);
                worker.join().unwrap();
                assert_eq!(observed.load(Ordering::Relaxed), 93);
            });
        }
        "atomic-handshake" | "scalar-fold" => {
            use std::sync::atomic::AtomicBool;
            let scalar = kind == "scalar-fold";
            let rounds = if scalar { 2 } else { 8 };
            let ready = AtomicBool::new(false);
            let request = AtomicUsize::new(0);
            let payload = AtomicUsize::new(0);
            thread::scope(|scope| {
                let worker = scope.spawn(|| {
                    condition::started(&ready);
                    for sequence in 1..=rounds {
                        condition::wait(&request, sequence);
                        assert_eq!(payload.load(Ordering::Relaxed), sequence * 17);
                        observed.store(sequence, Ordering::Release);
                    }
                });
                ready.store(true, Ordering::Release);
                for sequence in 1..=rounds {
                    payload.store(sequence * 17, Ordering::Relaxed);
                    request.store(sequence, Ordering::Release);
                    if scalar {
                        if sequence == 1 {
                            assert_eq!(condition::fingerprint(2_166_136_261, &[90; 8192]), 3_113_983_429);
                        } else {
                            assert_eq!(condition::accumulate(13, 4096), 1_849_034_765);
                        }
                        // Only the cooperative target promises a turn during
                        // this bounded computation. Stock Rust has no such bound.
                        #[cfg(target_arch = "wasm32")]
                        assert_eq!(observed.load(Ordering::Acquire), sequence);
                    }
                    condition::wait(&observed, sequence);
                }
                worker.join().unwrap();
            });
        }
        "once-poll" | "once-lock-poll" | "lazy-lock-poll" => publication(kind),
        "join-poll" | "scoped-join-poll" => {
            let (send, receive) = mpsc::channel::<usize>();
            let poll = |finished: &dyn Fn() -> bool| {
                for _ in 0..SAMPLES {
                    assert!(!finished());
                }
                send.send(37).unwrap();
                for _ in 0..10_000_000 {
                    if finished() {
                        assert!(finished());
                        return;
                    }
                }
                panic!("worker did not finish during join polling");
            };
            if kind == "join-poll" {
                let worker = thread::spawn(move || Box::new(receive.recv().unwrap() + 5));
                poll(&|| worker.is_finished());
                assert_eq!(*worker.join().unwrap(), 42);
            } else {
                let mut value = 5;
                thread::scope(|scope| {
                    let borrowed = &mut value;
                    let worker = scope.spawn(move || *borrowed += receive.recv().unwrap());
                    poll(&|| worker.is_finished());
                    worker.join().unwrap();
                });
                assert_eq!(value, 42);
            }
        }
        "spin-hint" => {
            thread::scope(|scope| {
                let child = scope.spawn(|| {
                    for round in 0..16 {
                        wait_until(|| observed.load(Ordering::Acquire) == round * 2 + 1);
                        observed.store(round * 2 + 2, Ordering::Release);
                    }
                });
                for round in 0..16 {
                    wait_until(|| observed.load(Ordering::Acquire) == round * 2);
                    observed.store(round * 2 + 1, Ordering::Release);
                }
                child.join().unwrap();
            });
            assert_eq!(observed.load(Ordering::Relaxed), 32);
        }
        "try-recv-empty" | "try-iter-empty" => {
            let (send, receive) = mpsc::channel();
            let counter = &observed;
            thread::scope(|scope| {
                let child = scope.spawn(move || {
                    for _ in 0..10_000_000 {
                        let next = if kind == "try-iter-empty" {
                            receive.try_iter().next()
                        } else {
                            match receive.try_recv() {
                                Ok(value) => Some(value),
                                Err(TryRecvError::Empty) => None,
                                Err(TryRecvError::Disconnected) => panic!("early channel close"),
                            }
                        };
                        if let Some(value) = next {
                            assert_eq!(value, 73);
                            return;
                        }
                        counter.fetch_add(1, Ordering::Release);
                    }
                    panic!("empty probes did not let the sender run");
                });
                wait_until(|| observed.load(Ordering::Acquire) >= SAMPLES);
                send.send(73).unwrap();
                child.join().unwrap();
            });
        }
        "try-send-full" => {
            let (send, receive) = mpsc::sync_channel(1);
            send.send(Box::new(19)).unwrap();
            let counter = &observed;
            thread::scope(|scope| {
                let child = scope.spawn(move || {
                    let mut pending = Box::new(73);
                    let identity = std::ptr::from_ref(&*pending);
                    for _ in 0..10_000_000 {
                        match send.try_send(pending) {
                            Ok(()) => return,
                            Err(TrySendError::Full(value)) => {
                                assert_eq!(std::ptr::from_ref(&*value), identity);
                                pending = value;
                                counter.fetch_add(1, Ordering::Release);
                            }
                            Err(TrySendError::Disconnected(_)) => panic!("early channel close"),
                        }
                    }
                    panic!("full probes did not let the receiver run");
                });
                wait_until(|| observed.load(Ordering::Acquire) >= SAMPLES);
                assert_eq!(*receive.recv().unwrap(), 19);
                child.join().unwrap();
                assert_eq!(*receive.recv().unwrap(), 73);
                assert_eq!(receive.try_recv(), Err(TryRecvError::Disconnected));
            });
        }
        _ => unreachable!(),
    }
    format!("{kind}: independently scheduled")
}
