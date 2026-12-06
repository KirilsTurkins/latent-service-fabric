//! Managed CLR waits and numeric TCP share the admitted activation.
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
        "../../sdk/dotnet-guest/runtime/wit/deps/activation.wit",
        "../../sdk/dotnet-guest/runtime/wit/deps/retirement.wit",
        "../../sdk/dotnet-guest/runtime/wit/deps/managed-work.wit",
        "../../sdk/dotnet-guest/runtime/socket/managed.wit",
    ],
    world: "latent:dotnet-managed-socket-runtime/socket-managed@0.1.0",
    generate_all,
    sync: [
        "import:latent:network/streams@0.1.0#connect",
        "import:latent:network/streams@0.1.0#read",
        "import:latent:network/streams@0.1.0#write",
        "import:latent:network/streams@0.1.0#ready",
        "import:latent:network/streams@0.1.0#chunk-bytes",
        "import:latent:network/streams@0.1.0#shutdown",
        "import:latent:network/streams@0.1.0#close",
        "import:latent:network-nonblocking/streams@0.2.0#begin-connect",
        "import:latent:network-nonblocking/streams@0.2.0#get-connect-status",
        "import:latent:network-nonblocking/streams@0.2.0#finish-connect",
        "import:latent:network-nonblocking/streams@0.2.0#cancel-connect",
        "import:latent:network-nonblocking/streams@0.2.0#try-read",
        "import:latent:network-nonblocking/streams@0.2.0#try-write",
        "import:latent:network-nonblocking/streams@0.2.0#observe",
        "export:wasi:io/streams@0.2.6#[method]input-stream.read",
        "export:wasi:io/streams@0.2.6#[method]input-stream.blocking-read",
        "export:wasi:io/streams@0.2.6#[method]output-stream.check-write",
        "export:wasi:io/streams@0.2.6#[method]output-stream.write",
        "export:wasi:io/streams@0.2.6#[method]output-stream.flush",
        "export:wasi:io/streams@0.2.6#[method]output-stream.blocking-flush",
        "export:wasi:sockets/tcp@0.2.6#[method]tcp-socket.start-connect",
        "export:wasi:sockets/tcp@0.2.6#[method]tcp-socket.finish-connect",
        "export:wasi:sockets/tcp@0.2.6#[method]tcp-socket.shutdown",
    ],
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

#[path = "../../../sdk/dotnet-guest/runtime/http/managed.rs"]
mod managed_work;
#[path = "../../../sdk/dotnet-guest/runtime/http/owner.rs"]
mod owner;
#[path = "../../../sdk/dotnet-guest/runtime/http/pump.rs"]
mod pump;
#[path = "../../../sdk/dotnet-guest/runtime/socket/managed_timer.rs"]
mod socket_time;
#[path = "../../../sdk/dotnet-guest/runtime/http/timer.rs"]
mod timer;

include!("../../../sdk/dotnet-guest/runtime/socket/support.rs");

impl io::poll::Guest for ClosedRuntime {
    type Pollable = ClosedPoll;
    async fn poll(inputs: Vec<io::poll::PollableBorrow<'_>>) -> Vec<u32> {
        ClosedPoll::wait(inputs)
    }
}
impl io::poll::GuestPollable for ClosedPoll {
    async fn block(&self) {
        self.block_source();
    }
}

impl exports::latent::dotnet_retirement::owner::Guest for ClosedRuntime {
    async fn drain() {
        pump::Pump::drain_current();
    }
}

export!(ClosedRuntime);
