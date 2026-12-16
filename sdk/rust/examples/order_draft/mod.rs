use latent_sdk::management::CallOptions;
use std::io::{BufRead, Read};
use zeroize::Zeroizing;

pub const TENANT: &str = "examples";
pub const ENTITY: &str = "alice";
pub type Result<T> = std::result::Result<T, &'static str>;

pub fn credential(input: &mut impl BufRead) -> Result<Zeroizing<String>> {
    let mut line = Zeroizing::new(String::new());
    input
        .take(8193)
        .read_line(&mut line)
        .map_err(|_| "credential input")?;
    if line.pop() != Some('\n') || line.is_empty() || !line.bytes().all(|b| b.is_ascii_graphic()) {
        return Err("invalid credential line");
    }
    Ok(line)
}

pub fn options() -> CallOptions {
    CallOptions {
        timeout_millis: Some(15_000),
    }
}
