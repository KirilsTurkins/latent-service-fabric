// The original channel operation has returned and released its internal guards.
// Keep the observed result on its owner's stack throughout an optional turn.
#[inline]
fn lsf_try_recv<T>(result: Result<T, TryRecvError>) -> Result<T, TryRecvError> {
    #[cfg(all(target_arch = "wasm32", target_os = "unknown", target_vendor = "unknown", target_env = "", not(target_feature = "atomics")))]
    if matches!(result, Err(TryRecvError::Empty)) {
        crate::sys::thread::lsf::runtime::after_contended_probe();
    }
    result
}

#[inline]
fn lsf_try_send<T>(result: Result<(), TrySendError<T>>) -> Result<(), TrySendError<T>> {
    #[cfg(all(target_arch = "wasm32", target_os = "unknown", target_vendor = "unknown", target_env = "", not(target_feature = "atomics")))]
    if matches!(result, Err(TrySendError::Full(_))) {
        crate::sys::thread::lsf::runtime::after_contended_probe();
    }
    result
}
