//! Unkeyed commands on one installation share a namespace generation for
//! both admission and completion. A short overlap can cause an avoidable CAS
//! loss even for disjoint application rows. Give a preceding writer a bounded
//! head start before taking the original snapshot. This is only scheduling.
//! It provides no authority, exclusion, durable ordering or right to retry.
use std::{sync::Arc, time::Duration};
use tokio::sync::{Mutex, OwnedMutexGuard};

#[derive(Default)]
pub(super) struct PublicationWindow(Arc<Mutex<()>>);

impl PublicationWindow {
    /// Only existing admitted callers may wait. No tasks, timers or key map
    /// survive an idle installation. Long-running writers leave other commands
    /// free to use ordinary optimistic execution on the original deadline.
    pub(super) async fn enter(&self, remaining: Duration) -> Option<OwnedMutexGuard<()>> {
        if let Ok(guard) = Arc::clone(&self.0).try_lock_owned() {
            return Some(guard);
        }
        let wait = (remaining / 4).min(Duration::from_millis(12));
        if wait.is_zero() {
            return None;
        }
        tokio::time::timeout(wait, Arc::clone(&self.0).lock_owned())
            .await
            .ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn a_long_command_cannot_serialize_the_namespace_or_steal_another_owners_turn() {
        let local = PublicationWindow::default();
        let other = PublicationWindow::default();
        let first = local.enter(Duration::from_secs(1)).await.unwrap();
        assert!(other.enter(Duration::ZERO).await.is_some());
        assert!(local.enter(Duration::ZERO).await.is_none());
        assert!(local.enter(Duration::from_millis(4)).await.is_none());
        assert!(local.enter(Duration::ZERO).await.is_none());
        drop(first);
        assert!(local.enter(Duration::ZERO).await.is_some());
    }

    #[tokio::test]
    async fn cancellation_releases_a_waiter_without_claiming_the_next_turn() {
        let local = PublicationWindow::default();
        let first = local.enter(Duration::ZERO).await.unwrap();
        {
            let waiting = local.enter(Duration::from_secs(1));
            tokio::pin!(waiting);
            assert!(
                std::future::poll_fn(|cx| std::task::Poll::Ready(
                    std::future::Future::poll(waiting.as_mut(), cx).is_pending()
                ))
                .await
            );
        }
        drop(first);
        assert!(local.enter(Duration::ZERO).await.is_some());
    }
}
