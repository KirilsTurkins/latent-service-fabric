//! Opt-in wall times for the real poll owner, shared by both measured revisions.
use super::{control, provider, Fixture};
use latent_core::ActivationPhase;
use latent_telemetry::{
    ActivationObservation, ActivationObservationContext, ActivationObservationKind as Kind,
    ActivationObserver,
};
use std::{
    collections::VecDeque,
    future::{poll_fn, Future},
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

struct Stamps {
    running: Mutex<Vec<(usize, Instant, latent_telemetry::ActivationObservationToken)>>,
    terminal: Mutex<Vec<Instant>>,
}

impl ActivationObserver for Stamps {
    fn on_observation(
        &self,
        context: &ActivationObservationContext,
        event: &ActivationObservation,
    ) {
        match event.kind {
            Kind::Phase {
                phase: ActivationPhase::Running,
                ..
            } => {
                let mut events = self.running.lock().unwrap();
                assert!(events.len() < 32);
                events.push((
                    usize::from(context.tenant.0 == "tenant-b"),
                    Instant::now(),
                    context.token,
                ));
            }
            // An empty poll also releases an admission reservation. Only
            // match a terminal transition to the actual handler token.
            Kind::Terminal(_)
                if self
                    .running
                    .lock()
                    .unwrap()
                    .last()
                    .is_some_and(|row| row.2 == context.token) =>
            {
                let mut events = self.terminal.lock().unwrap();
                assert!(events.len() < 32);
                events.push(Instant::now());
            }
            _ => {}
        }
    }
}

fn cpu_ticks() -> u64 {
    let line = std::fs::read_to_string("/proc/self/stat").unwrap();
    let mut fields = line.rsplit_once(')').unwrap().1.split_whitespace();
    let user: u64 = fields.nth(11).unwrap().parse().unwrap();
    user + fields.next().unwrap().parse::<u64>().unwrap()
}

async fn drive(f: &mut Fixture, useful: usize) -> Vec<Instant> {
    let monitor = f.triggers.monitor();
    let (sender, stop) = tokio::sync::watch::channel(false);
    let mut owner = Box::pin(f.triggers.run(&f.manager, stop));
    let mut accepted = Vec::with_capacity(useful);
    let run = poll_fn(|cx| {
        let result = owner.as_mut().poll(cx);
        let current = monitor.snapshot();
        let count = current.acknowledged as usize;
        if count > accepted.len() {
            assert_eq!(count, accepted.len() + 1);
            accepted.push(Instant::now());
        }
        let done = if useful == 0 {
            // Match the exact next tenant cursor across revisions.
            current.pulls >= 10
        } else {
            count == useful
        };
        if done && current.active_deliveries == 0 {
            sender.send_replace(true);
        }
        result
    });
    tokio::time::timeout(Duration::from_secs(15), run)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(accepted.len(), useful);
    accepted
}

async fn scenario(mode: &str, hot: usize, quiet: usize) {
    let mut config = provider::config();
    if mode == "rare" {
        control("reset-many-triggers");
        for index in 1..128 {
            let mut binding = config.bindings[1].clone();
            binding.id = format!("quiet-{index}");
            binding.consumer = format!("PROCESS{index}");
            config.bindings.push(binding);
        }
    } else {
        control("reset-triggers");
        if mode == "single" {
            config.bindings.truncate(1);
        }
    }
    let stamps = Arc::new(Stamps {
        running: Mutex::new(Vec::with_capacity(32)),
        terminal: Mutex::new(Vec::with_capacity(32)),
    });
    let mut f = Fixture::observed(tempfile::tempdir().unwrap(), config, Some(stamps.clone())).await;
    let monitor = f.triggers.monitor();
    let ticks = cpu_ticks();
    let idle = Instant::now();
    drive(&mut f, 0).await;
    let empty = monitor.snapshot();
    println!(
        "idle mode={mode} bindings={} ns={} cpu_ticks={} empty_pulls={} connections={}",
        empty.triggers,
        idle.elapsed().as_nanos(),
        cpu_ticks() - ticks,
        empty.pulls,
        empty.connection_attempts
    );
    assert_eq!(
        (
            empty.backend_starts,
            empty.executions,
            empty.active_deliveries
        ),
        (0, 0, 0)
    );
    assert!(empty.pulls > 0);
    // The local test driver observes each publish receipt before releasing
    // the queued burst. No broker clock is compared to the node clock.
    let mut published = [VecDeque::new(), VecDeque::new()];
    for (tenant, count) in [hot, quiet].into_iter().enumerate() {
        for _ in 0..count {
            control(["publish-a", "publish-b"][tenant]);
            published[tenant].push_back(Instant::now());
        }
    }
    let start = Instant::now();
    let accepted = drive(&mut f, hot + quiet).await;
    let elapsed = accepted.last().unwrap().duration_since(start);
    let status = monitor.snapshot();
    assert_eq!(status.acknowledged as usize, hot + quiet);
    assert_eq!(status.backend_starts, status.acknowledged);
    assert_eq!(
        (
            status.retries,
            status.delivery_errors,
            status.uncertain_acknowledgements
        ),
        (0, 0, 0)
    );
    assert_eq!(status.active_deliveries, 0);
    println!(
        "burst mode={mode} ns={} useful={} pulls={} connections={} reuse={}",
        elapsed.as_nanos(),
        status.acknowledged,
        status.pulls - empty.pulls,
        status.connection_attempts - empty.connection_attempts,
        status.connection_reuses - empty.connection_reuses
    );
    let running = stamps.running.lock().unwrap().clone();
    let terminal = stamps.terminal.lock().unwrap().clone();
    assert_eq!(
        (running.len(), terminal.len()),
        (accepted.len(), accepted.len())
    );
    for (((tenant, running, _), done), ack) in running.into_iter().zip(terminal).zip(accepted) {
        let issued = published[tenant].pop_front().unwrap();
        assert!(issued <= running && running <= done && done <= ack);
        println!("delivery mode={mode} tenant={tenant} publish_running_ns={} terminal_ack_ns={} lag_ns={} dispatch_running_ns={}",
            (running-issued).as_nanos(),(ack-done).as_nanos(),(ack-issued).as_nanos(),(running-start).as_nanos());
    }
    for (index, count) in [hot, quiet].into_iter().enumerate() {
        let info = &control("trigger-info")[index];
        assert_eq!(info["num_ack_pending"], 0);
        assert_eq!(info["num_redelivered"], 0);
        assert_eq!(info["ack_floor"]["stream_seq"], count);
    }
    f.close().await;
}

#[tokio::test]
#[ignore = "opt-in performance schedule with an owned pinned TLS JetStream peer"]
async fn benchmark_nats_dispatch() {
    scenario("single", 16, 0).await;
    scenario("mixed", 16, 2).await;
    scenario("rare", 1, 0).await;
}
