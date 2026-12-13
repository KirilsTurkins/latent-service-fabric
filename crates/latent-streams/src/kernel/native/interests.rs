//! Readiness belongs to a pending future, not the lifetime of a TCP connection.
//! A writer which already completed must not keep waking an unrelated reader.
use crate::{error, StreamError, StreamErrorCode};
use std::sync::atomic::{AtomicU32, Ordering};
use tokio::{io::Interest, sync::Notify};

/// One maintenance query covers all waiters. Keep the three waiter lists
/// inside the socket's existing metadata reservation.
#[derive(Default)]
pub(super) struct Wakeups {
    read: Notify,
    write: Notify,
    either: Notify,
}

impl Wakeups {
    pub fn for_interest(&self, interest: Interest) -> &Notify {
        match (interest.is_readable(), interest.is_writable()) {
            (true, false) => &self.read,
            (false, true) => &self.write,
            _ => &self.either,
        }
    }

    pub fn signal(&self, bits: u32) {
        // The factory reports data, writable space, read and write EOF,
        // and a socket error in the low five bits, respectively.
        if bits & (1 | 4 | 16) != 0 {
            self.read.notify_waiters();
        }
        if bits & (2 | 8 | 16) != 0 {
            self.write.notify_waiters();
        }
        if bits != 0 {
            self.either.notify_waiters();
        }
    }

    pub fn close(&self) {
        self.signal(16);
    }
}

// One 16-bit count per direction. The outer IoCall limits are much smaller.
// Updating both halves at once avoids a partial subscription on failure.
const READ: u32 = 1;
const WRITE: u32 = 1 << 16;
const READ_MASK: u32 = WRITE - 1;
const WRITE_MASK: u32 = !READ_MASK;

#[derive(Default)]
pub(super) struct Interests(AtomicU32);

pub(super) struct Subscription<'a> {
    interests: &'a Interests,
    increment: u32,
}

impl Interests {
    pub fn subscribe(&self, interest: Interest) -> Result<Subscription<'_>, StreamError> {
        let read = interest.is_readable();
        let write = interest.is_writable();
        if !read && !write {
            return Err(error(StreamErrorCode::InvalidInput));
        }
        let increment = u32::from(read) * READ + u32::from(write) * WRITE;
        self.0
            .fetch_update(Ordering::Relaxed, Ordering::Relaxed, |counts| {
                if (read && counts & READ_MASK == READ_MASK)
                    || (write && counts & WRITE_MASK == WRITE_MASK)
                {
                    None
                } else {
                    Some(counts + increment)
                }
            })
            .map_err(|_| error(StreamErrorCode::Exhausted))?;
        Ok(Subscription {
            interests: self,
            increment,
        })
    }

    pub fn current(&self) -> Option<Interest> {
        let counts = self.0.load(Ordering::Relaxed);
        match (counts & READ_MASK != 0, counts & WRITE_MASK != 0) {
            (false, false) => None,
            (true, false) => Some(Interest::READABLE),
            (false, true) => Some(Interest::WRITABLE),
            (true, true) => Some(Interest::READABLE | Interest::WRITABLE),
        }
    }
}

impl Drop for Subscription<'_> {
    fn drop(&mut self) {
        self.interests
            .0
            .fetch_sub(self.increment, Ordering::Relaxed);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        future::Future,
        task::{Context, Waker},
    };

    #[test]
    fn a_single_direction_only_wakes_matching_and_duplex_waiters() {
        for bits in [1, 2, 4, 8, 16, 3, 0] {
            let wakeups = Wakeups::default();
            let both = Interest::READABLE | Interest::WRITABLE;
            let mut reader = Box::pin(wakeups.for_interest(Interest::READABLE).notified());
            let mut writer = Box::pin(wakeups.for_interest(Interest::WRITABLE).notified());
            let mut either = Box::pin(wakeups.for_interest(both).notified());
            let mut cx = Context::from_waker(Waker::noop());
            assert!(reader.as_mut().poll(&mut cx).is_pending());
            assert!(writer.as_mut().poll(&mut cx).is_pending());
            assert!(either.as_mut().poll(&mut cx).is_pending());
            wakeups.signal(bits);
            assert_eq!(
                reader.as_mut().poll(&mut cx).is_ready(),
                matches!(bits, 1 | 3 | 4 | 16)
            );
            assert_eq!(
                writer.as_mut().poll(&mut cx).is_ready(),
                matches!(bits, 2 | 3 | 8 | 16)
            );
            assert_eq!(either.as_mut().poll(&mut cx).is_ready(), bits != 0);
        }
    }

    #[test]
    fn cancelled_duplex_wait_does_not_disarm_a_sibling_reader() {
        let set = Interests::default();
        let first = set.subscribe(Interest::READABLE).unwrap();
        let other = set.subscribe(Interest::READABLE).unwrap();
        let both = Interest::READABLE | Interest::WRITABLE;
        let mut future = Box::pin(async {
            let _waiting = set.subscribe(both).unwrap();
            std::future::pending::<()>().await;
        });
        assert!(future
            .as_mut()
            .poll(&mut Context::from_waker(Waker::noop()))
            .is_pending());
        assert_eq!(set.current(), Some(both));
        drop(future);
        drop(first);
        assert_eq!(set.current(), Some(Interest::READABLE));
        drop(other);
        assert_eq!(set.current(), None);
    }

    #[test]
    fn completed_connect_leaves_no_writable_interest() {
        let set = Interests::default();
        let dial = set.subscribe(Interest::WRITABLE).unwrap();
        assert_eq!(set.current(), Some(Interest::WRITABLE));
        drop(dial);
        assert_eq!(set.current(), None);
        let _pending_read = set.subscribe(Interest::READABLE).unwrap();
        assert_eq!(set.current(), Some(Interest::READABLE));
    }

    #[test]
    fn saturation_never_wraps_or_increments_the_other_direction() {
        for full in [READ_MASK, WRITE_MASK] {
            let set = Interests(AtomicU32::new(full));
            assert!(set
                .subscribe(Interest::READABLE | Interest::WRITABLE)
                .is_err());
            assert_eq!(set.0.load(Ordering::Relaxed), full);
        }
    }
}
