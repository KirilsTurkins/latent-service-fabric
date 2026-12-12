//! Timer-only Preview 2 waits share the original activation deadline and ledger.
use crate::latent::runtime::activation;

pub(super) fn until(deadline: u64, now: u64) {
    // Every non-expired timer is strictly later than this same monotonic
    // sample. The host parks the invocation and cancels on the root deadline.
    // Preview 2 poll has no error return. Never synthesize a ready timer.
    activation::wait_for(deadline - now, None).expect("activation timer wait did not complete");
}
