#[inline(never)]
pub(crate) fn after_guard_release() {
    use crate::sync::atomic::{AtomicU8, Ordering};
    // One byte in this activation's existing linear memory. The registry and
    // stack layouts also serve existing components and never grow for a turn.
    static RELEASES: AtomicU8 = AtomicU8::new(0);
    if !existing().is_null()
        && RELEASES.fetch_add(1, Ordering::Relaxed) % 64 == 63
        && reg(|registry| registry.can_schedule_child())
    {
        yield_eligible();
    }
}

