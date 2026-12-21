# Prepare a C guest with cooperative threads

Choose a threading profile when the application or a captured dependency
uses supported pthread or C11 operations. From a source checkout, create a
greeting project with the thread runtime and the async public contract.

```sh
python3 tools/c_capsule.py new ./c-workers --template greeting \
  --threading-profile c-context144-sync-cooperative-v1
```

The [C builder](../../tools/c_guest/threading.py) captures the runtime sources,
WIT imports, linked libc, stack layout and binding lock. Use source dependencies.
The cooperative profiles cannot accept opaque static archives. Without a
threading selection, the generator creates the single-threaded project.

| Project `threadingProfile` | Select when | Node `engine.threadingProfile` |
| --- | --- | --- |
| `c-context144-sync-cooperative-v1` | Waiting, joins and standard synchronization provide progress | `c-context144-sync-cooperative-v1` |
| `c-context144-sync-cooperative-source-checkpoints-v1` | Captured application or dependency code also needs compiler checkpoints in CPU work | `c-context144-sync-cooperative-v1` |
| `c-context144-sync-cooperative-large-library-v1` | The verified library exceeds the ordinary graph limits | `c-context144-sync-cooperative-large-library-v1` on a feature-enabled development node |

The source-checkpoint profile uses the ordinary binding contract. The large
library selection changes the verifier budget. They are separate selections.

## Explicit public async effect

The selected C cooperative profile requires an explicitly declared public
`greet: async func(name: string) -> result<string, string>` contract. The
application implementation remains ordinary synchronous C. The pinned generator
receives `--async=-all`: this keeps its synchronous Core ABI and the original
C implementation signature while preserving the explicitly async WIT type in
component metadata. The compiler records both choices in the binding lock.
The native closed graph requires that async public type and still refuses
canonical `async` and callback ABI options. A synchronous selected WIT entry is
refused; no public contract is silently converted. The default C profile does
not receive this generator option.

## Configure the node

Enable `providers.activationRuntime.nativeThreads` and select the engine
profile from the table. Bind and grant both `latent:runtime/activation@0.1.0`
and `latent:runtime-native/threads@0.1.0` for the publication. The native
start provider uses the same activation broker, identity and limits.
Choose [clock facilities](../component-development/c-standard-facilities.md)
for timed operations. Enable TCP separately for an outbound client.

C threading implies activation-owned stacks. On a root-only application,
`engine.activationStackAccounting: "activation-owned-v1"` selects accounting
for the root stack without enabling native threads. Neither setting expands
the original activation budget.

## Mutex polling in a dependency

The cooperative C profile offers runnable siblings a turn after every 64 completed public mutex releases while children are live. This applies to `pthread_mutex_unlock` and `mtx_unlock`. The runtime completes its release fence, ownership transfer and waiter notification first. A recursive decrement, a failed unlock and the internal condition-wait release do not advance the count. Applications that create no worker use the original mutex fast path without a scheduler call.

A loop can also poll a busy pthread mutex, C11 mutex, pthread read/write lock or empty semaphore. After 64 unsuccessful public probes, a runnable sibling can take a turn. Each call returns its original busy result even if the sibling has since released the object. This path registers no wait or timer. Private libc lock operations and internal admission retries keep their existing behavior.

For a CPU loop that does not reach these operations, the isolated
source-checkpoint build instruments application and captured dependency
objects with Clang's edge callbacks. The [runtime hook](../../sdk/c-guest/runtime/synchronization.c)
checks every 256 callbacks for a running context and live children before
yielding. The hook restores `errno` on return. The compiler excludes generated
bindings, libc and the SDK runtime so their internal state updates cannot
reenter the hook. Do not define `LSF_C_SOURCE_CHECKPOINTS` in the application.
The compiler owns that definition. See [context lifetime](c-runtime-context.md)
for suspension, join and cancellation.

## Prepaid verification work

The final component has one top-level `latent-c-original-core-v1` custom
section. Its closed versioned envelope contains the original linked core and
the public export identity, at most 1 MiB together. Duplicates, unknown versions,
trailing bytes, invalid names and non-core preimages are refused. Nested
sections are not selected. The complete component still has the existing
8 MiB verifier bound. All bytes, including this original preimage, follow the
ordinary component digest, package signature, AOT input and cache identity.
There is no asset reader or out-of-band original-core channel.

Ordinary verification reserves 48 MiB before recomputing the original core
and routing graph. Sixteen 2 MiB image allowances cover the encoder and
snapshots, with 8 MiB each for graph construction and the scalar validator.
Final graph checks reuse the allowance after derivation intermediates drop.
The reservation is separate from the component bytes, compiler inputs and
the application's execution memory.

Every JIT, native load and compiler-worker route checks the original graph.
The prepared descriptor and proof must match the selected threading profile
and entire component digest. Do not reuse a Rust proof, an ordinary C proof
for a large library or a proof for another component.

## Development verification for larger C libraries

The optional `development-c-library-verification` build supports the operator
selection `c-context144-sync-cooperative-large-library-v1` under local
experimental isolation. A C project can request that profile through
`--threading-profile`. Both ends use the same 144-byte context ABI,
original-core envelope and socket grants. The node records the selection in
the engine and prepared descriptor. A cached proof must match that selection
and the complete component digest.

The selected preparer reserves 96 MiB of verification work in addition to
component storage before reading the proof. Sixteen 4 MiB image allowances
cover the intermediate encodings. The graph and scalar validator each receive
a 16 MiB allowance. An original core can contain 2,048 functions, 8,192
locals and 294,912 operators. The derived core has 24 additional function
slots. Across the entire core, element groups can use a total of 64 function
indices beyond the ordinary per-group limit of 256. Each function above
the standard count has 80 prepaid graph slots.
An individual body still has an 8,192-operator limit, and the graph scanner
still allows at most 65,536 actual direct edges. The original source envelope
is capped at 1 MiB. The signed two-entry libcurl fixture explicitly sets
`cache.sourceBytes` to 112 MiB for one verification and two maximum-size
components. AOT installations must independently fund the compiler input
reservation. Smaller components can use the ordinary verification budget above.
