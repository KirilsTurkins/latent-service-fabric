# Original capability handle and copied-buffer memory

Both ordinary and pending-clock handle births now prepay the original shared row,
Arc headers, private billing owner and all resource-owned strings before copying
or allocating. Shared strong/weak storage keeps the same memory ledger charged
until physical retirement. Legacy sessions retain their existing admission path.

`Work` input copies and `OwnedCapabilityResponse` byte copies reserve their
physical Vec capacity before allocation. Reply admission includes simultaneously
live input and output. The inline affine owner zeroes and frees the backing before
its memory reservation drops, including closed-session, cross-thread and unwind
paths. These owners retain physical memory without creating another ordinary
execution-accounting owner.

## Check reservation and release

Run the [handle tests](../../crates/latent-capabilities/src/broker/tests/handle_native_memory.rs)
and [buffer tests](../../crates/latent-capabilities/src/broker/tests/buffer_native_memory.rs)
against the same checkout.

```sh
cargo --config .cargo/managed-guest.toml test --locked -p latent-capabilities --lib broker::tests::handle_native_memory::
cargo --config .cargo/managed-guest.toml test --locked -p latent-capabilities --lib broker::tests::buffer_native_memory::
```

Check refusal before allocation, the peak while input and reply overlap,
and the final charge after the last owner drops. Exercise session closure
with a retained handle. The [native ownership checks](host-codec-original-memory.md)
cover the related table and result lifetimes.
