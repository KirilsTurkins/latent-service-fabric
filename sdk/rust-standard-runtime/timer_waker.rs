// SPDX-License-Identifier: MIT OR Apache-2.0
//! A wake registration retains its original Native owner through the actual
//! RawWaker clone/drop/wake operation. The owner is a count, not a byte quota;
//! captured Arc allocations retain their normal Wasm linear-memory charge.
use super::owner::{Error, Kind, Owner, Token};
use crate::mem::{self, ManuallyDrop};
use crate::task::Waker;

pub(crate) struct OwnedWaker {
    waker: ManuallyDrop<Waker>,
    owner: ManuallyDrop<Owner>,
}

impl OwnedWaker {
    pub(crate) fn new(waker: &Waker, parent: Token) -> Result<Self, Error> {
        let owner = ManuallyDrop::new(Owner::admit(Kind::Native, Some(parent))?);
        // RawWaker::clone is arbitrary captured code. If it fails, retaining
        // the owner until failed-Store teardown is intentional, including in
        // a native unwind control. Never refund a partially cloned capture.
        let waker = waker.clone();
        Ok(Self {
            waker: ManuallyDrop::new(waker),
            owner,
        })
    }

    pub(crate) fn will_wake(&self, other: &Waker) -> bool {
        // Waker::will_wake compares the data/vtable identities; it invokes no
        // callback and is permitted inside the driver's bounded Copy boundary.
        self.waker.will_wake(other)
    }

    pub(crate) fn wake(self) {
        let mut this = ManuallyDrop::new(self);
        let waker = unsafe { ManuallyDrop::take(&mut this.waker) };
        waker.wake();
        // The consumed Waker's actual vtable operation returned. A panic above
        // leaves both its Native identity and the caller's dispatch owner live.
        unsafe { ManuallyDrop::drop(&mut this.owner) };
    }
}

impl Drop for OwnedWaker {
    fn drop(&mut self) {
        unsafe { ManuallyDrop::drop(&mut self.waker) };
        unsafe { ManuallyDrop::drop(&mut self.owner) };
    }
}

// Keep this module free of a fallible implicit replacement: callers move the
// previous registration OUT of the registry before invoking its destructor.
const _: () = assert!(mem::size_of::<OwnedWaker>() >= mem::size_of::<Waker>());
