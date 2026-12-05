use application_dependency::Exchange;
use std::sync::{mpsc, Arc};
use std::thread;

fn main() {
    let exchange = Arc::new(Exchange::default());
    let waiter = Arc::clone(&exchange);
    let (send, receive) = mpsc::channel();
    let worker = thread::spawn(move || waiter.wait(send));
    exchange.signal(receive);
    println!("{}", worker.join().unwrap());
}
