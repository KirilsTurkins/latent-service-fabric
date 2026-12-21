# Managed resource callbacks and standard facilities

The separate [joined campaign](../../.github/workflows/dotnet-resource-runtime.yml)
uses two normally captured outside managed packages. The transitive package
embeds UTF-8/NUL, binary and empty data. Two independent standard assembly
resource streams remain live across genuine incomplete `Task.Run`/`WhenAll`
callbacks, `Task.Delay` and `AsyncLocal` context capture. Those callbacks use
ordinary `Stopwatch`, UTC time, cryptographic RNG and `Console` operations.
The application installs no scheduler, context, logger or entropy replacement.

The installer prepares the pinned NativeAOT compiler and WASI adapters.
Check the input assemblies and the final compiler and linker references
for TaskWait, closed filesystem and managed entropy together. A component
built against a different CoreLib cannot stand in for the selected one.

The selected profile retains eight tasks, two executors, eight queued items,
sixteen waits, eight timers, eight results and eight native owners. Explicit
per-tenant CLOCK/WALL/RANDOM/LOG/ACTIVATION declarations and grants are required;
HTTP is absent. Noncryptographic hash-seed byte authority is retained while the
ordinary secure RNG call must catch its exact cryptographic error before the
secure `u64-value` operation is granted under the same finite entropy budget.

Eleven joined calls cover completion, cleared timers, root trap, pending
cancellation/deadline, callback error and subsequent same/foreign-tenant fresh
activations. Two missing-runtime denials and two caught secure-operation denials
are separate outcomes. The two pending calls require a fresh bounded native
observation after the original wait-for future returns `Poll::Pending`, all five live physical guest owners and a
retained provider call. Audit labels, explicit capture loss or a closed audit
read refusal never replace those positive witnesses. Every terminal call must
be known/reaped with zero active provider owners before cell reuse; final node
and zero-contact observation-peer retirement remain mandatory.

## Interpret a pending callback

The .NET timer layer calls `wait-for`. In this fixture, the host recorded
one Wait and one Timer with zero HTTP Tasks while the callback was pending.
Check positive Wait and Timer counts against the configured limits. Reject
stale, duplicate, overflowing and zero-owner records. Do not require an
HTTP Task for an operation that sends no HTTP request.

The [late callback checks](java-dotnet-late-facilities.md) separately test
completion after cancellation or disposal. To inspect worker scheduling
and context isolation, use the [.NET guest guide](../component-development/dotnet-authoring.md).
