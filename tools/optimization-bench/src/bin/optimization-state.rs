#[path = "../state/mod.rs"]
mod state;

fn main() {
    if let Err(reason) = state::run() {
        eprintln!("optimization-state: {reason}");
        std::process::exit(1);
    }
}
