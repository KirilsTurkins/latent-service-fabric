# Original connected audit memory ownership

The audit journal and the provider broker share the node's 8 MiB metadata
budget. The journal's record policy still limits its own entries. Reducing
the number of journal records does not shrink the entire broker budget or
authorize a larger allocation.

## Which owner pays

| Storage | Admission and release |
| --- | --- |
| Store, queues and shared bookkeeping | Charge the node for fixed backing before filesystem changes. Refuse an oversized configuration even if its schema is valid. |
| Pending and finish records | Keep the reservation through the worker and acknowledgement ticket. Release it after the last owner retires. |
| Query pages and read-only views | Keep the original backing through encoding and the last returned response. A view cannot renew execution authority. |
| Unjoined worker | Retain its join handle and paid lease until process teardown when retirement cannot be confirmed. |

Inspect the broker request counter and total node occupancy separately.
Outstanding views, reserved capacity and worker storage can keep the bank
occupied after the request finishes. A zero request count alone is
insufficient for a memory release assertion.

## Check a change

Run the [audit owner checks](../../tools/qualify_audit_memory.py) for
admission, lifetime and retirement changes. Use the [standalone startup
checks](../../tools/qualify_audit_node_startup.py) when changing the
relationship between the broker and journal. Include both a valid
reduced-record configuration and a fixed allocation larger than the bank.
Confirm the latter fails before journal creation.

Keep the selected cases and actual native test results tied to the source
under review. These checks cover named owners. Transport caches, OS stacks
and allocator overhead need separate measurements. See the [runtime budget
model](../runtime/resource-budgets.md) for the scope of each counter.
