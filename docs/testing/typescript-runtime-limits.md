# TypeScript resource boundaries

The [TypeScript guest workflow](../../.github/workflows/typescript-guest.yml)
runs the [signed scheduler checks](../../tools/qualify_typescript_scheduler.py)
with the prepared native tools, engine and source splicer. It compiles separate
components for root lifetime and resource limits. The limits component uses
activation-owned stack accounting.

The fixture uses ordinary `Promise`, `.then`, `setTimeout`, `clearTimeout` and
`Uint8Array`. It calls no application task broker or HTTP API. Every profile runs
a positive bootstrap, its selected boundary and a fresh invocation, requiring
known outcomes, reaped caller processes, physical owner retirement and clean
node shutdown. A real peer must observe no contacts or mutations.

| Selected boundary | Tasks | Queued work | Native owners | Expected refusal |
| --- | --- | --- | --- | --- |
| Pending reactions: task | 16 | 64 | 256 | Exact task registration resource exhaustion |
| Pending reactions: queue | 64 | 16 | 256 | Exact queued-work registration resource exhaustion |
| Reachable promises: native | 64 | 64 | 64 | Exact Promise native registration resource exhaustion |
| Long timers | 64 | 64 | 256 | Exact timer-start resource exhaustion after eight admissions |
| Linear memory | 64 | 64 | 256 | Known resource exhaustion or guest trap after measured growth |

Each profile permits two executors and eight waits, timers and results each.
These are test budgets. Held Promise graphs stay reachable during admission.
The native garbage collector retires unreachable graphs. All
accepted timers are cleared. The timer callback must never fire.

The memory case narrows the caller budget to 64 MiB beneath the original
128 MiB node ceiling. Its bootstrap and fresh call use that same narrowed
budget. It retains touched 4 MiB arrays, requires at least 32 MiB growth above
bootstrap and rejects fuel exhaustion, deadlines, unknown outcomes or peaks
above the caller limit. It does not catch allocation failure as success.

The Fetch imports require a bounded HTTP grant even for the zero-contact
fixture. The peer must still observe no requests.

## Retire tracking records

Tracking allocations retire before their exact broker acknowledgements.
Promise and reaction tables detach and destroy each nonphysical record first.
The job queue also destroys its rooted callable and tracking allocation after
the actual frame returns, or before acknowledging queued cancellation. A fixed
slot preserves each outstanding owner and its acknowledged flags if settlement
fails. Retrying cleanup needs no new allocation and does not replay the frame
or refund an owner twice. GC callbacks still make no host calls.

The [retirement tests](../../tools/tests/test_typescript_record_retirement.py)
compile the C++ classes with JavaScript lifetime doubles. They check when
allocations and callable roots are released, how partial acknowledgements
are handled and whether callbacks run only once. Use the signed scheduler
checks for engine behavior and garbage collection.
