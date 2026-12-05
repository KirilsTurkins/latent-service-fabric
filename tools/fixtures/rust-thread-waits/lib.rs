use std::cell::Cell;
use std::sync::{mpsc, Condvar, Mutex};
use std::thread::{self, ThreadId};
use std::time::{Duration, Instant};

thread_local! { static LOCAL: Cell<u32> = const { Cell::new(0) }; }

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
