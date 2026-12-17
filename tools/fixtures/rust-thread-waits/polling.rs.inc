    if matches!(name.as_str(), "flush-ok" | "flush-error") {
        return Ok(application_dependency::buffered_worker(name == "flush-error", false));
    }
    if matches!(name.as_str(), "spin-hint" | "join-poll" | "scoped-join-poll" | "try-recv-empty"
        | "try-iter-empty" | "try-send-full" | "once-poll" | "once-lock-poll" | "lazy-lock-poll"
        | "atomic-handshake" | "scalar-fold" | "exchange" | "weak-exchange" | "swap" | "read-before-retry"
        | "ticket-lock" | "word-lock") {
        return Ok(application_dependency::polling_workers(&name));
    }
