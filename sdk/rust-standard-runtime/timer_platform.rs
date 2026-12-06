// SPDX-License-Identifier: MIT OR Apache-2.0
//! Concrete selected-PAL operations used by the bounded timer driver. Native
//! controls replace these ports explicitly; they do not prove engine progress.
use super::executor_root::{self, Callbacks};
use super::owner::Token;
use super::timer_driver;
use crate::io;
use crate::ptr::NonNull;
pub(crate) use crate::sys::thread::lsf::wait::WaitQueue as Queue;

pub(crate) fn now() -> u64 {
    // Same exact synchronous scalar import as the maintained standard clock
    // PAL. No wall conversion, host-native clock or hidden authority is added.
    unsafe { monotonic_now() }
}

pub(crate) fn yield_now() {
    // Use the ordinary selected thread PAL's eligible-sibling handoff. This
    // does not install a second scheduler or request an ambient native thread.
    crate::thread::yield_now();
}

pub(crate) fn spawn(service: Token, generation: u64) -> io::Result<()> {
    let handle = crate::thread::Builder::new()
        .name("lsf-timer-driver".into())
        .spawn(move || timer_driver::run(service, generation))?;
    // Detach only the user JoinHandle. The selected PAL keeps its real Task,
    // Packet, context, TLS and frames charged and reaps them at root drain.
    // Empty deadline queues park this same worker without a physical Timer.
    // Root drain wakes and closes it after all accepted work has settled.
    drop(handle);
    Ok(())
}

/// Transfer the one actual SystemOwned service allocation to normal root drain.
/// No application-defined callback or extra host ABI is installed.
pub(crate) unsafe fn register(pointer: NonNull<()>) -> io::Result<()> {
    unsafe {
        executor_root::register(
            pointer,
            Callbacks {
                progress: timer_driver::progress,
                release: timer_driver::release,
            },
        )
    }
    .map(|_| ())
}

pub(crate) fn changed() {
    executor_root::changed();
}

#[cfg_attr(
    target_arch = "wasm32",
    link(wasm_import_module = "latent:clock/monotonic@0.1.0")
)]
unsafe extern "C" {
    #[link_name = "now-nanos"]
    fn monotonic_now() -> u64;
}
