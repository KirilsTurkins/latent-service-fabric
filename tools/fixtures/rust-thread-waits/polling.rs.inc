    if matches!(name.as_str(), "spin-hint" | "join-poll" | "scoped-join-poll" | "try-recv-empty"
        | "try-iter-empty" | "try-send-full" | "once-poll" | "once-lock-poll" | "lazy-lock-poll"
        | "atomic-handshake" | "exchange" | "weak-exchange") {
        return Ok(application_dependency::polling_workers(&name));
    }
