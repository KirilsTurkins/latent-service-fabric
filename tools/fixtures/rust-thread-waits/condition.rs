use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

pub fn fingerprint(mut hash: u32, bytes: &[u8]) -> u32 {
    for &byte in bytes {
        hash ^= byte as u32;
        hash = hash.wrapping_mul(16_777_619);
    }
    hash
}

pub fn accumulate(mut value: u32, count: u32) -> u32 {
    for index in 0..count {
        value = value.wrapping_mul(31);
        value = value.wrapping_add(index);
    }
    value
}

pub fn started(ready: &AtomicBool) {
    while !ready.load(Ordering::Acquire) {}
}

pub fn wait(counter: &AtomicUsize, sequence: usize) {
    while counter.load(Ordering::Acquire) != sequence {}
}

pub fn wait_turn(serving: &AtomicUsize, ticket: usize) {
    loop {
        if serving.load(Ordering::Acquire) == ticket {
            return;
        }
    }
}

pub fn acquire_word(word: &AtomicUsize) {
    loop {
        if word.compare_exchange_weak(0, 1, Ordering::Acquire, Ordering::Relaxed).is_ok() {
            break;
        }
    }
}

pub fn acquire_swap(locked: &AtomicBool) {
    while locked.swap(true, Ordering::Acquire) {}
}

pub fn acquire_read_first(locked: &AtomicBool) {
    while locked.swap(true, Ordering::AcqRel) {
        while locked.load(Ordering::Relaxed) {}
    }
}

pub fn acquire(locked: &AtomicBool) {
    while locked
        .compare_exchange(false, true, Ordering::Acquire, Ordering::Relaxed)
        .is_err()
    {}
}

pub fn acquire_weak(locked: &AtomicBool) {
    while locked
        .compare_exchange_weak(false, true, Ordering::AcqRel, Ordering::Acquire)
        .is_err()
    {}
}
