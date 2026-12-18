use std::{sync::mpsc, thread};

fn main() {
    let (send, receive) = mpsc::channel();
    let worker = thread::spawn(move || application_dependency::weighted_sum(receive.recv().unwrap()));
    send.send(41).unwrap();
    println!("{}", worker.join().unwrap());
}
