//! Hints for the compiler and processor on the owned-thread target.

#[stable(feature = "core_hint", since = "1.27.0")]
pub use core::hint::*;

/// Hints that the current thread is busy waiting.
#[inline]
#[stable(feature = "renamed_spin_loop", since = "1.49.0")]
pub fn spin_loop() {
    core::hint::spin_loop();
    #[cfg(all(target_arch = "wasm32", target_os = "unknown", target_vendor = "unknown", target_env = "", not(target_feature = "atomics")))]
    crate::sys::thread::lsf::runtime::after_contended_probe();
}
