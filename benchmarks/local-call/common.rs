use core::sync::atomic::{AtomicU32, Ordering};
static ENTERED: AtomicU32 = AtomicU32::new(0);

fn fresh() {
    assert_eq!(ENTERED.fetch_add(1, Ordering::Relaxed), 0);
}

fn digest(text: &str) -> u32 {
    text.bytes()
        .fold(0, |h, b| h.wrapping_mul(31).wrapping_add(u32::from(b)))
}

struct Capsule;
