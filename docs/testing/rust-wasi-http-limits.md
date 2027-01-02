# Rust ordinary HTTP individual limits

The [signed limit checks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39682987900)
run Waki and Golem over the explicit async WASI HTTP 0.2.12 profile.
Change one limit at a time, keep the same component, and require a successful
fresh call on the same cell after each failure.

| Selection | Actual result | Matched fresh call |
| --- | --- | --- |
| 8 tasks, 8 timers, 16 MiB | Both clients parsed JSON. Golem waited on a timer before the peer released the response. | Both baseline calls succeeded. |
| 1 task | Waki held one response with five live physical owners. Attempting another exchange returned `InternalError(Some("latent-runtime-resource-exhausted"))`. | Golem parsed JSON. |
| 1 timer | One timer was pending on the held response. After release the second charged outbound start trapped as unreachable. | Waki parsed JSON. |
| 3 MiB requested | Memory exhaustion before provider or peer contact. Fuel remained available. | Golem parsed JSON with 16 MiB and the same operator limits. |

The timer test isolates the effect of the limit without identifying the
trapping instruction. For the task case, inspect `Exchange::admit` together
with the first response's live owners to identify which charge failed.

The memory result also depends on source and the exact whole component digest.
Its runtime, application and forwarding-root main cores are all instantiated,
with independent memories of 17, 19 and 17 pages. Their minimum aggregate linear
memory is 3,473,408 bytes, exceeding the 3,145,728-byte request by 327,680 bytes
before other allocations. This figure counts the minimum linear memories.
It cannot predict process RSS. On the tested build, public `details` was
empty. Match the component digest, request and fresh call before
attributing an error to that memory limit.

The nine attempts on four nodes produced 17 retirement observations.
All five execution owners and all 18 active provider counters returned to
zero. Each peer closed and all four nodes shut down cleanly.

## Choose a concurrency check

The [ordinary client suite](rust-wasi-http-runtime.md#verify-an-installed-build)
covers pending I/O, cancellation, partial bodies, early drop, grants, redirects
and uncertain POST delivery. A guest dropping a response still needs the
provider to finish physical cleanup.

For worker progress, use the [two-pool application](rust-owned-thread-source.md#two-default-threadpools-with-wasi-http).
The [signed worker check](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/50094659711)
holds a response while a sibling makes progress. Check the
[cancellation, deadline and stop cases](sdk-http-qualification.md#reading-the-rust-worker-results)
under the selected worker limits. The [fixed-image diagnostic](rust-combined-http-diagnostic.md)
uses a separate component and owner budget.
