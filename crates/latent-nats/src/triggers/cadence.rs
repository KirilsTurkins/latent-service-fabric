//! One cadence for an entire set of pull bindings.
use super::NatsTriggers;
use std::time::{Duration, Instant};

fn remaining(
    started: Instant,
    now: Instant,
    interval: Duration,
    eligible: &[Option<Instant>],
) -> Duration {
    let next = started + interval;
    let earliest = eligible.iter().copied().min().flatten();
    earliest
        .unwrap_or(next)
        .max(next)
        .saturating_duration_since(now)
}

impl NatsTriggers {
    /// Wait for the next turn. Include time spent in the last step and
    /// skip futile wakeups while every binding is held for redelivery.
    /// A slow step earns a single turn, never a burst of missed ticks.
    pub async fn wait_for_turn(
        &self,
        started: Instant,
        step: &Result<Option<super::TriggerStep>, crate::EventError>,
    ) {
        // An empty pull already spent its broker wait. Preserve its quiet
        // period and the rejection backoff under admission pressure.
        let started = if matches!(step, Ok(Some(row)) if row.stream_sequence != 0) {
            started
        } else {
            Instant::now()
        };
        let delay = remaining(
            started,
            Instant::now(),
            Duration::from_millis(self.config.poll_interval_millis),
            &self.retry_after,
        );
        if delay.is_zero() {
            tokio::task::yield_now().await;
        } else {
            tokio::time::sleep(delay).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn elapsed_work_counts_once_towards_the_single_owner_interval() {
        let start = Instant::now();
        let ms = Duration::from_millis;
        assert_eq!(remaining(start, start + ms(7), ms(10), &[None]), ms(3));
        assert_eq!(
            remaining(start, start + ms(24), ms(10), &[Some(start)]),
            ms(0)
        );
        let next = start + ms(25);
        assert_eq!(remaining(next, next, ms(10), &[None]), ms(10));
    }

    #[test]
    fn wait_for_the_first_eligible_peer_without_delaying_a_quiet_tenant() {
        let start = Instant::now();
        let ms = Duration::from_millis;
        let wait = |holds: &[Option<Instant>]| remaining(start, start + ms(2), ms(10), holds);
        assert_eq!(wait(&[Some(start + ms(100)), Some(start + ms(32))]), ms(30));
        assert_eq!(wait(&[Some(start + ms(100)), None]), ms(8));
        assert_eq!(wait(&[Some(start + ms(100)), Some(start + ms(1))]), ms(8));
        assert_eq!(wait(&[]), ms(8));
    }
}
