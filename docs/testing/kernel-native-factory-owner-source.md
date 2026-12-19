# Native factory descriptor and constructor route

This source joins the existing paid constructor to a real protected descriptor.
Normal installation remains Unsupported and the production socket consumer is
NULL. The committed constructor qualification predicate returns zero. An
isolated VM programme may record the exact single-body zero-to-one projection;
there is no runtime, environment, operator or guest enable switch.

The qualification startup reserves the original node 1 MiB allowance, one
existing typed provider client and one maintenance connection before opening
`/dev/lsf-stream-factory`. The original maintenance deadline bounds worker
admission and the response waiter. The admitted blocking job retains its actual
owners if that waiter disappears. Failed/late opens and protocol errors close
their descriptor on that physical job and quarantine the original backing and
connection. Ready-owner Drop submits close to the same finite cleanup table.
Failed cleanup admission keeps the descriptor open in original quarantine.
Successful close also retains backing: close is not physical final-free.

Wire v2 uses explicit little-endian scalars, without pointers or free tickets:

| Frame | Fixed fields |
| --- | --- |
| Request, 24 bytes | magic `0x4c534646`, version `2`, operation u32, reserved zero u32, absolute CLOCK_MONOTONIC expiry u64 ns |
| Status, 24 bytes | magic, version, state u32, positive errno u32, original expiry u64 |
| Diagnostic, 104 bytes | status followed by ten original u64 observations described below |

Operations are BEGIN=1, WAIT=2 and CLOSE_REQUEST=3. States are fresh=0,
pending=1, ready=2, quarantined=3 and closed=4. The first BEGIN fixes one expiry
and rejects more than the existing 120-second maintenance ceiling before child
birth. Repeated BEGIN, widened expiry and concurrent constructor operations
refuse. Pending and busy are published before releasing the factory mutex for
the real constructor/wait. WAIT cannot grant late readiness. CLOSE_REQUEST is
allowed after expiry and requests the same actual destroy route while retaining
the descriptor for observation. CLOSED is an admission state.

The diagnostic snapshots the original ledger under its pool lock. Its ten u64
fields are lifecycle, final phase, request users, task claimed, Control readers,
Control retiring, live records, queued records, request returned and flags.
Flags are stopped=1, pool poisoned=2, uncertain=4 and context poisoned=8.
The positive terminal fields are `8,5,0,2,0,1,2,0,1,1`: the original Root
and backing view remain live while the private Task, request, Control and
their children have returned. The isolated VM observation below measured this
exact state. It gives no permission to refund the Root.

Only actual kthreadd dispatch of an authenticated original request with the
immutable physical-provider role reaches the full creator. Ordinary and legacy
requests preserve their original paths. Version 1 socket operations require
real readiness and still have no selected production consumer.

Run the source checks before booting the isolated image. Capture the
kernel and derived file identities for the selected checkout. Check the
descriptor path and the actual constructor path independently.

These controls cover real ordinary Linux descriptor ownership, quota refusal,
failed open, post-open failure, timeout, abandoned waiters, close, cleanup
capacity refusal and constructor/cleanup panic. This programme does not execute
the custom kernel or its constructor; its opened files are ordinary Linux test
descriptors. It does not supply link/boot or actual constructor/child-retirement
evidence; the separate isolated VM observation below supplies that evidence.
Cancellation, complete bootstrap geometry, Root final-free, deadline execution
bounds and production enablement still require separate qualification.

## Actual isolated constructor and child retirement

Boot the maintained kernel and exercise the real descriptor and constructor.
Check the observed order against the original serial output.

Require a published worker at READY. After WAIT and CLOSE, verify
Task-returned lifecycle 8 and final phase 5. There must be no request
users, Control readers or queued records. Check Task claimed 2, request
returned 1, two live Root/backing records and only the stopped flag set.
Retain the association reference through stop and consume it once before
physical worker return.

The normal constructor predicate remains zero; only the isolated image uses
the recorded single-body candidate projection. Production sockets remain
disabled. The bank is 512 KiB with the original 192 KiB infrastructure ceiling;
the stack uses four physical pages, owns its alignment prefix in one 20 to 32 KiB
virtual extent and prepays 24 additional pointer bytes through original
sizeof-based admission. The original two compiler jobs, command/VM deadlines
and 512 MiB/two-vCPU VM bounds remain.

Child retirement can leave the descriptor holding the Root and backing.
For final descriptor release, the outside collector accepts only an
already retired constructor graph. It validates all original owners,
records and physical pages, closes the immutable IRQ hint, withdraws the
global bank views, returns the order-7 bank and drops the original actor
references. Unfinished children, uncertainty, application birth or device
construction require retention. Keep the generation and observer seals
permanent.

Verify the kernel emits the final observation once, after page return
and all four actor reference releases. PID1 can report descriptor close
only. A successful close cannot establish physical return.

This covers only an already retired constructor graph. Native quotas,
application and device use, late-close reclamation, native node integration,
bootstrap allocations and production installation require separate checks.

The [late descriptor test](kernel-late-fd-root-source.md) checks transfer
of final-file custody to permanent kthreadd while children may still be
pending. Require its own transition and event observations before claiming
reclamation in that case.
