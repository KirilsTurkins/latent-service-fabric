# Managed accepted-work closing

`dotnet-managed-accepted-work-v1` is a compiler-selected derivation for an
asynchronous component root that explicitly declares the activation runtime,
monotonic clock, wall clock and random interfaces. Other selections retain their
existing adapter worlds. This change requires a new guest compilation; an older
component or native receipt does not qualify it.

The compiler authenticates the complete original WASI CoreLib and copies its
finite registry into a private derived assembly. The derivation changes eighteen
enumerated Task, builder, queue and context producer bodies, in addition to the
five existing finite-wait bodies. It preserves the other 44,723 original method
bodies and all original assembly references. A generated receipt binds every
original producer body, the derived assembly, captured tool inputs and the actual
NativeAOT reference. The System.Net.Http derivation retains the actual discarded
`SendContent` Task; its original transport and request-future error channel stay
authoritative.

An accepted scheduled Task is registered before scheduling. The original unwrap
promise retains its completion owner; an independently scheduled inner Task keeps
its own admission even when another record aliases it. A second unwrap promise
over the same outer Task becomes distinct required work on the original owner,
not a replacement for the first promise.
The original async builder retains its actual state-machine box before registering
an await continuation. Required continuations of that flow use a bounded private
table; they do not each become a second independently scheduled native Task.
Actual queue insertion has separate admission and failure rollback. Queue removal
does not settle its still-running Task. Unobserved completed failures retain a
Result owner and the original exception object until join reports the failure.

Current [registry source](../../sdk/dotnet-guest/tools/http-errors/ManagedWorkRuntime.cs)
also fences uncertain queue insertions/acknowledgements, result conversion,
startup and owner settlement. Only an affirmatively uninserted item with
confirmed settlement can roll back; a throwing callback or ambiguous host
acknowledgement keeps its original tokens and blocks successful finalization.
Prefetched siblings, required continuation results and active Timer callbacks
retain custody until their actual owners settle. The
[timer source](../../sdk/dotnet-guest/tools/http-errors/ManagedWorkTimers.cs)
keeps provisional timer reservations through cancellation/disposal races.
These later implementation controls do not turn the original CLR-reference or
signed programme below into qualification of the current combined source.

The private owner key is added to the original immutable ExecutionContext map.
The original application AsyncLocal entries and notification arrays remain in
use. The adapter receives the current still-live Task token, so original timer
and I/O owner registration remains parent-bound during Closing. The four-function
compiler-private WIT edge is consumed during composition and cannot become a
public capability, grant or application-selected import.

Before the original canonical task return, the root closes independent admission
and joins actual accepted Tasks and required continuations through the original
dispatcher. Existing live children may create bounded descendants. Work with no
eligible original pollable, hook or queued item fails closed as unproven
quiescence. Physical I/O drain follows managed join. Only then are the root and
metadata owners settled. Dropping a Store or aborting an Exchange is not a
successful managed join.

`tools/dotnet_managed_work_controls.py` now runs seventeen actual CLR Task controls using
the production registry source with explicitly separate test dispatcher and ledger
ports. They cover native admission refusal, real unwrap-inner completion, queue
rollback, continuation failure before acceptance, queue removal, required async
work, live descendants during Closing, independent-work refusal, original fault
identity, observed faults, bounded metadata and opaque or pre-install work.
These controls do not qualify the production WASI dispatcher, context lowering or
native ledger. The separate metadata derivation and genuine wit-bindgen C#
compilation controls also do not execute a guest.

The owning signed mixed-content campaign preserves its twenty result oracles,
ten independent-tenant outcomes and original resource ceilings. Its revised
positive accepted-child premise requires an actual Closing observation while the
body remains pending. The child sends a checkpoint, receives the controller's
released 4,109-byte body and awaits a `finally` checkpoint before root success.
The peer must record pending body, child checkpoint, gate release, completed body
and finally checkpoint in that order. This adds two charged contacts: 26 mixed
contacts and 8 tenant contacts. The original two simultaneous requests, eight
outbound requests per invocation, fuel, memory and deadlines remain unchanged.

The original `9af3b431816650679c85f3da6ee4f5ad28a8473e` run and its `fc20` node-only
continuation remain failures. Their request-limit and accepted-child traps do not
become passing evidence from this source change. The initial managed `5da` attempt
also remains failed at its unchanged mode 8 oracle. After the source-bound failed
request abort-cleanup repair, the [owning actual evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-http-mixed-signed-2026-10-21.json)
at source `bac0d48fb447e1e021624b44712c3bd405542f02`, run `39560991123`,
job `119091932506`, passes every original 20 mixed and 10 independent-tenant case.
It includes actual mode 8 typed failure and mode 11 Closing/child/body/finally
completion, 34 authorized contacts, 30 complete owner retirements and two clean,
reaped nodes. The native products retain their original `6fd19eab` attribution.
No post-retired Store callback, unrestricted managed thread, guest timer/queue
exhaustion or whole Task-runtime qualification is claimed here.


Queue removal and enqueue-failure rollback now retain the exact managed queue
record until the original owner-settlement call returns successfully. A typed
host settlement error occurs before native token removal and is propagated
unchanged by the private bridge. A terminal trap can instead occur after a
successful native settlement; retained managed state is then uncertain and
must not authorize retry, callback replay, refund or successful root cleanup.
This ordering change adds no retry loop or owner allowance.

Two added source controls reject the original early-erasure implementation at
`managed-work-control-queue-token-lost`. The corrected source retains the same
queued token and original Task owner after the modeled typed refusal, performs
one settlement attempt and zero control dispatches, and refuses both managed
join and finalization. The fifteen original controls remain present and pass.
The read-only queued-token observer exists only in the host test port, never
in the production copied CoreLib.

The [bounded CLR reference](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-queued-owner-ack-reference-2026-10-24.json)
uses the existing SDK10.0.303 installation, changing only the staged test copy's
global.json SDK value; the normal repository and maintained driver remain
pinned to10.0.100. All seventeen current controls pass and both original-source
counterfactual cases fail causally within the existing300-second aggregate and
120-second command bounds. It uses explicit native-ledger, dispatcher and
context ports, not the real WASI/CoreLib producer. No new NativeAOT component,
pinned-driver qualification, signed execution, full cost or whole #746
acceptance is inferred; historical signed receipts keep their original source.
