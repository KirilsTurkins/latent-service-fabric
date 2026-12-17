use application_dependency::Exchange;
use std::sync::{mpsc, Arc};
use std::thread;

fn main() {
    let argument = std::env::args().nth(1);
    if let Some(kind @ ("flush-error" | "flush-ok")) = argument.as_deref() {
        println!("{}", application_dependency::buffered_worker(kind == "flush-error", true));
        return;
    }
    if let Some(kind @ ("worker-panic" | "drop-panic" | "detached-panic" | "detached-ok")) = argument.as_deref() {
        // A native process may exit with detached threads. Join to observe the child itself.
        println!("{}", application_dependency::worker_exit(kind, true));
        return;
    }
    if let Some(kind @ ("single-stack" | "shared-stack")) = argument.as_deref() {
        println!("{}", application_dependency::requested_stacks(kind == "shared-stack"));
        return;
    }
    if let Some(kind @ ("single-heap" | "shared-heap")) = argument.as_deref() {
        println!("{}", application_dependency::shared_heap(kind == "shared-heap"));
        return;
    }
    if let Some(kind @ ("barrier" | "once-wait" | "channel-timeout")) = argument.as_deref() {
        println!("{}", application_dependency::rendezvous(kind));
        return;
    }
    if argument.as_deref() == Some("handoff") {
        println!("{}", application_dependency::worker_handoff(false).unwrap());
        return;
    }
    if let Some(kind @ ("try-lock" | "try-read" | "try-write")) = argument.as_deref() {
        println!("{}", application_dependency::contended_probe(kind));
        return;
    }
    if let Some(kind @ ("park-empty" | "park-held")) = argument.as_deref() {
        let bytes = if kind == "park-held" { 2 * 1024 * 1024 } else { 0 };
        println!("{}", application_dependency::parked_capacity(bytes));
        return;
    }
    if let Some(kind @ ("spin-hint" | "join-poll" | "scoped-join-poll" | "try-recv-empty" | "try-iter-empty"
        | "try-send-full" | "once-poll" | "once-lock-poll" | "lazy-lock-poll"
        | "atomic-handshake" | "scalar-fold" | "exchange" | "weak-exchange" | "swap" | "read-before-retry"
        | "ticket-lock" | "word-lock")) = argument.as_deref() {
        println!("{}", application_dependency::polling_workers(kind));
        return;
    }
    if argument.as_deref() == Some("guard-progress") {
        println!("{}", application_dependency::guard_progress());
        return;
    }
    if let Some(kind @ ("child-mutex" | "child-write" | "child-read")) = argument.as_deref() {
        application_dependency::worker_owned_probe(kind);
        println!("{kind}: child-owned guard released");
        return;
    }
    if argument.as_deref() == Some("sequential-starts") {
        println!("{}", application_dependency::sequential_worker_starts());
        return;
    }
    if argument.as_deref() == Some("scoped") {
        println!("{}", application_dependency::scoped_workers());
        return;
    }
    let exchange = Arc::new(Exchange::default());
    let waiter = Arc::clone(&exchange);
    let (send, receive) = mpsc::channel();
    let worker = thread::spawn(move || waiter.wait(send));
    exchange.signal(receive);
    println!("{}", worker.join().unwrap());
}
