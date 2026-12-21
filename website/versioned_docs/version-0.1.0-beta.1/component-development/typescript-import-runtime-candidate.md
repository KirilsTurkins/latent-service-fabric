# TypeScript asynchronous imports

`spidermonkey-activation-promises-clocks-imports-v1` is an opt-in runtime. Its project, captured npm selection, exact engine input and exact
source-built compiler splicer must agree. The ordinary synchronous selection
remains the default.

The runtime links SDK-owned Promise jobs, timer globals, Abort/Event
ownership and separately scoped clock globals before application modules.
Its compiler retains actual asynchronous WIT imports, returns real native
Promises and drives timer/import readiness through one activation-local set.
Typed result lifting finishes before canonical subtask drop and physical
result/capture retirement. Asynchronous cancellation retains the original
handle, stable buffers and owners while the host reports `BLOCKED`.

The engine requests the existing activation interface and both clock
interfaces. Recognition, compiler selection and reading a clock grant no
authority: each interface still needs ordinary installation, policy and grants.
Unsupported runtime modules, addons, process APIs and dynamic loading retain
concrete diagnostics.

## Building the runtime

The maintained `tools/build_typescript_source_splicer.py` builder captures the
original ComponentizeJS archive, verifies the selected derivation preimages,
and uses its original locked Cargo workspace and upstream JCO componentization
and transpilation commands. Supply the unchanged compiler namespace produced
by `typescript_capsule.py install-tools` with `--tools`, and a fresh independent
directory with `--output`. It rechecks the original public WIT, Cargo lock,
derived sources and every captured compiler file after the build. The resulting
`splicer-input.json` binds the generated JavaScript and Wasm to their build
receipts. Treat the splicer as a compiler input. Use a separate signed
guest check for the operations your application exercises.

The native engine builder accepts this completed build explicitly through
`--source-splicer-build`. It verifies the input and source/build/transpilation
receipts before and after compilation and binds `compilerSplicerInputDigest` in
the import engine envelope. This selection adds only the two internal import
bridge sources. The original native TextCodec definitions remain selected by
upstream CMake, with their source preimages and generated installation order
checked. Rebuild the clock engine and the import engine after changing
the derivation.

The pinned SpiderMonkey build exports `ActivationPromiseHooks.h` through
`js/src/moz.build`. The builder authenticates the descriptor and Promise
sources before changing either. An unexpected descriptor fails the build.

Contributor toolkit assembly can explicitly capture a `runtime-bundle.json`
with the named profile, exact engine and source-built splicer inputs, and
original notices. `build_dev_guest_tools.py --typescript-runtime-inputs`
includes these bytes in the existing authenticated managed-tool inventory.
The maintained recipe selects that bundle automatically for a project with
the same explicit profile. Missing inputs, profile disagreement and changed
bytes fail before application compilation. The bundle continues to record
unknown qualification and does not advertise a supported release.

## Completion and cancellation

Before dispatching a selected async import, the runtime reserves one shared
readiness set against the original Native-owner limit if none exists. This
also applies when the host returns immediately, so a tight Native budget can
refuse the call before dispatch. The set may be reused and stays charged until
the pump can retire it with no timer records or joined subtasks. Ordinary
synchronous calls outside this bridge do not create the set.

SpiderMonkey reserves one native owner per Promise resolving function in
addition to the Promise itself. Either function can outlive the Promise.
Each owner remains charged until collection and acknowledgment. Allow for
two extra slots per resolving pair. A resolver retained in the compiler
snapshot fails the capture check.

Timer results that have already been observed ready retain their observation
order until callback dispatch or clear. An immediately rearmed interval joins
the end of that bounded order, and an observed unexpected cancellation fences
further callbacks. The ordering links are part of the existing admitted timer
records and do not introduce another owner or allocation. The shared timer
contract does not return absolute deadlines or an expiry sequence, so this does
not establish ordering between host completions that have not yet been
delivered to the guest.

The runtime distinguishes canonical result ownership from subtask
retirement. Cancelling before typed lifting retains an actual returned outcome
until a compiler-generated walk drops its imported `own<resource>` handles
through their original canonical resource-drop imports. The walk follows only
active variants and checked list element ranges. It does not free string or
list backing allocations and makes no transitive heap-release claim. A terminal
cancellation with no returned outcome never reads the result buffer.

Normal typed returns and intentional WIT error returns transfer ownership only
after their complete value or error object has been constructed. An unexpected
partial lift outside the compiler-selected static OWN path, unsupported disposal
mapping or failed/partial destructor leaves the record quarantined with its
original owners. Cleanup cannot replay uncertain drops. Destruction of a
canonical resource alone cannot establish completion of a physical close.
For a socket, wait for the [connection lifecycle](typescript-node-net.md#close-and-release-resources).

If a private carrier has resolved before cancellation retires its record, its
queued typed lift rejects with the original cancellation string. Private
duplicate lifts of any already retired identity also reject with that string;
they return no value and perform no drop or acknowledgement. Zero and future
identities retain the internal invalid-record diagnostic.

## Network access

Choose the [Fetch interface](typescript-fetch-profiles.md) for HTTP requests.
The [Node socket subset](typescript-node-net.md) requires its own network
imports and grants. Selecting this runtime alone enables neither transport.
