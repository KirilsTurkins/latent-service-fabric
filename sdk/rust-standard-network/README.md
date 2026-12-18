# latent-standard-network

The selected Rust compiler links this Wasm bridge into the matching standard
library. Application code uses `std::net::TcpStream` through the
[standard TCP profile](../rust-standard-runtime/README.md#outbound-tcp-through-the-standard-library).
Select the compiler and sysroot together. The internal `extern "Rust"` functions
in [src/lib.rs](src/lib.rs) depend on that compiler's object layout.

## Connection ownership

The bridge maps socket operations to [typed stream imports](../../wit/platform/network).
A socket keeps the connection resource and the first write failure. Reads
and writes use bounded windows, including vectored I/O. Dropping the owner
closes its remaining handle. Connect, shutdown and timeouts retain the
invocation's host policy and deadline.

| Build selection | Additional behavior |
| --- | --- |
| Default | Blocking numeric IPv4 TCP |
| `nonblocking` | Adds nonblocking reads and writes through the [companion interface](../../wit/platform/network-nonblocking) |
| `named-ipv4` | Includes nonblocking support and keeps one [resolved host grant](../../wit/platform/network-named-ipv4) with its address so the host can check the original target |

The host still needs to grant the destination, port and operation. A second
name lookup or connection attempt in the same named instance fails with a
quota error. A named connect cannot take an operation-specific timeout. A numeric-only
build returns an unsupported-operation error for a name lookup.

## Exercise the selected build

Follow the [network selection guide](../../docs/how-to/choose-network-access.md)
and [STARTTLS example](../../docs/component-development/rust-authoring.md#required-starttls-with-lettre-and-rustls).
Check the guest's imports and run the signed workload with the selected host
grants. A native Cargo build skips this wasm32 implementation.
