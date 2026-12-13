use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

pub fn started(ready: &AtomicBool) {
    while !ready.load(Ordering::Acquire) {}
}

pub fn wait(counter: &AtomicUsize, sequence: usize) {
    while counter.load(Ordering::Acquire) != sequence {}
}
