//! An admitted numeric TCP socket port for the pinned NativeAOT WASI libc.
#![cfg(target_arch = "wasm32")]

wit_bindgen::generate!({
    path: [
        "../../wit/platform/clock",
        "../../wit/platform/network",
        "../../wit/platform/network-nonblocking",
        "../../sdk/dotnet-guest/runtime/socket/wit/deps/io.wit",
        "../../sdk/dotnet-guest/runtime/wit/deps/clocks.wit",
        "../../sdk/dotnet-guest/runtime/wit/deps/cli.wit",
        "../../sdk/dotnet-guest/runtime/wit/deps/filesystem.wit",
        "../../sdk/dotnet-guest/runtime/wit/deps/random.wit",
        "../../sdk/dotnet-guest/runtime/socket/wit/deps/sockets.wit",
        "../../sdk/dotnet-guest/runtime/socket/wit/world.wit",
    ],
    world: "latent:dotnet-socket-runtime/socket@0.1.0",
    generate_all,
    sync: true,
});

#[path = "../../../sdk/dotnet-guest/runtime/socket/poll.rs"]
mod poll;
#[path = "../../../sdk/dotnet-guest/runtime/http/quota.rs"]
mod quota;
#[path = "../../../sdk/dotnet-guest/runtime/socket/streams.rs"]
mod streams;
#[path = "../../../sdk/dotnet-guest/runtime/socket/tcp.rs"]
mod tcp;
#[path = "../../../sdk/dotnet-guest/runtime/socket/udp.rs"]
mod udp;

use poll::Pollable as ClosedPoll;
use streams::{Input as ClosedInput, Output as ClosedOutput, StreamFailure as ClosedError};
include!("../../../sdk/dotnet-guest/runtime/closed_support.rs");

impl io::poll::Guest for ClosedRuntime {
    type Pollable = ClosedPoll;
    fn poll(inputs: Vec<io::poll::PollableBorrow<'_>>) -> Vec<u32> {
        ClosedPoll::wait(inputs)
    }
}
use exports::wasi::sockets::{ip_name_lookup, network};
use std::cell::Cell;

struct NumericAddress {
    address: Cell<Option<network::Ipv4Address>>,
    _slot: quota::Slot,
}

impl ip_name_lookup::Guest for ClosedRuntime {
    type ResolveAddressStream = NumericAddress;

    fn resolve_addresses(
        _: network::NetworkBorrow<'_>,
        name: String,
    ) -> Result<ip_name_lookup::ResolveAddressStream, network::ErrorCode> {
        // This profile parses dotted IPv4 locally. Hostnames require a separately granted resolver.
        let address: std::net::Ipv4Addr =
            name.parse().map_err(|_| network::ErrorCode::AccessDenied)?;
        let [a, b, c, d] = address.octets();
        Ok(ip_name_lookup::ResolveAddressStream::new(NumericAddress {
            address: Cell::new(Some((a, b, c, d))),
            _slot: quota::Slot::new(),
        }))
    }
}

impl ip_name_lookup::GuestResolveAddressStream for NumericAddress {
    fn resolve_next_address(&self) -> Result<Option<network::IpAddress>, network::ErrorCode> {
        Ok(self.address.take().map(network::IpAddress::Ipv4))
    }

    fn subscribe(&self) -> io::poll::Pollable {
        ClosedPoll::closed()
    }
}

export!(ClosedRuntime);
