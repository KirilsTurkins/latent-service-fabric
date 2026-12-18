# Verify accepted work at .NET root return

The compiler selects `dotnet-managed-accepted-work-v1` for an async root
with the activation, monotonic clock, wall clock and random interfaces.
Rebuild the guest when changing this selection. The
[application guide](../component-development/dotnet-task-runtime.md) covers
declarations, deployment and the root-return test.

## Track the original owners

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

## Check the failure paths

- Queue a task that starts a second task and unwrap the result twice.
  Observe the independently scheduled inner task and both unwrap results.
  Losing one alias must not retire another.
- Let a callback queue work before its root returns. Hold the callback at
  a timer or provider read and verify that the invocation stays live.
  Release the wait and check the result, context and physical cleanup.
- Refuse capacity and exercise a callback fault. Only a confirmed failed
  insertion may return the reservation immediately. A fault that no caller
  observed still needs to reach the join.
- Cancel with outstanding I/O. Inspect managed callbacks and physical I/O
  separately before accepting shutdown. Invoke again to check that the next
  tenant receives a fresh Store.

Use [managed work controls](../../tools/dotnet_managed_work_controls.py) to
isolate the registry and the [.NET workflow](../../.github/workflows/dotnet-guest.yml)
for the signed NativeAOT paths.
