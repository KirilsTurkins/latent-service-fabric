use futures_timer::Delay;
use std::future::{poll_fn, Future};
use std::pin::Pin;
use std::task::Poll;
use std::time::{Duration, Instant};

async fn register(delay: &mut Delay) {
    poll_fn(|cx| {
        assert!(Pin::new(&mut *delay).poll(cx).is_pending());
        Poll::Ready(())
    })
    .await
}

pub async fn deliver(mut value: u32) -> u32 {
    for _ in 0..12 {
        drop(Delay::new(Duration::from_secs(3)));
        let mut pending = Delay::new(Duration::from_secs(2));
        pending.reset(Duration::from_millis(6));
        pending.await;
        value += 1;
    }
    // Cancel a live registration, then reuse one timer well beyond the
    // number of concurrently available slots. Use the executor's real waker.
    let distant = Duration::from_secs(8);
    let mut cancelled = Delay::new(distant);
    register(&mut cancelled).await;
    drop(cancelled);
    let mut interval = Delay::new(distant);
    let period = Duration::from_millis(2);
    let start = Instant::now();
    for _ in 0..64 {
        interval.reset(distant);
        register(&mut interval).await;
        interval.reset(period);
        (&mut interval).await;
        value += 1;
    }
    assert!(start.elapsed() >= 64 * period);
    value
}
