fn main() {
    let port = std::env::args().nth(1).unwrap().parse().unwrap();
    let mode = std::env::args().nth(2).unwrap();
    match application_dependency::exchange(port, &mode) {
        Ok(value) => println!("{value}"),
        Err(error) => println!("{:?}", error.kind()),
    }
}
