// SPDX-License-Identifier: MIT OR Apache-2.0
//! Native tests of the same indexed registry linked into the selected std PAL.
#[path = "../timer_registry.rs"]
mod registry;

use registry::{Error, Key, MAX_TIMERS, Progress, Readiness, Registry};

fn arm<const N: usize>(timers: &mut Registry<N>, deadline: u64) -> Key {
    let key = timers.reserve().unwrap();
    timers.commit(key, deadline).unwrap();
    key
}

#[test]
fn reset_history_stays_bounded_at_full_capacity_and_preserves_deadline_order() {
    let mut timers = Registry::<MAX_TIMERS>::new();
    let mut deadlines = [0; MAX_TIMERS];
    let keys: [Key; MAX_TIMERS] = std::array::from_fn(|i| {
        deadlines[i] = 100 + i as u64;
        arm(&mut timers, deadlines[i])
    });
    let generation = timers.reserve_driver().unwrap().unwrap();
    assert_eq!(timers.reserve_driver().unwrap(), None);
    timers.driver_started(generation).unwrap();
    for step in 0..4096 {
        let i = (step * 19) % keys.len();
        deadlines[i] = (step as u64 * 37) % 103;
        let request = timers.prepare_rearm(keys[i]).unwrap();
        timers.rearm(request, deadlines[i]).unwrap();
        assert_eq!(timers.reserve(), Err(Error::Full));
        assert_eq!(timers.next_deadline(), deadlines.iter().copied().min());
        assert!(timers.consistent());
    }
    let mut expected = (0..keys.len()).collect::<Vec<_>>();
    expected.sort_by_key(|&i| (deadlines[i], keys[i].serial()));
    for i in expected {
        let dispatch = timers.begin_fire(deadlines[i]).unwrap().unwrap();
        assert_eq!(dispatch.key(), keys[i]);
        assert_eq!(timers.readiness(keys[i]), Ok(Readiness::Ready));
        assert!(!timers.finish_fire(dispatch).unwrap());
        let cancellation = timers.begin_cancel(keys[i]).unwrap();
        assert!(timers.finish_cancel(cancellation).unwrap());
        assert!(timers.consistent());
    }
    timers.driver_stopped(generation).unwrap();
    assert_eq!(timers.progress(), Progress::Empty);
    assert_eq!(timers.snapshot().retained, 0);
}

#[test]
fn callback_can_rearm_and_cancellation_keeps_slot_until_callback_returns() {
    let mut timers = Registry::<1>::new();
    let key = arm(&mut timers, 10);
    assert_eq!(timers.begin_fire(9).unwrap(), None);
    let callback = timers.begin_fire(10).unwrap().unwrap();
    let earlier = timers.prepare_rearm(key).unwrap();
    timers.rearm(earlier, 15).unwrap();
    assert_eq!(timers.rearm(earlier, 11), Err(Error::Stale));
    assert_eq!(timers.next_deadline(), Some(15));
    assert_eq!(timers.readiness(key), Ok(Readiness::Pending));
    assert!(!timers.finish_fire(callback).unwrap());
    assert_eq!(timers.finish_fire(callback), Err(Error::Stale));
    let callback = timers.begin_fire(15).unwrap().unwrap();
    let cancel = timers.begin_cancel(key).unwrap();
    assert_eq!(cancel.key(), key);
    assert_eq!(timers.resolve(key.serial()), Err(Error::Stale));
    assert!(!timers.finish_cancel(cancel).unwrap());
    assert_eq!(timers.snapshot().callbacks, 1);
    assert_eq!(timers.reserve(), Err(Error::Full));
    assert!(timers.finish_fire(callback).unwrap());
    let replacement = arm(&mut timers, 20);
    assert_eq!(replacement.slot(), key.slot());
    assert_ne!(replacement.serial(), key.serial());
    assert_eq!(timers.finish_fire(callback), Err(Error::Stale));
    assert_eq!(timers.finish_cancel(cancel), Err(Error::Stale));
    assert_eq!(timers.readiness(replacement), Ok(Readiness::Pending));
    let cancel = timers.begin_cancel(replacement).unwrap();
    assert!(timers.finish_cancel(cancel).unwrap());
    assert!(timers.consistent());
}

#[test]
fn failed_worker_drains_each_timer_and_a_new_generation_can_start() {
    let mut timers = Registry::<3>::new();
    let a = arm(&mut timers, 11);
    let b = arm(&mut timers, 7);
    let reserved = timers.reserve().unwrap();
    let generation = timers.reserve_driver().unwrap().unwrap();
    timers.driver_spawn_failed(generation).unwrap();
    assert_eq!(timers.commit(reserved, 1), Err(Error::DriverFailed));
    timers.abort(reserved).unwrap();
    for key in [b, a] {
        let callback = timers.begin_failure(generation).unwrap().unwrap();
        assert_eq!(callback.key(), key);
        assert_eq!(timers.readiness(key), Ok(Readiness::Failed));
        assert_eq!(timers.prepare_rearm(key), Err(Error::DriverFailed));
        assert_eq!(timers.failure_drained(generation), Err(Error::Busy));
        assert!(!timers.finish_fire(callback).unwrap());
    }
    assert_eq!(timers.begin_failure(generation), Ok(None));
    timers.failure_drained(generation).unwrap();
    assert_eq!(timers.progress(), Progress::Quiescent);
    for key in [a, b] {
        let cancel = timers.begin_cancel(key).unwrap();
        assert!(timers.finish_cancel(cancel).unwrap());
    }
    let next = arm(&mut timers, 23);
    let second = timers.reserve_driver().unwrap().unwrap();
    assert_ne!(generation, second);
    assert_eq!(timers.driver_started(generation), Err(Error::Stale));
    timers.driver_started(second).unwrap();
    assert_eq!(timers.driver_stopped(second), Err(Error::Busy));
    let cancel = timers.begin_cancel(next).unwrap();
    assert!(timers.finish_cancel(cancel).unwrap());
    timers.driver_stopped(second).unwrap();
    assert_eq!(timers.progress(), Progress::Empty);
}

#[test]
fn rollback_and_regressed_clocks_leave_no_spurious_elapsed_result() {
    let mut timers = Registry::<1>::new();
    let key = timers.reserve().unwrap();
    assert_eq!(timers.snapshot().reserved, 1);
    assert_eq!(timers.readiness(key), Err(Error::Busy));
    let before = timers.epoch();
    assert_eq!(timers.deadline(20, u64::MAX), Err(Error::Overflow));
    assert_eq!(timers.deadline(19, 0), Err(Error::ClockRegressed));
    assert_eq!(timers.epoch(), before);
    timers.abort(key).unwrap();
    let key = arm(&mut timers, 25);
    assert_eq!(timers.begin_fire(19), Err(Error::ClockRegressed));
    assert_eq!(timers.readiness(key), Ok(Readiness::Pending));
    assert_eq!(timers.begin_fire(24).unwrap(), None);
    let fired = timers.begin_fire(25).unwrap().unwrap();
    let cancel = timers.begin_cancel(key).unwrap();
    assert!(!timers.finish_fire(fired).unwrap());
    assert_eq!(timers.snapshot().cancellations, 1);
    assert_eq!(timers.reserve(), Err(Error::Full));
    assert!(timers.finish_cancel(cancel).unwrap());
    assert_eq!(timers.progress(), Progress::Empty);
}
