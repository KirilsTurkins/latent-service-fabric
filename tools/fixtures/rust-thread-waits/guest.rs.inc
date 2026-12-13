    if matches!(name.as_str(), "worker-panic" | "drop-panic" | "detached-panic" | "detached-ok") {
        return Ok(application_dependency::worker_exit(&name, !name.starts_with("detached-")));
    }
    if matches!(name.as_str(), "single-stack" | "shared-stack") {
        return Ok(application_dependency::requested_stacks(name == "shared-stack"));
    }
    if matches!(name.as_str(), "single-heap" | "shared-heap") {
        return Ok(application_dependency::shared_heap(name == "shared-heap"));
    }
    if matches!(name.as_str(), "barrier" | "once-wait" | "channel-timeout") {
        return Ok(application_dependency::rendezvous(&name));
    }
    if matches!(name.as_str(), "handoff" | "trap-with-worker") {
        return application_dependency::worker_handoff(name == "trap-with-worker");
    }
    if matches!(name.as_str(), "child-mutex" | "child-write" | "child-read") {
        application_dependency::worker_owned_probe(&name);
        return Ok(format!("{name}: child-owned guard released"));
    }
    if matches!(name.as_str(), "spin-hint" | "join-poll" | "scoped-join-poll" | "try-recv-empty"
        | "try-iter-empty" | "try-send-full" | "once-poll" | "once-lock-poll" | "lazy-lock-poll") {
        return Ok(application_dependency::polling_workers(&name));
    }
    if name == "sequential-starts" {
        return Ok(application_dependency::sequential_worker_starts());
    }
    if name == "pools" {
        let first = futures_executor::ThreadPool::new().map_err(|e| e.to_string())?;
        let second = futures_executor::ThreadPool::new().map_err(|e| e.to_string())?;
        let exchange = std::sync::Arc::new(application_dependency::Exchange::default());
        let waiter = std::sync::Arc::clone(&exchange);
        let (entered, observe) = std::sync::mpsc::channel();
        let (result_send, result_receive) = std::sync::mpsc::channel();
        first.spawn_ok(async move { result_send.send(waiter.wait(entered)).unwrap(); });
        second.spawn_ok(async move { exchange.signal(observe); });
        let value = result_receive.recv().map_err(|e| e.to_string())?;
        return Ok(format!("outside-timed-workers:{value}"));
    }
    if matches!(name.as_str(), "try-lock" | "try-read" | "try-write") {
        return Ok(application_dependency::contended_probe(&name));
    }
    if matches!(name.as_str(), "park-empty" | "park-held" | "park-fresh") {
        let bytes = if name == "park-held" { 2 * 1024 * 1024 } else { 0 };
        return Ok(application_dependency::parked_capacity(bytes));
    }
    if name == "guard-progress" {
        return Ok(application_dependency::guard_progress());
    }
    if name == "scoped" {
        return Ok(application_dependency::scoped_workers());
    }
