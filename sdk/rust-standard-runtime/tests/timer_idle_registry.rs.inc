// SPDX-License-Identifier: MIT OR Apache-2.0
// Included by timer_registry_native.rs to keep one exact production registry.

fn completed_driver<const N: usize>(r: &mut Registry<N>) -> (Key, u64) {
    let key = armed(r, 1);
    let generation = r.reserve_driver().unwrap().unwrap();
    r.driver_started(generation).unwrap();
    let dispatch = r.begin_fire(1).unwrap().unwrap();
    assert!(!r.finish_fire(dispatch).unwrap());
    (key, generation)
}

#[test]
fn idle_shutdown_of_unused_infrastructure_is_a_noop_without_an_epoch_change() {
    let mut r = Registry::<1>::new();
    let before = r.epoch();
    assert_eq!(r.request_idle_stop(), Ok(false));
    assert_eq!(r.epoch(), before);
    assert_eq!(r.progress(), Progress::Empty);
    assert!(!r.snapshot().driver_live);
    assert!(!r.snapshot().stop_requested);
    assert!(r.consistent());
}

#[test]
fn idle_worker_stays_pending_until_wait_return_and_original_generation_stop() {
    let mut r = Registry::<1>::new();
    let (key, generation) = completed_driver(&mut r);
    let idle = r.begin_idle(generation).unwrap();
    assert_eq!(r.idle_unchanged(idle), Ok(true));
    assert_eq!(r.progress(), Progress::Pending);
    assert!(r.snapshot().idle_wait);
    assert_eq!(r.request_idle_stop(), Ok(true));
    assert_eq!(r.idle_unchanged(idle), Ok(false));
    assert_eq!(r.stop_if_requested(generation), Err(Error::Stale));
    assert_eq!(r.driver_stopped(generation), Err(Error::Stale));
    assert_eq!(r.progress(), Progress::Pending);
    r.end_idle(idle).unwrap();
    assert!(!r.snapshot().idle_wait);
    assert_eq!(r.stop_if_requested(generation), Ok(true));
    assert_eq!(r.stop_if_requested(generation), Err(Error::Stale));
    assert_eq!(r.progress(), Progress::Quiescent);
    assert_eq!(r.readiness(key), Ok(Readiness::Ready));
    cancel(&mut r, key);
    assert_eq!(r.progress(), Progress::Empty);
}

#[test]
fn idle_ticket_cannot_finish_a_second_wait_on_the_same_worker() {
    let mut r = Registry::<1>::new();
    let (key, generation) = completed_driver(&mut r);
    let first = r.begin_idle(generation).unwrap();
    assert_eq!(r.begin_idle(generation), Err(Error::Stale));
    r.end_idle(first).unwrap();
    assert_eq!(r.end_idle(first), Err(Error::Stale));
    let second = r.begin_idle(generation).unwrap();
    assert_ne!(first, second);
    let epoch = r.epoch();
    assert_eq!(r.idle_unchanged(first), Err(Error::Stale));
    assert_eq!(r.end_idle(first), Err(Error::Stale));
    assert_eq!(r.epoch(), epoch);
    assert_eq!(r.idle_unchanged(second), Ok(true));
    r.end_idle(second).unwrap();
    assert!(r.request_idle_stop().unwrap());
    assert!(r.stop_if_requested(generation).unwrap());
    cancel(&mut r, key);
}

#[test]
fn idle_rearm_revokes_an_empty_work_close_request_without_a_successor_worker() {
    let mut r = Registry::<1>::new();
    let (key, generation) = completed_driver(&mut r);
    let idle = r.begin_idle(generation).unwrap();
    assert!(r.request_idle_stop().unwrap());
    let rearm = r.prepare_rearm(key).unwrap();
    r.rearm(rearm, 9).unwrap();
    assert!(!r.snapshot().stop_requested);
    assert_eq!(r.reserve_driver(), Ok(None));
    assert_eq!(r.idle_unchanged(idle), Ok(false));
    r.end_idle(idle).unwrap();
    assert_eq!(r.stop_if_requested(generation), Ok(false));
    assert_eq!(r.readiness(key), Ok(Readiness::Pending));
    let dispatch = r.begin_fire(9).unwrap().unwrap();
    r.finish_fire(dispatch).unwrap();
    assert!(r.request_idle_stop().unwrap());
    assert!(r.stop_if_requested(generation).unwrap());
    cancel(&mut r, key);
}

#[test]
fn idle_reservation_revokes_close_before_its_fallible_owner_admission() {
    let mut r = Registry::<2>::new();
    let (key, generation) = completed_driver(&mut r);
    let idle = r.begin_idle(generation).unwrap();
    assert!(r.request_idle_stop().unwrap());
    let reserved = r.reserve().unwrap();
    assert!(!r.snapshot().stop_requested);
    assert_eq!(r.snapshot().reserved, 1);
    assert_eq!(r.request_idle_stop(), Ok(false));
    assert_eq!(r.idle_unchanged(idle), Ok(false));
    r.end_idle(idle).unwrap();
    assert_eq!(r.stop_if_requested(generation), Ok(false));
    r.abort(reserved).unwrap();
    assert_eq!(r.stop_if_requested(generation), Ok(false));
    assert!(r.request_idle_stop().unwrap());
    assert!(r.stop_if_requested(generation).unwrap());
    cancel(&mut r, key);
}

#[test]
fn idle_insert_then_cancel_invalidates_the_empty_observation_without_tombstones() {
    let mut r = Registry::<2>::new();
    let (key, generation) = completed_driver(&mut r);
    let idle = r.begin_idle(generation).unwrap();
    let transient = armed(&mut r, 100);
    cancel(&mut r, transient);
    assert_eq!(r.next_deadline(), None);
    assert_eq!(r.idle_unchanged(idle), Ok(false));
    assert_eq!(r.snapshot().retained, 1);
    r.end_idle(idle).unwrap();
    assert!(r.request_idle_stop().unwrap());
    assert!(r.stop_if_requested(generation).unwrap());
    cancel(&mut r, key);
}

#[test]
fn idle_close_refuses_reserved_callbacks_and_cancellation_settlement() {
    let mut r = Registry::<2>::new();
    let key = armed(&mut r, 1);
    let generation = r.reserve_driver().unwrap().unwrap();
    r.driver_started(generation).unwrap();
    assert_eq!(r.request_idle_stop(), Ok(false));
    let callback = r.begin_fire(1).unwrap().unwrap();
    assert_eq!(r.next_deadline(), None);
    assert_eq!(r.request_idle_stop(), Ok(false));
    let cancellation = r.begin_cancel(key).unwrap();
    assert_eq!(r.request_idle_stop(), Ok(false));
    assert!(!r.finish_fire(callback).unwrap());
    assert_eq!(r.request_idle_stop(), Ok(false));
    assert!(r.finish_cancel(cancellation).unwrap());
    let reserved = r.reserve().unwrap();
    assert_eq!(r.request_idle_stop(), Ok(false));
    r.abort(reserved).unwrap();
    assert!(r.request_idle_stop().unwrap());
    assert!(r.stop_if_requested(generation).unwrap());
    assert_eq!(r.progress(), Progress::Empty);
}

#[test]
fn idle_last_handle_drop_keeps_service_pinned_by_the_real_wait() {
    let mut r = Registry::<1>::new();
    let (key, generation) = completed_driver(&mut r);
    let idle = r.begin_idle(generation).unwrap();
    cancel(&mut r, key);
    assert_eq!(r.snapshot().retained, 0);
    assert_eq!(r.progress(), Progress::Pending);
    assert!(r.request_idle_stop().unwrap());
    assert_eq!(r.progress(), Progress::Pending);
    r.end_idle(idle).unwrap();
    assert_eq!(r.progress(), Progress::Pending);
    assert!(r.stop_if_requested(generation).unwrap());
    assert_eq!(r.progress(), Progress::Empty);
}

#[test]
fn idle_late_wait_acknowledgement_cannot_change_a_successor_driver() {
    let mut r = Registry::<1>::new();
    let (key, first) = completed_driver(&mut r);
    let old = r.begin_idle(first).unwrap();
    r.request_idle_stop().unwrap();
    r.end_idle(old).unwrap();
    assert!(r.stop_if_requested(first).unwrap());
    let rearm = r.prepare_rearm(key).unwrap();
    r.rearm(rearm, 10).unwrap();
    let second = r.reserve_driver().unwrap().unwrap();
    assert_ne!(first, second);
    r.driver_started(second).unwrap();
    let dispatch = r.begin_fire(10).unwrap().unwrap();
    r.finish_fire(dispatch).unwrap();
    let current = r.begin_idle(second).unwrap();
    let epoch = r.epoch();
    assert_eq!(r.end_idle(old), Err(Error::Stale));
    assert_eq!(r.stop_if_requested(first), Err(Error::Stale));
    assert_eq!(r.driver_started(first), Err(Error::Stale));
    assert_eq!(r.epoch(), epoch);
    assert_eq!(r.idle_unchanged(current), Ok(true));
    r.request_idle_stop().unwrap();
    r.end_idle(current).unwrap();
    assert!(r.stop_if_requested(second).unwrap());
    cancel(&mut r, key);
}

#[test]
fn idle_close_is_idempotent_and_does_not_create_per_scan_epoch_churn() {
    let mut r = Registry::<1>::new();
    let (key, generation) = completed_driver(&mut r);
    let idle = r.begin_idle(generation).unwrap();
    assert!(r.request_idle_stop().unwrap());
    let epoch = r.epoch();
    for _ in 0..1000 {
        assert_eq!(r.request_idle_stop(), Ok(false));
        assert_eq!(r.epoch(), epoch);
        assert!(r.consistent());
    }
    r.end_idle(idle).unwrap();
    assert!(r.stop_if_requested(generation).unwrap());
    cancel(&mut r, key);
}

#[test]
fn idle_close_before_actual_start_does_not_turn_spawn_failure_into_elapsed_success() {
    let mut r = Registry::<1>::new();
    let key = armed(&mut r, 1);
    let generation = r.reserve_driver().unwrap().unwrap();
    cancel(&mut r, key);
    assert!(r.request_idle_stop().unwrap());
    r.driver_spawn_failed(generation).unwrap();
    assert!(!r.snapshot().stop_requested);
    assert_eq!(r.begin_failure(generation), Ok(None));
    assert_eq!(r.request_idle_stop(), Ok(false));
    r.failure_drained(generation).unwrap();
    assert_eq!(r.progress(), Progress::Empty);
}

#[test]
fn idle_wait_refuses_armed_work_without_mutating_the_driver() {
    let mut r = Registry::<1>::new();
    let key = armed(&mut r, 10);
    let generation = r.reserve_driver().unwrap().unwrap();
    r.driver_started(generation).unwrap();
    let epoch = r.epoch();
    assert_eq!(r.begin_idle(generation), Err(Error::Busy));
    assert_eq!(r.epoch(), epoch);
    assert_eq!(r.snapshot().armed, 1);
    assert!(!r.snapshot().idle_wait);
    cancel(&mut r, key);
    r.request_idle_stop().unwrap();
    assert!(r.stop_if_requested(generation).unwrap());
}

#[test]
fn idle_recurrence_preserves_one_generation_and_fixed_result_capacity() {
    let mut r = Registry::<1>::new();
    let (key, generation) = completed_driver(&mut r);
    for tick in 2..4098 {
        let idle = r.begin_idle(generation).unwrap();
        if tick % 3 == 0 {
            assert!(r.request_idle_stop().unwrap());
        }
        let request = r.prepare_rearm(key).unwrap();
        r.rearm(request, tick).unwrap();
        assert_eq!(r.idle_unchanged(idle), Ok(false));
        r.end_idle(idle).unwrap();
        assert_eq!(r.reserve_driver(), Ok(None));
        assert_eq!(r.stop_if_requested(generation), Ok(false));
        assert_eq!(r.begin_fire(tick - 1), Ok(None));
        let dispatch = r.begin_fire(tick).unwrap().unwrap();
        assert_eq!(dispatch.key(), key);
        r.finish_fire(dispatch).unwrap();
        assert_eq!(r.snapshot().retained, 1);
        assert_eq!(r.snapshot().armed, 0);
        assert!(r.consistent());
    }
    assert!(r.request_idle_stop().unwrap());
    assert!(r.stop_if_requested(generation).unwrap());
    cancel(&mut r, key);
}

#[test]
fn idle_close_waits_for_cancellation_that_begins_after_the_root_stop_request() {
    let mut r = Registry::<1>::new();
    let (key, generation) = completed_driver(&mut r);
    let idle = r.begin_idle(generation).unwrap();
    assert!(r.request_idle_stop().unwrap());
    let cancellation = r.begin_cancel(key).unwrap();
    assert!(r.consistent());
    assert!(!r.snapshot().stop_requested);
    r.end_idle(idle).unwrap();
    assert_eq!(r.stop_if_requested(generation), Ok(false));
    assert_eq!(r.progress(), Progress::Pending);
    // The old stop notification has already returned. While cancellation is
    // still settling, the worker must be allowed to park instead of spinning
    // on that obsolete close request. Cleanup needs a new root notification.
    let next_idle = r.begin_idle(generation).unwrap();
    assert_eq!(r.idle_unchanged(next_idle), Ok(true));
    assert!(!r.request_idle_stop().unwrap());
    assert!(r.finish_cancel(cancellation).unwrap());
    assert!(r.request_idle_stop().unwrap());
    assert_eq!(r.idle_unchanged(next_idle), Ok(false));
    r.end_idle(next_idle).unwrap();
    assert!(r.stop_if_requested(generation).unwrap());
    assert_eq!(r.progress(), Progress::Empty);
}
