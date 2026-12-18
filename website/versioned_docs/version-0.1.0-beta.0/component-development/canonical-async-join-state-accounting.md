# Canonical async JoinState backing

During a canonical asynchronous call, Wasmtime accounts for the shared
`JoinState` cell before publishing either of its two private owners.
The charge lasts through the final reference and destruction of the
state and wakers.
## Ownership and compatibility

The selected cell reserves its complete checked Arc header, payload and alignment
through the `NativeMemory` factory before Arc allocation. The compiled
layout determines the charge. Host callback boxes and their metadata
owners are accounted for separately.

Both private strong wrappers use Arc::into_inner. Under the pinned Rust 1.97.1
implementation, the last winner obtains the payload after the shared backing and
implicit weak header are deallocated. It then destroys state and wakers before
refunding the original allocation owner. A state-destructor unwind retains the
uncertain charge. No Weak/raw/public Arc alias or factory lifetime cycle is added.

The implementation controls exercise normal completion, cancellation, both final
owner orders, concurrent final drops, confirmation unwind and a waker-destructor
unwind. The real NativeMemoryBinding subcase retires its separately admitted
factory/header owner while the cell remains charged through its final alias.
Use the [canonical control](../../crates/latent-wasmtime/src/host/join_state_tests.rs)
for the activation ledger. Its `canonical_join_state_first_poll_refusal_and_same_budget_fresh_store`
test requires the paired compiled layout. Ordinary test discovery can
list it as ignored, so check that it actually ran before interpreting
a result.

`NativeMemory=None` retains its `Arc<TryMutex<JoinState>>` backing.
The private handle enum can enlarge inline handle or future metadata.
Concrete future-box admission charges its actual layout.

## Refusal and reuse

The native control compiles its tiny source-owned component with maintained
wasm-encoder/wasmparser, creates the Store/instance and resolves the typed export
before arming contention. Its closed scalar callback path makes the existing
paid HostFuture box request first and the JoinState request second, before
the application closure or its future is polled. The control reserves the
remaining original memory and requires that second admission to fail with the
original typed ResourceExhausted/memory-bytes cause. The exact request order,
compiled layout and unentered closure together identify the cell.

The failed Store is physically destroyed before contention is released. The
control asserts zero original host memory/outstanding reservations, then creates
a fresh Store using the same `ActivationBudget` and remaining CPU
allowance. Its asynchronous callback must return 42 and teardown
must return the original reservations to zero.

The selected test uses one billion fuel, 64 MiB and a 120-second limit.
Its assertions cover the admitted cell. Measure scheduler allocations,
opaque host futures, engine caches, RSS and networking separately.
