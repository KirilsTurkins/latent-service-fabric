# C# stackful canonical async exports

The `dotnet-native-aot-stackful-async-exports-v1` compiler bridge keeps the
ordinary synchronous C# implementation interface while giving declared
WIT `async` exports a canonical async lift. A potentially blocking operation
must also have the correct calling convention at the adapter and import
boundaries. Restoring WIT metadata alone cannot make a synchronous lift
suspend.

For application examples use the [managed task guide](../component-development/dotnet-task-runtime.md)
or [published HTTP clients](dotnet-published-http.md).

## Inspect the generated call

The compiler now generates the original stackful bindings and a second export
projection with wit-bindgen 0.62.0. Imported implementation kinds remain
synchronous, including imports whose indirect parameters the pinned C# async
generator cannot implement. The complete reparsed projection must equal the
expected graph. Selected export interop classes are replaced; public
C# interfaces and ordinary application methods remain the original baseline.
The bridge retains the pinned argument/result marshalling, executes the actual
application method, calls canonical `task.return`, then releases result pins.
It retains the original raw core parameters and moves the generator's argument
lifting into the synchronous helper. This also handles the pinned generator's
malformed async record-parameter declarations without inventing a C# type mapping.
The original completion tail must match exactly, and generated calls must have
balanced parentheses with no injected statements or comments.
It creates no completed Task, application executor or new invocation budget.
An unexpected stackless callback traps instead of inventing completion.

The admitted runtime/HTTP adapters select async canonical lifts for their
potentially blocking WASI poll, pollable block and HTTP stream read/flush
implementations. These four private function types are projected on both the
raw NativeAOT import and matching adapter export. Closed stream implementations
still return immediately using their synchronous calling convention. The
helper and adapter sources are captured SDK/recipe inputs, and the actual
isolated NativeAOT binding invocation uses the captured neighboring helper
without resolving application modules through Python's import path.

The private async drain drops retained futures under the task that owns
them. The destructor runs the canonical terminal cancellation protocol
before releasing the quota slot. The queue holds up to 32 entries. A
pending cancellation retains its owner. Inspect [managed closing](../testing/dotnet-managed-closing.md)
to check sibling tasks separately.

## Joined Task waits

For an infinite, noncancellable join, the `dotnet-stackful-task-wait-v1`
derivation runs the original WASI queue and event loop until the requested
Task completes. The helper restores the previous main task in a `finally`
block and bounds nesting at 32. The original awaiter propagates faults
and cancellation.

The dispatcher can clear execution and synchronization context fields.
CoreLib enters it through `ExecutionContext.RunInternal` so the caller
recovers its original context, culture, suppressed flow and `AsyncLocal`
notifications on return or exception. For timeouts or a cancellable token,
check the [additional managed wait selection](../testing/dotnet-finite-task-waits.md).

## Synchronous WASI response reads

The `dotnet-wasi-sync-response-read-v1` selection lets ordinary code use
`stream.CopyTo(body)` on a supported response stream.

On the exact SHA-256-bound WASI `System.Net.Http` input, the captured tool
replaces only `WasiInputStream.Read(byte[], int, int)` in addition to the
existing finite error conversion. It validates buffers through the original
`Stream.ValidateBufferArguments`, checks disposal, and returns zero for an
empty read without acquiring a pollable. Nonempty reads invoke the original
`ReadAsync` and join its actual task through the separately derived CoreLib
`TaskAwaiter` path. The asynchronous implementation and other stream methods
remain unchanged; no host imports, library routing, handler injection, arbitrary
error disclosure or additional capability grants are introduced.

Selection requires an already prepared, immutable task-wait port from the same
source capture. Final qualification binds both derived assemblies to the same
NativeAOT response file; missing, original, duplicate or foreign CoreLib
references fail closed. The HTTP receipt retains the joined CoreLib digest.

## Response body errors retain their native error owner

The `dotnet-wasi-response-read-errors-v1` selection authenticates the
original asynchronous reader before adding the error conversion.

Only a well-formed `last-operation-failed` releases its owned WASI error resource
and becomes an `IOException` with a fixed, payload-free message. The original
closed-stream EOF path, cancellation, polling, partial reads and async task
completion remain in the original method. Unknown tags or malformed payloads
fall through to its original rethrow. Releasing an error handle neither disposes
the response body nor refunds or cancels an outstanding physical HTTP operation.
A drop failure is not reported as successful cleanup.

For synchronous request dispatch see [HTTP Send](dotnet-wasi-synchronous-send.md).
