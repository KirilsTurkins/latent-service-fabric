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
`splicer-input.json` binds the generated JS/Wasm bytes and successful command
receipts. The independent 20-minute source-splicer CI job executes this build;
its products remain compiler inputs until the signed runtime matrix passes.
The native engine builder accepts this completed build explicitly through
`--source-splicer-build`. It verifies the input and source/build/transpilation
receipts before and after compilation and binds `compilerSplicerInputDigest` in
the import engine envelope. This selection adds only the two internal import
bridge sources. The original native TextCodec definitions remain selected by
upstream CMake, with their source preimages and generated installation order
checked. The existing clock-engine build still runs before this additional
import-engine build; source compiler completion is a strict prerequisite.

The pinned SpiderMonkey derivation exports `ActivationPromiseHooks.h` through
its normal `js/src/moz.build` header list. The exact upstream build descriptor
is authenticated alongside the Promise implementation and object declaration;
an unreviewed descriptor fails before patching. A source rebuild needs this
export so the generated public include tree contains the native hook ABI.
Regenerate source-bound engine inputs after changing the derivation. The
[header export control](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-promise-header-export-2026-10-16.json)
confirms normal header generation and the changed-source rejection; it does
not establish a complete engine build or runtime qualification.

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
synchronous calls that do not use this bridge do not create the set. This
source behavior does not establish signed-runtime qualification.

When SpiderMonkey creates an explicit Promise resolving-function pair, the
candidate now reserves one original Native owner for each function before its
allocation. The Promise keeps its separate owner. After settlement, either
function can remain reachable without the Promise, so each function's owner
remains charged until its own collection and retirement acknowledgement.
The pair can require two additional Native slots and refuse earlier under an
unchanged limit; no grant is increased. A resolver retained in the compiler
snapshot is refused at the existing capture fence. This is source and
reference-engine evidence, not current signed-component qualification.

Timer results that have already been observed ready retain their observation
order until callback dispatch or clear. An immediately rearmed interval joins
the end of that bounded order, and an observed unexpected cancellation fences
further callbacks. The ordering links are part of the existing admitted timer
records and do not introduce another owner or allocation. The shared timer
contract does not return absolute deadlines or an expiry sequence, so this does
not establish ordering between host completions that have not yet been
delivered to the guest. Source controls and a Node reference are not current
signed-guest qualification.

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
original owners; cleanup cannot replay drops or report a refund. The native prerequisite campaign and the finite canonical
OWN-result campaign below have now executed this path. Canonical resource
destruction alone does not certify physical provider close, native quota reuse,
production support or completion of the SDK ticket.

If a private carrier has resolved before cancellation retires its record, its
queued typed lift rejects with the original cancellation string. Private
duplicate lifts of any already retired identity also reject with that string;
they return no value and perform no drop or acknowledgement. Zero and future
identities retain the internal invalid-record diagnostic.

## Network access

Choose the [Fetch interface](typescript-fetch-profiles.md) for HTTP requests.
The [Node socket subset](typescript-node-net.md) requires its own network
imports and grants. Selecting this runtime alone enables neither transport.
