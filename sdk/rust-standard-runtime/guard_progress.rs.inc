#[inline(never)]
pub(crate) fn after_guard_release() {
    use crate::sync::atomic::{AtomicU8, Ordering};
    // Completed releases and contended probes share one byte in this activation.
    static OPERATIONS: AtomicU8 = AtomicU8::new(0);
    if !existing().is_null()
        && OPERATIONS.fetch_add(1, Ordering::Relaxed) % 64 == 63
        && reg(|registry| registry.can_schedule_child())
    {
        yield_eligible();
    }
}
pub(crate) use after_guard_release as after_contended_probe;
