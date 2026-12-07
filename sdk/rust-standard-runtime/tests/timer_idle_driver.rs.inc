// SPDX-License-Identifier: MIT OR Apache-2.0
// Real timer/root/WaitLease sources, with explicit single-thread scheduling ports.

fn rearm_on_idle(
    delay: std::rc::Rc<RefCell<futures_timer::Delay>>,
    waker: Waker,
    remaining: usize,
) {
    hook(Boundary::IdleWait, move || {
        assert_eq!(count(Kind::Task), 1);
        assert_eq!(count(Kind::Wait), 1);
        assert_eq!(count(Kind::Timer), 0);
        assert_eq!(count(Kind::Result), 1);
        assert_eq!(with_host(|host| host.spawned), 1);
        as_root(|| {
            let mut delay = delay.borrow_mut();
            assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
            delay.reset(Duration::from_nanos(1));
            assert_eq!(poll_delay(&mut delay, &waker), Poll::Pending);
        });
        if remaining > 1 {
            rearm_on_idle(delay, waker, remaining - 1);
        }
    });
}

#[test]
fn idle_ordinary_delay_recurrence_reuses_one_worker_across_512_empty_queues() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let delay = std::rc::Rc::new(RefCell::new(futures_timer::Delay::new(
        Duration::from_nanos(1),
    )));
    assert_eq!(poll_delay(&mut delay.borrow_mut(), &waker), Poll::Pending);
    rearm_on_idle(delay.clone(), waker, 512);
    drive_all();
    assert_eq!(now(), 513);
    assert_eq!(observed.woken.get(), 513);
    assert_eq!(observed.cloned.get(), 513); // one actual stored waker for each timer revision
    assert_eq!(with_host(|host| host.spawned), 1);
    assert_eq!(with_host(|host| host.timer_starts), 513);
    assert_eq!(with_host(|host| host.canonical_suspends), 513);
    assert_eq!(count(Kind::Task), 0);
    assert_eq!(count(Kind::Wait), 0);
    assert_eq!(count(Kind::Result), 1);
    drop(delay);
    installed.finish();
}

#[test]
fn idle_new_timer_uses_existing_worker_and_does_not_advance_the_clock_to_wake_it() {
    let installed = Installed::new();
    let first = timer_driver::create(7).unwrap();
    let second = std::rc::Rc::new(Cell::new(None));
    let captured = second.clone();
    hook(Boundary::IdleWait, move || {
        assert_eq!(now(), 7);
        let next = as_root(|| timer_driver::create(3)).unwrap();
        assert_eq!(now(), 7);
        captured.set(Some(next));
        assert_eq!(with_host(|host| host.spawned), 1);
        assert_eq!(count(Kind::Timer), 1); // new logical timer, no physical standby timer
        assert_eq!(count(Kind::Wait), 1);
    });
    drive_all();
    assert_eq!(now(), 10);
    assert_eq!(with_host(|host| host.spawned), 1);
    assert_eq!(with_host(|host| host.canonical_suspends), 2);
    let second = second.get().unwrap();
    assert_eq!(timer_driver::readiness(second).unwrap(), Readiness::Ready);
    timer_driver::cancel(first).unwrap();
    timer_driver::cancel(second).unwrap();
    installed.finish();
}

#[test]
fn idle_work_after_stop_notification_revokes_shutdown_before_actual_wait_return() {
    let installed = Installed::new();
    let handle = timer_driver::create(4).unwrap();
    hook(Boundary::IdleWait, move || {
        assert!(!as_root(scan));
        assert!(with_host(|host| host.resume_pending));
        assert_eq!(count(Kind::Wait), 1);
    });
    hook(Boundary::IdleReturn, move || {
        as_root(|| timer_driver::reset(handle, 6)).unwrap();
        assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Pending);
        assert_eq!(count(Kind::Task), 1);
        assert_eq!(with_host(|host| host.canonical_resumes), 1);
    });
    drive_all();
    assert_eq!(now(), 10);
    assert_eq!(with_host(|host| host.spawned), 1);
    assert_eq!(with_host(|host| host.canonical_suspends), 2);
    assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Ready);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn idle_work_during_wait_admission_cancels_the_unlinked_empty_observation() {
    let installed = Installed::new();
    let (_, waker) = waker();
    let handle = timer_driver::create(5).unwrap();
    timer_driver::poll(handle, &waker).unwrap();
    hook(Boundary::WakeWaker, move || {
        hook(Boundary::Admit(Kind::Wait), move || {
            assert_eq!(count(Kind::Timer), 0);
            as_root(|| timer_driver::reset(handle, 8)).unwrap();
        });
    });
    drive_all();
    assert_eq!(now(), 13);
    assert_eq!(with_host(|host| host.timer_starts), 2);
    assert_eq!(with_host(|host| host.canonical_suspends), 1);
    assert_eq!(with_host(|host| host.spawned), 1);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn idle_root_stop_during_wait_admission_does_not_require_a_lost_notification() {
    let installed = Installed::new();
    let (_, waker) = waker();
    let handle = timer_driver::create(5).unwrap();
    timer_driver::poll(handle, &waker).unwrap();
    hook(Boundary::WakeWaker, move || {
        hook(Boundary::Admit(Kind::Wait), || {
            assert_eq!(count(Kind::Wait), 0);
            assert!(!as_root(scan));
            assert_eq!(count(Kind::Task), 1);
        });
    });
    drive_all();
    assert_eq!(with_host(|host| host.canonical_suspends), 0);
    assert_eq!(count(Kind::Task), 0);
    assert_eq!(count(Kind::Wait), 0);
    assert_eq!(now(), 5);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn idle_last_result_drop_cannot_free_service_before_actual_wait_settlement() {
    let installed = Installed::new();
    let handle = timer_driver::create(2).unwrap();
    hook(Boundary::IdleWait, move || {
        as_root(|| timer_driver::cancel(handle)).unwrap();
        assert_eq!(count(Kind::Result), 0);
        assert_eq!(count(Kind::Task), 1);
        assert!(!as_root(scan));
    });
    hook(Boundary::IdleReturn, || {
        hook(Boundary::Settle(Kind::Wait), || {
            assert_eq!(count(Kind::Wait), 1);
            assert_eq!(count(Kind::Native), 1);
            assert!(!as_root(scan));
            assert_eq!(count(Kind::Native), 1);
        });
    });
    drive_all();
    installed.finish();
    assert!(timer_driver::readiness(handle).is_err());
}

#[test]
fn idle_failed_new_timer_admission_keeps_existing_result_and_closes_without_leak() {
    let installed = Installed::new();
    let handle = timer_driver::create(9).unwrap();
    hook(Boundary::IdleWait, move || {
        deny(Kind::Timer);
        let error = as_root(|| timer_driver::create(100)).unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::WouldBlock);
        assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Ready);
        assert_eq!(count(Kind::Result), 1);
        assert_eq!(count(Kind::Timer), 0);
        assert_eq!(with_host(|host| host.spawned), 1);
    });
    drive_all();
    assert_eq!(now(), 9);
    assert_eq!(count(Kind::Task), 0);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn idle_closed_worker_can_restart_for_a_retained_ready_delay_without_stale_wake() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let mut delay = futures_timer::Delay::new(Duration::from_nanos(3));
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Pending);
    drive_all();
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
    assert_eq!(count(Kind::Task), 0);
    delay.reset(Duration::from_nanos(4));
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Pending);
    assert_eq!(count(Kind::Task), 1);
    drive_all();
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
    assert_eq!(now(), 7);
    assert_eq!(observed.woken.get(), 2);
    assert_eq!(with_host(|host| host.spawned), 2);
    assert_eq!(with_host(|host| host.canonical_suspends), 2);
    drop(delay);
    installed.finish();
}

#[test]
fn idle_ready_result_rearm_invalidates_an_earlier_root_quiescence_stamp() {
    let installed = Installed::new();
    let handle = timer_driver::create(1).unwrap();
    drive_all();
    let stamp = unsafe { executor_root::progress_all() }.unwrap();
    assert!(executor_root::unchanged(stamp));
    timer_driver::reset(handle, 1).unwrap();
    assert!(!executor_root::unchanged(stamp));
    assert!(!scan());
    drive_all();
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}
