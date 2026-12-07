use futures_timer::Delay;
use std::time::Duration;

pub async fn deliver(mut value: u32) -> u32 {
    for _ in 0..12 {
        drop(Delay::new(Duration::from_secs(3)));
        let mut pending = Delay::new(Duration::from_secs(2));
        pending.reset(Duration::from_millis(6));
        pending.await;
        value += 1;
    }
    value
}
