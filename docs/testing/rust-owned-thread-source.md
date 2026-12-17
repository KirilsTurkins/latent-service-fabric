# Rust workers, timers and HTTP

Create a project with an owned-thread standard library when a dependency
needs ordinary Rust threads, blocking waits or a supported default pool.
For a direct async export without workers, see [Rust async exports](../component-development/rust-authoring.md#direct-rust-async-exports).

```sh
python3 tools/rust_capsule.py new my-service --runtime-profile rust-standard-owned-thread-v1
```

Prepare the sysroot with `tools/rust_standard_sysroot_build.py --threads`
and supply it to the offline build with `--standard-runtime`. Capture Cargo
dependencies in the usual way. For the 64-bit worker generation, build the
contracts tool and node with the same
`latent-component-threading/rust-thread-worker-u64-catalogue` feature.
Select `rust-context40-sync-cooperative-v1` on the node. Grant activation and
native thread access to the exact publication. The two-pool HTTP example
below uses a separate host profile.

## Choose a synchronization primitive

- Use `std::thread::Builder::spawn_scoped` to borrow data with an explicit
  join, or `Scope::spawn` for the scope's implicit join. A channel can deliver
  work and wake a sibling without polling. A zero-capacity channel requires
  a rendezvous.
- A dropped `JoinHandle` lets the caller proceed. The activation still owns
  the worker until its exit and cleanup. An aborting panic in a worker or
  destructor traps the guest. The selected profile cannot unwind a panic
  through `join()`.
- A `futures_executor::ThreadPool` can run accepted work while the root is
  waiting. Release the last sender if the worker waits for disconnection.
  A worker that depends on a sender held across its own join cannot finish.

The runtime supplies these operations on `wasm32-unknown-unknown` without
shared memory or the Wasm `atomics` target feature. General preemption,
Tokio and Rayon are outside this profile.

## Progress in captured libraries

The runtime checks for runnable children every 64 eligible operations.
These include guard releases, unsuccessful public mutex and read/write
lock probes, incomplete public `Once`, `OnceLock` and `LazyLock` probes,
unsuccessful join-handle completion checks and the standard spin hint.
A guard release reaches the scheduling point after updating poison state,
unlocking and waking waiters.

The [atomic polling example](../component-development/rust-authoring.md#progress-while-a-dependency-polls-an-atomic)
shows a supported leaf module. Contended integer and boolean locks can
yield after a failed exchange. Acquiring the lock exits immediately. Load
orderings stay intact. Review the derived source for both the lock attempt
and any inner loop that reads the flag before retrying.

The [compiler pass](../../tools/rust_atomic_loops.py) records the source byte
offset, atomic type, ordering and recipe digest for each insertion. Capture
retains the original source and any vendor checksum alongside the derived
input. The offline build repeats the pass and checks the resulting files
before compiling. The pass skips packages with unsafe or no-std source,
build scripts as executable inputs, and modules with guards, callbacks,
macros or other work. Each source module is limited to 64 KiB and each
dependency to 64 sites. Other loops retain their original implementation.

The owned-thread compiler also recognizes scalar reductions in captured
leaf modules. A function takes an unsigned accumulator and either a borrowed
slice of unsigned integers or a count. Each iteration copies the item and
performs up to sixteen bitwise or wrapping operations on the accumulator.
After the last assignment the same 64-turn check used by atomic waits lets
a runnable sibling proceed. Empty inputs execute no checks. Custom iterators,
mutable slices, callbacks and functions with other local state stay unchanged.

For other loops use a channel or condition variable when a worker can block
on a notification. Running out of fuel or reaching a deadline can stop a
tight loop without letting a sibling finish.

## Optional futures-timer preparation

Prepare the owned Rust standard library with `--threads --timers` for the
captured `futures-timer` backend. Use the ordinary `Delay::new`, poll, reset,
drop and await APIs. A pending delay keeps its timer and wait owners.
When testing cancellation, drop one pending delay while another stays live.
Reset and await the survivor, then invoke again to check capacity.

The builder records Cargo archive identities in `rust-timer-object-origin.json`.
The worker host checks the linked core against the archived inputs and
records the selected sources in `rust-timer-native-source.json`. Check the
[runtime jobs](../../.github/workflows/rust-thread-runtime.yml) for actual
wake, timeout and retirement behavior.

## Two default ThreadPools with WASI HTTP

The ordinary Cargo builder also supports the selected async greeting ABI with
two independent default pools and the maintained WASI HTTP adapter. Prepare
the owned thread sysroot and HTTP runtime using their existing installers, then
install the worker-capable composer alongside the adapter.

~~~sh
python3 -B tools/rust_wasi_http_worker_composer.py --runtime "$HTTP_RUNTIME"
python3 -B tools/rust_capsule.py build "$PROJECT" --offline \
  --repository "$PROJECT_REPOSITORY" --output "$OUTPUT" \
  --standard-runtime "$THREAD_SYSROOT" --http-runtime "$HTTP_RUNTIME" \
  --contracts-tool "$CONTRACTS" --packager "$PACKAGER" \
  --executable-approval "$REVIEWED_CARGO_INPUT_IDENTITY"
~~~

The source world declares the async public API, activation, native threads,
monotonic and wall clocks, and streaming HTTP. The final package records the
four interfaces retained by the composed graph. WAC 0.11.0 wires the original
application to the prepared adapter and forwarding root. The host checks both
component envelopes and recomputes the original Cargo code and data proof.

Build the node with the Cargo feature `latentd/development-rust-worker-http`
and the package tools with `latent-packaging/development-rust-worker-http`.
On Linux x86-64 select `local-experimental-v1` and the engine threading profile
`rust-context40-worker-http-v1`. The operator supplies four independent
grants and ten Native owners for this programme. The node prepays the 96 MiB
experimental verification reservation from its source cache. That admission
reservation does not measure the worst-case physical peak of the verifier.

In the [worker HTTP test](../../tools/qualify_rust_worker_http.py) one pool
waits for response headers while the other consumes a partial body, decodes
JSON and issues the next request. The peer holds the first response until
it sees the sibling's progress. Repeat with the sender released at root
return to check accepted-work drain. Without the matching grant the foreign
peer should receive no connection.

The [WASI HTTP driver](../../sdk/wasi-http-runtime/pump.rs) polls operations
asynchronously. Return `Pending` to the executor when the host is waiting.
A synchronous readiness probe can signal the driver but cannot block a
callback until the next import completes. Inspect the
[native component checks](rust-owned-thread-native-source.md) separately
when a candidate is rejected before entering application code.
