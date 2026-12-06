//! Numeric outbound TCP for the stock Rust WASI Preview 2 sysroot.
#![cfg(target_arch = "wasm32")]

wit_bindgen::generate!({
    path: "wit",
    world: "socket",
    generate_all,
    sync: true,
});

mod poll;
mod quota;
mod streams;
mod tcp;
mod udp;

use poll::Pollable as ClosedPoll;
use streams::{Input as ClosedInput, Output as ClosedOutput, StreamFailure as ClosedError};
include!("closed_support.rs");

impl io::poll::Guest for ClosedRuntime {
    type Pollable = ClosedPoll;

    fn poll(inputs: Vec<io::poll::PollableBorrow<'_>>) -> Vec<u32> {
        ClosedPoll::wait(inputs)
    }
}

use exports::wasi::sockets::{ip_name_lookup, network};

// A numeric grant cannot authorize a hostname lookup. The upstream resolver
// returns this error to its caller before a socket or resource exists.
enum NoResolver {}

impl ip_name_lookup::Guest for ClosedRuntime {
    type ResolveAddressStream = NoResolver;

    fn resolve_addresses(
        _: network::NetworkBorrow<'_>,
        _: String,
    ) -> Result<ip_name_lookup::ResolveAddressStream, network::ErrorCode> {
        Err(network::ErrorCode::AccessDenied)
    }
}

impl ip_name_lookup::GuestResolveAddressStream for NoResolver {
    fn resolve_next_address(&self) -> Result<Option<network::IpAddress>, network::ErrorCode> {
        match *self {}
    }

    fn subscribe(&self) -> io::poll::Pollable {
        match *self {}
    }
}

impl exports::wasi::random::insecure_seed::Guest for ClosedRuntime {
    fn insecure_seed() -> (u64, u64) {
        use std::cell::OnceCell;
        thread_local! {
            static SEED: OnceCell<(u64, u64)> = const { OnceCell::new() };
        }
        SEED.with(|seed| *seed.get_or_init(hash_seed))
    }
}

fn hash_seed() -> (u64, u64) {
    let bytes = latent::random::random::bytes(16).expect("explicit hash seed request failed");
    let seed: [u8; 16] = bytes.try_into().expect("expected a 128-bit hash seed");
    (
        u64::from_le_bytes(seed[..8].try_into().unwrap()),
        u64::from_le_bytes(seed[8..].try_into().unwrap()),
    )
}

export!(ClosedRuntime);
