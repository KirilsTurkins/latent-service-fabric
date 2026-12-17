# latent-streams-coupled

This Linux x86-64 integration test exercises the [stream provider](../latent-streams/README.md)
with signed Wasmtime guests and a real TLS peer. It has no library or binary
target. Its test-only installer cannot be selected by a standalone deployment.

## How it runs

The [manifest](Cargo.toml) selects [signed.rs](../latent-streams/src/signed.rs)
as the test root. That root uses the provider implementation directly and
combines it with the local-service fixture, package signer and test certificates.
The tests cancel a connection during opening, interrupt an active read, trap
and recover, and rotate the peer trust input. They check that the original
connection owner retires and that the next invocation can proceed.

## Run the tests

Use the signed fixture preparation and environment from the
[host stream TLS workflow](../../.github/workflows/host-stream-tls-parser.yml).
On that host, from the workspace root, run

```bash
cargo test --locked -p latent-streams-coupled --features signed-host-tls --test signed_host_tls -- --test-threads=1 signed_host_tls:: outbound::
```

A default workspace build omits the test. The additional development features
in the manifest select test witnesses and host fixtures. For the scope of the
resource checks, see [stream accounting](../../docs/runtime/outbound-stream-host-tls-accounting-plan.md).
