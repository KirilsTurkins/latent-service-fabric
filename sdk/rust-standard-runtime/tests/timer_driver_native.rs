// SPDX-License-Identifier: MIT OR Apache-2.0
//! Actual timer/Delay/root/physical-wait source with explicit native host ports.
#![allow(dead_code)]
include!("timer_driver_support.rs.inc");

#[test]
fn ordinary_zero_delay_does_not_create_service_worker_or_owner() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let mut delay = futures_timer::Delay::new(Duration::ZERO);
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
    delay.reset(Duration::ZERO);
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
    assert_eq!(observed.cloned.get(), 0);
    assert_eq!(format!("{delay:?}"), "Delay");
    assert!(with_host(
        |host| host.owners.is_empty() && host.events.is_empty()
    ));
    drop(delay);
    installed.finish();
}

#[test]
fn ordinary_delay_uses_one_driver_and_releases_after_actual_result_drop() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let mut a = futures_timer::Delay::new(Duration::from_nanos(10));
    let mut b = futures_timer::Delay::new(Duration::from_nanos(20));
    assert_eq!(poll_delay(&mut a, &waker), Poll::Pending);
    assert_eq!(poll_delay(&mut b, &waker), Poll::Pending);
    assert_eq!(count(Kind::Result), 2);
    assert_eq!(count(Kind::Timer), 2);
    assert_eq!(count(Kind::Task), 1);
    assert_eq!(count(Kind::Native), 3); // service and two actual stored wakers
    assert!(!scan());
    drive_all();
    assert_eq!(observed.woken.get(), 2);
    assert_eq!(poll_delay(&mut a, &waker), Poll::Ready(()));
    assert_eq!(poll_delay(&mut b, &waker), Poll::Ready(()));
    assert_eq!(count(Kind::Task), 0);
    assert_eq!(count(Kind::Timer), 0);
    assert_eq!(count(Kind::Wait), 0);
    assert_eq!(count(Kind::Result), 2);
    assert!(scan()); // quiescent infrastructure is not unfinished work
    assert_eq!(count(Kind::Native), 1);
    assert_eq!(with_host(|host| host.spawned), 1);
    drop(a);
    assert_eq!(count(Kind::Result), 1);
    drop(b);
    installed.finish();
}

#[test]
fn identical_waker_is_not_recloned_and_replacement_drops_outside_registry_borrow() {
    let installed = Installed::new();
    let (first, wa) = waker();
    let (second, wb) = waker();
    let handle = timer_driver::create(10).unwrap();
    assert_eq!(timer_driver::poll(handle, &wa).unwrap(), Readiness::Pending);
    for _ in 0..20 {
        assert_eq!(timer_driver::poll(handle, &wa).unwrap(), Readiness::Pending);
    }
    assert_eq!(first.cloned.get(), 1);
    hook(Boundary::DropWaker, move || {
        assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Pending);
        assert_eq!(count(Kind::Native), 3); // old + replacement + service
        assert!(!scan());
    });
    timer_driver::poll(handle, &wb).unwrap();
    assert_eq!(first.dropped.get(), 1);
    assert_eq!(second.cloned.get(), 1);
    drive_all();
    assert_eq!(first.woken.get(), 0);
    assert_eq!(second.woken.get(), 1);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn cancellation_during_physical_await_fences_wakeup_but_keeps_live_owners() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let handle = timer_driver::create(100).unwrap();
    timer_driver::poll(handle, &waker).unwrap();
    hook(Boundary::AwaitTimer, move || {
        as_root(|| timer_driver::cancel(handle)).unwrap();
        assert!(timer_driver::readiness(handle).is_err());
        assert_eq!(count(Kind::Result), 0);
        assert_eq!(count(Kind::Timer), 1); // physically awaiting stopped timer
        assert_eq!(count(Kind::Wait), 2); // queue wait and pending host-await
        assert_eq!(count(Kind::Task), 1);
        assert!(!scan());
        assert!(with_host(|host| host
            .timers
            .values()
            .all(|timer| timer.stopped && timer.awaiting)));
    });
    drive_all();
    assert_eq!(observed.woken.get(), 0);
    assert_eq!(observed.dropped.get(), 1);
    assert_eq!(count(Kind::Timer), 0);
    assert_eq!(count(Kind::Wait), 0);
    installed.finish();
}

#[test]
fn reset_during_physical_await_recomputes_deadline_after_real_stop_return() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let handle = timer_driver::create(100).unwrap();
    timer_driver::poll(handle, &waker).unwrap();
    hook(Boundary::AwaitTimer, move || {
        advance(2);
        as_root(|| timer_driver::reset(handle, 3)).unwrap();
        assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Pending);
        assert_eq!(count(Kind::Timer), 2); // replacement plus old physical await
    });
    drive_all();
    assert_eq!(now(), 5);
    assert_eq!(observed.woken.get(), 1);
    assert_eq!(with_host(|host| host.timer_starts), 2);
    assert_eq!(with_host(|host| host.spawned), 1);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn reset_during_wait_admission_closes_the_unlinked_notification_window() {
    let installed = Installed::new();
    let handle = timer_driver::create(100).unwrap();
    hook(Boundary::Admit(Kind::Wait), move || {
        advance(5);
        as_root(|| timer_driver::reset(handle, 2)).unwrap();
    });
    drive_all();
    assert_eq!(now(), 7);
    assert_eq!(with_host(|host| host.timer_starts), 2);
    assert_eq!(with_host(|host| host.timer_awaits), 1);
    assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Ready);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn elapsed_while_wait_is_admitted_cancels_the_unused_physical_timer() {
    let installed = Installed::new();
    let handle = timer_driver::create(10).unwrap();
    hook(Boundary::StartTimer, || advance(10));
    drive_all();
    assert_eq!(now(), 10);
    assert_eq!(with_host(|host| host.timer_awaits), 0);
    assert_eq!(count(Kind::Wait), 0);
    assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Ready);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn waker_callback_can_reset_its_timer_without_old_settlement_erasing_new_work() {
    let installed = Installed::new();
    let (_, waker) = waker();
    let handle = timer_driver::create(5).unwrap();
    timer_driver::poll(handle, &waker).unwrap();
    hook(Boundary::WakeWaker, move || {
        assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Ready);
        assert_eq!(count(Kind::Timer), 1); // old logical owner stays through callback
        as_root(|| timer_driver::reset(handle, 7)).unwrap();
        assert_eq!(count(Kind::Timer), 2);
        assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Pending);
        assert!(!scan());
    });
    drive_all();
    assert_eq!(now(), 12);
    assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Ready);
    assert_eq!(with_host(|host| host.spawned), 1);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn cancellation_inside_waker_retains_dispatch_until_callback_really_returns() {
    let installed = Installed::new();
    let (_, waker) = waker();
    let handle = timer_driver::create(5).unwrap();
    timer_driver::poll(handle, &waker).unwrap();
    hook(Boundary::WakeWaker, move || {
        timer_driver::cancel(handle).unwrap();
        assert_eq!(count(Kind::Result), 0);
        assert_eq!(count(Kind::Timer), 1);
        assert_eq!(count(Kind::Native), 2);
        assert!(!scan());
    });
    drive_all();
    installed.finish();
}

#[test]
fn timer_firing_during_waker_clone_does_not_lose_readiness_or_store_dead_waker() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let handle = timer_driver::create(5).unwrap();
    hook(Boundary::CloneWaker, || {
        drive_all();
    });
    assert_eq!(
        timer_driver::poll(handle, &waker).unwrap(),
        Readiness::Ready
    );
    assert_eq!(observed.cloned.get(), 1);
    assert_eq!(observed.dropped.get(), 1);
    assert_eq!(observed.woken.get(), 0);
    assert_eq!(count(Kind::Native), 1);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn logical_timer_admission_failure_rolls_back_result_without_publishing_handle() {
    let installed = Installed::new();
    deny(Kind::Timer);
    hook(Boundary::Settle(Kind::Result), || {
        assert_eq!(count(Kind::Result), 1);
        assert!(!scan()); // Reserved remains visible during real settlement
    });
    assert_eq!(
        timer_driver::create(1).unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    assert_eq!(count(Kind::Result), 0);
    assert_eq!(count(Kind::Task), 0);
    installed.finish();
}

#[test]
fn service_and_root_registration_admission_failures_leave_no_hidden_allocation() {
    for kind in [Kind::Native, Kind::Executor, Kind::Result] {
        let installed = Installed::new();
        deny(kind);
        assert_eq!(
            timer_driver::create(1).unwrap_err().kind(),
            io::ErrorKind::WouldBlock
        );
        assert_eq!(with_host(|host| host.spawned), 0);
        installed.finish();
    }
}

#[test]
fn failed_reset_preserves_original_deadline_and_owner_until_caller_cancels() {
    let installed = Installed::new();
    let handle = timer_driver::create(10).unwrap();
    deny(Kind::Timer);
    assert_eq!(
        timer_driver::reset(handle, 99).unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    assert_eq!(count(Kind::Timer), 1);
    drive_all();
    assert_eq!(now(), 10);
    assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Ready);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn waker_admission_refusal_does_not_invoke_clone_or_replace_existing_registration() {
    let installed = Installed::new();
    let (first, wa) = waker();
    let (second, wb) = waker();
    let handle = timer_driver::create(10).unwrap();
    timer_driver::poll(handle, &wa).unwrap();
    deny(Kind::Native);
    assert_eq!(
        timer_driver::poll(handle, &wb).unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    assert_eq!(second.cloned.get(), 0);
    drive_all();
    assert_eq!(first.woken.get(), 1);
    assert_eq!(second.woken.get(), 0);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn bounded_slots_reject_before_result_admission_and_reset_history_stays_bounded() {
    let installed = Installed::new();
    let handles: Vec<_> = (0..timer_registry::MAX_TIMERS)
        .map(|_| timer_driver::create(1).unwrap())
        .collect();
    let before = with_host(|host| host.events.len());
    assert_eq!(
        timer_driver::create(1).unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    assert!(!with_host(
        |host| host.events[before..].contains(&Boundary::Admit(Kind::Result))
    ));
    for n in 1..1000 {
        timer_driver::reset(handles[0], n).unwrap();
    }
    assert_eq!(count(Kind::Result), 64);
    assert_eq!(count(Kind::Timer), 64);
    assert_eq!(count(Kind::Native), 1);
    assert_eq!(count(Kind::Task), 1);
    for handle in handles {
        timer_driver::cancel(handle).unwrap();
    }
    installed.finish();
}

#[test]
fn late_keys_cannot_address_replacement_service_or_another_activation() {
    let old;
    {
        let installed = Installed::new();
        old = timer_driver::create(1).unwrap();
        timer_driver::cancel(old).unwrap();
        installed.finish();
        let new = timer_driver::create(1).unwrap();
        assert_ne!(old.service, new.service);
        assert!(timer_driver::readiness(old).is_err());
        assert!(timer_driver::reset(old, 0).is_err());
        assert!(timer_driver::cancel(old).is_err());
        timer_driver::cancel(new).unwrap();
    }
    let installed = Installed::new();
    let next = timer_driver::create(1).unwrap();
    assert_ne!(old.generation, next.generation);
    assert!(timer_driver::readiness(old).is_err());
    assert_eq!(timer_driver::readiness(next).unwrap(), Readiness::Pending);
    timer_driver::cancel(next).unwrap();
    installed.finish();
}

#[test]
fn ordinary_delay_can_be_rearmed_after_ready_and_zero_reset_still_wakes_waiter() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let mut delay = futures_timer::Delay::new(Duration::from_nanos(2));
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Pending);
    drive_all();
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
    delay.reset(Duration::from_nanos(10));
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Pending);
    delay.reset(Duration::ZERO);
    drive_all();
    assert_eq!(now(), 2);
    assert_eq!(observed.woken.get(), 2);
    assert_eq!(poll_delay(&mut delay, &waker), Poll::Ready(()));
    assert_eq!(count(Kind::Result), 1);
    drop(delay);
    installed.finish();
}

#[test]
fn failing_worker_start_never_returns_an_elapsed_delay_or_keeps_a_result_owner() {
    let installed = Installed::new();
    with_host(|host| host.spawn_error = true);
    assert_eq!(
        timer_driver::create(10).unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    assert_eq!(count(Kind::Result), 0);
    assert_eq!(count(Kind::Timer), 0);
    assert_eq!(count(Kind::Task), 0);
    let next = timer_driver::create(2).unwrap();
    drive_all();
    assert_eq!(timer_driver::readiness(next).unwrap(), Readiness::Ready);
    timer_driver::cancel(next).unwrap();
    installed.finish();
}

#[test]
fn a_full_ready_batch_yields_only_after_actual_callback_and_owner_retirement() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let handles: Vec<_> = (0..64)
        .map(|_| {
            let handle = timer_driver::create(1).unwrap();
            timer_driver::poll(handle, &waker).unwrap();
            handle
        })
        .collect();
    let first = observed.clone();
    hook(Boundary::Yield, move || {
        assert_eq!(first.woken.get(), timer_driver::MAX_DELIVERIES_PER_TURN);
        assert_eq!(count(Kind::Timer), 32);
        assert_eq!(count(Kind::Native), 33);
        assert!(!scan());
    });
    drive_all();
    assert_eq!(observed.woken.get(), 64);
    assert_eq!(
        with_host(|host| host
            .events
            .iter()
            .filter(|&&b| b == Boundary::Yield)
            .count()),
        1
    );
    for handle in handles {
        timer_driver::cancel(handle).unwrap();
    }
    installed.finish();
}

fn requeue_on_wake(handle: Handle, waker: Waker, remaining: usize) {
    hook(Boundary::WakeWaker, move || {
        if remaining == 0 {
            return;
        }
        timer_driver::reset(handle, 0).unwrap();
        assert_eq!(
            timer_driver::poll(handle, &waker).unwrap(),
            Readiness::Pending
        );
        requeue_on_wake(handle, waker, remaining - 1);
    });
}

#[test]
fn self_rearming_ready_timer_cannot_monopolize_the_drivers_ready_loop() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let handle = timer_driver::create(1).unwrap();
    timer_driver::poll(handle, &waker).unwrap();
    requeue_on_wake(handle, waker.clone(), 96);
    let during = observed.clone();
    hook(Boundary::Yield, move || {
        assert_eq!(during.woken.get(), 32);
        assert_eq!(timer_driver::readiness(handle).unwrap(), Readiness::Pending);
        assert_eq!(count(Kind::Timer), 1); // finished revision no longer charged
        // A ready sibling can inspect the committed state here. The callback
        // itself is bounded by the test, not by an invented compiler proof.
        advance(20);
    });
    drive_all();
    assert_eq!(observed.woken.get(), 97);
    assert_eq!(
        with_host(|host| host
            .events
            .iter()
            .filter(|&&b| b == Boundary::Yield)
            .count()),
        3
    );
    assert_eq!(now(), 20);
    timer_driver::cancel(handle).unwrap();
    installed.finish();
}

#[test]
fn sibling_cancellation_during_batch_yield_invalidates_cached_due_work() {
    let installed = Installed::new();
    let (observed, waker) = waker();
    let handles: Vec<_> = (0..64)
        .map(|_| {
            let handle = timer_driver::create(1).unwrap();
            timer_driver::poll(handle, &waker).unwrap();
            handle
        })
        .collect();
    let cancelled = handles[32..].to_vec();
    hook(Boundary::Yield, move || {
        as_root(|| {
            for handle in cancelled {
                timer_driver::cancel(handle).unwrap();
            }
        });
        assert_eq!(count(Kind::Timer), 0);
        assert!(!scan()); // driver has not acknowledged its own exit yet
    });
    drive_all();
    assert_eq!(observed.woken.get(), 32);
    assert_eq!(observed.dropped.get(), 32);
    for &handle in &handles[..32] {
        timer_driver::cancel(handle).unwrap();
    }
    installed.finish();
}

include!("timer_idle_driver.rs.inc");
