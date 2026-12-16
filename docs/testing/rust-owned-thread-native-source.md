# Verify a Rust worker component

Use this check when a build with
[`rust-standard-owned-thread-v1`](rust-owned-thread-source.md) is rejected
during native preparation. The compiler profile, runtime selection and
operator grants are separate inputs.

## Match the build to the host

- Use the captured Rust sysroot, compiler and Cargo graph for the exact
  application. Review the original and derived inputs when a dependency
  includes a [polling loop](../component-development/rust-authoring.md#progress-while-a-dependency-polls-an-atomic).
- Build the contracts tool and node with matching worker catalogues. The
  64-bit generation uses the `rust-thread-worker-u64-catalogue` feature of
  `latent-component-threading`.
- For ordinary cooperative workers, select
  `rust-context40-sync-cooperative-v1`. Grant the publication the activation
  and native-thread capabilities it requests. The
  [worker HTTP profile](rust-owned-thread-source.md#two-default-threadpools-with-wasi-http)
  has separate feature flags, routing and memory requirements.

## Locate a refusal

The [component verifier](../../crates/latent-component-threading/src/rust_component.rs)
checks the expected encoder envelope, main core, private dispatch, public
WIT wrapper and native admission binding. The worker code, destructor
routing and the disjoint root and system stacks must agree with the
compiler's selected inputs. Rebuild stale inputs together. A proof for a C
component or a different Rust worker generation cannot authenticate this one.

The engine reserves 48 MiB for ordinary Rust verification before recomputing
the component. This is separate from application memory. A successful
preparation caches an immutable proof for the matching runtime fingerprint.
Check [engine configuration](../runtime/wasmtime.md) before adjusting a
guest's heap or task limits for a preparation failure.

## Check actual execution

Run the [worker and timer cases](../../.github/workflows/rust-thread-runtime.yml)
with the prepared component. Compare a cold call, a warm call and a call
that creates no worker. Check entry, child completion, join or detach,
destructors and result consumption. When a worker panics, check the guest
trap and repeat on the original and a different tenant after cleanup.

A task can release its logical owner while the backing allocation is
still live. Charge the allocation through its destructor and deallocation.
The Wait registry uses 32 fixed slots in the component's linear memory.
It reserves a slot before admitting a wait or timer and removes the node
before settlement. The slot cannot be reused while registered. The node's
configured owner limits still apply even when a slot is free.
