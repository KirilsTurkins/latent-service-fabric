use application_dependency::Exchange;
use std::sync::{mpsc, Arc};
use std::thread;

fn main() {
    if std::env::args().nth(1).as_deref() == Some("guard-progress") {
        println!("{}", application_dependency::guard_progress());
        return;
    }
    if std::env::args().nth(1).as_deref() == Some("scoped") {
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
