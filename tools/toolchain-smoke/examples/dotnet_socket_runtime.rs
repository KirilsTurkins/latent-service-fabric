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

#[path = "../../../sdk/dotnet-guest/runtime/socket/numeric_timer.rs"]
mod socket_time;

include!("../../../sdk/dotnet-guest/runtime/socket/support.rs");

impl io::poll::Guest for ClosedRuntime {
    type Pollable = ClosedPoll;
    fn poll(inputs: Vec<io::poll::PollableBorrow<'_>>) -> Vec<u32> {
        ClosedPoll::wait(inputs)
    }
}
impl io::poll::GuestPollable for ClosedPoll {
    fn block(&self) {
        self.block_source();
    }
}

export!(ClosedRuntime);
