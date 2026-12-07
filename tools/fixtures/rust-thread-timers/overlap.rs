use futures_timer::Delay;
use std::time::Duration;

pub async fn deliver(value: u32) -> u32 {
    let first = Delay::new(Duration::from_millis(6));
    let mut second = Delay::new(Duration::from_secs(2));
    second.reset(Duration::from_millis(3));
    drop(Delay::new(Duration::from_secs(8)));
    second.await;
    first.await;
    value + 7
}
