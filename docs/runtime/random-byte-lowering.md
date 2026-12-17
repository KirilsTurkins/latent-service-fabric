# Random byte result retirement

The existing `system-random-v1` provider and `bytes` operation keep their explicit
RANDOM authority, cumulative byte allowance and sixteen live-call ceiling.
The host now owns each byte result in a concrete canonical-return wrapper.
The actual native byte allocation and original affine provider call survive
both generated lowering paths, guest realloc, destination checks and failure
unwind. The host buffer is wiped and freed before its original call charge
returns. Successfully copied guest bytes remain charged as guest memory.

The implementation delegates to the generated ABI in the [pinned Wasmtime build](wasmtime.md).
`StaticHostFn::lower_result` owns the return value by value; generated list
lowering reallocates guest memory and copies the source before returning.
The private fixed-scalar completion trait remains closed. Other strings,
resources, retained list bindings and detached work keep their existing owners.

## Check capacity and cleanup

Run 33 sequential copies in each of two fresh invocations. Completed copies
must free simultaneous call capacity while still counting against the
cumulative byte budget. Then hold 16 native results live and check that
the seventeenth request fails before the provider generates bytes.

The [native controls](../../crates/latent-wasmtime/tests/random.rs) also
exercise destination rejection, trapping guest reallocation, provider
failure, cancellation and reuse. To test a captured library, run the signed
guest workload with its own entropy grant and budget.
