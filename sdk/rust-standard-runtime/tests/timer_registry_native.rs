// SPDX-License-Identifier: MIT OR Apache-2.0
//! Actual bounded registry, with an independent ordered-map oracle. These
//! controls prove source transitions, not canonical scheduling or signed Wasm.
#![allow(dead_code)]
#[path = "../timer_registry.rs"]
mod registry;
use registry::{Error, Key, Progress, Readiness, Registry};
use std::collections::BTreeMap;

fn armed<const N: usize>(r: &mut Registry<N>, deadline: u64) -> Key {
    let key = r.reserve().unwrap();
    r.commit(key, deadline).unwrap();
    assert!(r.consistent());
    key
}
fn cancel<const N: usize>(r: &mut Registry<N>, key: Key) {
    let lease = r.begin_cancel(key).unwrap();
    assert!(r.finish_cancel(lease).unwrap());
    assert!(r.consistent());
}

#[test]
fn zero_capacity_and_empty_driver_are_allocation_free_and_quiescent() {
    let mut r = Registry::<0>::new();
    assert_eq!(r.reserve(), Err(Error::Full));
    assert_eq!(r.reserve_driver(), Ok(None));
    assert_eq!(r.begin_fire(0), Ok(None));
    assert_eq!(r.next_deadline(), None);
    assert_eq!(r.progress(), Progress::Empty);
    assert_eq!(r.snapshot().retained, 0);
    assert!(r.consistent());
}

#[test]
fn reservation_pins_capacity_before_admission_and_rollback_invalidates_keys() {
    let mut r = Registry::<1>::new();
    let key = r.reserve().unwrap();
    assert_eq!(r.progress(), Progress::Pending);
    assert_eq!(r.readiness(key), Err(Error::Busy));
    assert_eq!(r.reserve(), Err(Error::Full));
    assert_eq!(r.next_deadline(), None);
    assert_eq!(r.snapshot().reserved, 1);
    assert_eq!(r.begin_cancel(key), Err(Error::InvalidTransition));
    r.abort(key).unwrap();
    assert_eq!(r.progress(), Progress::Empty);
    assert_eq!(r.abort(key), Err(Error::Stale));
    let successor = r.reserve().unwrap();
    assert_eq!(successor.slot(), key.slot());
    assert!(successor.serial() > key.serial());
    assert_eq!(r.commit(key, 0), Err(Error::Stale));
    assert_eq!(r.resolve(key.serial()), Err(Error::Stale));
    r.abort(successor).unwrap();
}

#[test]
fn equal_deadlines_are_ordered_by_creation_not_heap_shape_or_reset_history() {
    let mut r = Registry::<8>::new();
    let keys: Vec<_> = (0..8).map(|_| armed(&mut r, 12)).collect();
    for key in keys.iter().rev() {
        let request = r.prepare_rearm(*key).unwrap();
        r.rearm(request, 12).unwrap();
    }
    assert_eq!(r.begin_fire(11), Ok(None));
    for key in keys {
        let dispatch = r.begin_fire(12).unwrap().unwrap();
        assert_eq!(dispatch.key(), key);
        assert_eq!(r.readiness(key), Ok(Readiness::Ready));
        assert!(!r.finish_fire(dispatch).unwrap());
        cancel(&mut r, key);
    }
    assert_eq!(r.progress(), Progress::Empty);
}

#[test]
fn cancellation_retains_its_slot_until_actual_cleanup_acknowledgement() {
    let mut r = Registry::<1>::new();
    let key = armed(&mut r, 100);
    let cancellation = r.begin_cancel(key).unwrap();
    assert_eq!(cancellation.key(), key);
    assert_eq!(r.next_deadline(), None);
    assert_eq!(r.resolve(key.serial()), Err(Error::Stale));
    assert_eq!(r.readiness(key), Err(Error::Stale));
    assert_eq!(r.progress(), Progress::Pending);
    assert_eq!(r.reserve(), Err(Error::Full));
    assert_eq!(r.snapshot().cancellations, 1);
    assert!(r.finish_cancel(cancellation).unwrap());
    assert_eq!(r.finish_cancel(cancellation), Err(Error::Stale));
    assert_eq!(r.progress(), Progress::Empty);
}

#[test]
fn callback_and_cancellation_can_complete_in_either_order_without_early_reuse() {
    for callback_first in [false, true] {
        let mut r = Registry::<1>::new();
        let key = armed(&mut r, 1);
        let dispatch = r.begin_fire(1).unwrap().unwrap();
        let cancellation = r.begin_cancel(key).unwrap();
        assert_eq!(r.snapshot().callbacks, 1);
        assert_eq!(r.snapshot().cancellations, 1);
        if callback_first {
            assert!(!r.finish_fire(dispatch).unwrap());
            assert_eq!(r.reserve(), Err(Error::Full));
            assert!(r.finish_cancel(cancellation).unwrap());
        } else {
            assert!(!r.finish_cancel(cancellation).unwrap());
            assert_eq!(r.reserve(), Err(Error::Full));
            assert!(r.finish_fire(dispatch).unwrap());
        }
        let next = armed(&mut r, 2);
        assert_eq!(next.slot(), key.slot());
        assert_ne!(next.serial(), key.serial());
        assert_eq!(r.finish_fire(dispatch), Err(Error::Stale));
        assert_eq!(r.finish_cancel(cancellation), Err(Error::Stale));
        assert_eq!(r.readiness(next), Ok(Readiness::Pending));
        cancel(&mut r, next);
    }
}

#[test]
fn rearm_survives_old_callback_completion_and_requires_a_new_delivery() {
    let mut r = Registry::<1>::new();
    let key = armed(&mut r, 4);
    let old = r.begin_fire(4).unwrap().unwrap();
    let request = r.prepare_rearm(key).unwrap();
    r.rearm(request, 9).unwrap();
    assert_eq!(r.snapshot().callbacks, 1);
    assert_eq!(r.snapshot().armed, 1);
    assert!(!r.finish_fire(old).unwrap());
    assert_eq!(r.readiness(key), Ok(Readiness::Pending));
    assert_eq!(r.begin_fire(8), Ok(None));
    let next = r.begin_fire(9).unwrap().unwrap();
    assert_ne!(next, old);
    assert_eq!(r.finish_fire(old), Err(Error::Stale));
    assert!(!r.finish_fire(next).unwrap());
    cancel(&mut r, key);
}

#[test]
fn rearm_admission_may_overlap_firing_but_not_overwrite_another_reset() {
    let mut r = Registry::<2>::new();
    let key = armed(&mut r, 5);
    let request = r.prepare_rearm(key).unwrap();
    let dispatch = r.begin_fire(5).unwrap().unwrap();
    r.finish_fire(dispatch).unwrap();
    r.rearm(request, 10).unwrap();
    let epoch = r.epoch();
    assert_eq!(r.rearm(request, 99), Err(Error::Stale));
    assert_eq!(r.epoch(), epoch);
    assert_eq!(r.next_deadline(), Some(10));
    cancel(&mut r, key);
    assert_eq!(r.rearm(request, 12), Err(Error::Stale));
}

#[test]
fn due_rearmed_timer_cannot_dispatch_twice_while_its_old_callback_is_live() {
    let mut r = Registry::<1>::new();
    let key = armed(&mut r, 0);
    let old = r.begin_fire(0).unwrap().unwrap();
    let request = r.prepare_rearm(key).unwrap();
    r.rearm(request, 0).unwrap();
    assert_eq!(r.begin_fire(0), Err(Error::Busy));
    assert!(r.consistent());
    r.finish_fire(old).unwrap();
    let next = r.begin_fire(0).unwrap().unwrap();
    r.finish_fire(next).unwrap();
    cancel(&mut r, key);
}

#[test]
fn terminal_result_is_quiescent_but_its_handle_still_owns_capacity() {
    let mut r = Registry::<1>::new();
    let key = armed(&mut r, 3);
    let dispatch = r.begin_fire(3).unwrap().unwrap();
    assert_eq!(r.progress(), Progress::Pending);
    r.finish_fire(dispatch).unwrap();
    assert_eq!(r.progress(), Progress::Quiescent);
    assert_eq!(r.reserve(), Err(Error::Full));
    assert_eq!(r.readiness(key), Ok(Readiness::Ready));
    cancel(&mut r, key);
}

#[test]
fn driver_generations_fence_late_start_stop_and_failure_callbacks() {
    let mut r = Registry::<2>::new();
    let key = armed(&mut r, 10);
    let generation = r.reserve_driver().unwrap().unwrap();
    assert_eq!(r.reserve_driver(), Ok(None));
    assert_eq!(r.driver_started(generation + 1), Err(Error::Stale));
    assert_eq!(r.driver_stopped(generation), Err(Error::Stale));
    r.driver_started(generation).unwrap();
    assert_eq!(r.driver_spawn_failed(generation), Err(Error::Stale));
    assert_eq!(r.driver_stopped(generation), Err(Error::Busy));
    cancel(&mut r, key);
    assert_eq!(r.progress(), Progress::Pending);
    r.driver_stopped(generation).unwrap();
    let next = armed(&mut r, 20);
    let successor = r.reserve_driver().unwrap().unwrap();
    assert!(successor > generation);
    assert_eq!(r.driver_started(generation), Err(Error::Stale));
    assert_eq!(r.driver_spawn_failed(generation), Err(Error::Stale));
    r.driver_started(successor).unwrap();
    cancel(&mut r, next);
    r.driver_stopped(successor).unwrap();
}

#[test]
fn worker_admission_failure_notifies_failure_not_elapsed_success_and_can_recover() {
    let mut r = Registry::<3>::new();
    let a = armed(&mut r, 50);
    let b = armed(&mut r, 70);
    let reserved = r.reserve().unwrap();
    let generation = r.reserve_driver().unwrap().unwrap();
    r.driver_spawn_failed(generation).unwrap();
    assert_eq!(r.reserve(), Err(Error::DriverFailed));
    assert_eq!(r.commit(reserved, 1), Err(Error::DriverFailed));
    assert_eq!(r.prepare_rearm(a), Err(Error::DriverFailed));
    assert_eq!(r.begin_fire(100), Err(Error::DriverFailed));
    assert_eq!(r.failure_drained(generation), Err(Error::Busy));
    for key in [a, b] {
        let dispatch = r.begin_failure(generation).unwrap().unwrap();
        assert_eq!(dispatch.key(), key);
        assert_eq!(r.readiness(key), Ok(Readiness::Failed));
        assert_eq!(r.failure_drained(generation), Err(Error::Busy));
        r.finish_fire(dispatch).unwrap();
    }
    assert_eq!(r.begin_failure(generation), Ok(None));
    r.failure_drained(generation).unwrap();
    assert_eq!(r.progress(), Progress::Pending); // admission still in flight
    r.abort(reserved).unwrap();
    assert_eq!(r.progress(), Progress::Quiescent);
    assert_eq!(r.prepare_rearm(a), Err(Error::DriverFailed));
    cancel(&mut r, a);
    cancel(&mut r, b);
    let fresh = armed(&mut r, 80);
    assert!(r.reserve_driver().unwrap().unwrap() > generation);
    cancel(&mut r, fresh);
}

#[test]
fn monotonic_regression_and_deadline_overflow_never_fabricate_elapsed_time() {
    let mut r = Registry::<2>::new();
    assert_eq!(r.deadline(20, 2), Ok(22));
    let key = armed(&mut r, 22);
    let epoch = r.epoch();
    assert_eq!(r.deadline(19, 9), Err(Error::ClockRegressed));
    assert_eq!(r.begin_fire(19), Err(Error::ClockRegressed));
    assert_eq!(r.epoch(), epoch);
    assert_eq!(r.readiness(key), Ok(Readiness::Pending));
    assert_eq!(r.deadline(u64::MAX - 1, 2), Err(Error::Overflow));
    assert_eq!(r.deadline(u64::MAX - 1, 1), Ok(u64::MAX));
    let dispatch = r.begin_fire(u64::MAX).unwrap().unwrap();
    r.finish_fire(dispatch).unwrap();
    cancel(&mut r, key);
}

#[test]
fn repeated_reset_and_arbitrary_removal_match_an_independent_ordered_map() {
    // Fixed seed and bounded history. The oracle has no heap positions and no
    // access to registry internals; it scans the independently stored deadlines.
    let mut r = Registry::<16>::new();
    let mut oracle: BTreeMap<u64, (Key, Option<u64>)> = BTreeMap::new();
    let mut seed = 0x9e37_79b9_7f4a_7c15u64;
    let mut now = 0;
    for step in 0..50_000 {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        let selected = oracle.values().nth(seed as usize % 16).copied();
        match (seed >> 32) % 5 {
            0 if oracle.len() < 16 => {
                let deadline = now + seed % 100;
                let key = armed(&mut r, deadline);
                oracle.insert(key.serial(), (key, Some(deadline)));
            }
            1 if selected.is_some() => {
                let (key, _) = selected.unwrap();
                let deadline = now + seed % 50;
                let request = r.prepare_rearm(key).unwrap();
                r.rearm(request, deadline).unwrap();
                oracle.get_mut(&key.serial()).unwrap().1 = Some(deadline);
            }
            2 if selected.is_some() => {
                let (key, _) = selected.unwrap();
                cancel(&mut r, key);
                oracle.remove(&key.serial());
            }
            _ => {
                now += seed % 3;
                let expected = oracle
                    .iter()
                    .filter_map(|(&serial, &(key, deadline))| {
                        deadline
                            .filter(|&deadline| deadline <= now)
                            .map(|d| ((d, serial), key))
                    })
                    .min_by_key(|row| row.0)
                    .map(|row| row.1);
                let actual = r.begin_fire(now).unwrap();
                assert_eq!(actual.map(|d| d.key()), expected, "step {step}");
                if let Some(dispatch) = actual {
                    r.finish_fire(dispatch).unwrap();
                    oracle.get_mut(&dispatch.key().serial()).unwrap().1 = None;
                }
            }
        }
        assert!(r.consistent(), "step {step}");
        assert_eq!(r.snapshot().retained, oracle.len());
        assert_eq!(
            r.snapshot().armed,
            oracle.values().filter(|row| row.1.is_some()).count()
        );
        assert_eq!(
            r.next_deadline(),
            oracle.values().filter_map(|row| row.1).min()
        );
        for &(key, deadline) in oracle.values() {
            assert_eq!(r.resolve(key.serial()), Ok(key));
            assert_eq!(
                r.readiness(key),
                Ok(if deadline.is_some() {
                    Readiness::Pending
                } else {
                    Readiness::Ready
                })
            );
        }
    }
    for (key, _) in oracle.into_values() {
        cancel(&mut r, key);
    }
    assert_eq!(r.progress(), Progress::Empty);
}
