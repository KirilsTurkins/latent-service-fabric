# Check TypeScript resources in timer callbacks

Use the [Promise and clock profile](../component-development/typescript-standard-clocks.md)
and declare `LOG`. Capture a transitive package that imports text with UTF-8
and NUL characters, a binary resource and an empty file. After review, move
the source packages out of reach and build offline. Sign the capsule and
publish it for two tenants sharing one execution cell.

## Join the callbacks

1. Read the binary resource twice. Mutate one copy and use the other in a
   second callback. Check the original bytes, exact text and empty resource
   inside the callbacks. Join both callbacks with `Promise.all`.
2. Clear a pending timer and check that its callback never runs. Repeat with
   a root trap and a callback error. Check the failure and the last completed
   log separately. A log alone cannot identify the cause of a trap.
3. For cancellation and deadline cases, first observe the accepted timer,
   entry into its wait and the live provider operation. The caller must still
   be pending. A dispatch event alone cannot establish that the wait started.
4. Remove a required runtime grant. Verify rejection before guest execution,
   then restore the grant and repeat with a fresh invocation in the other tenant.

## Let the root return first

Schedule a callback with `setTimeout` and return a value without joining the
timer. In the callback, clear the running timer, inspect both resource copies,
read the wall and monotonic clocks and log completion. With an explicit
`RANDOM` grant, also exercise the noncryptographic `Math.random()` path.
Keep the random value out of the result and logs.

Check both the root record and callback record, including the bytes charged
for each. Wait for the invocation, resources, cell and provider operations
to retire before reuse. Verify a fresh call on each tenant and clean node
shutdown. See [runtime checks](guest-runtime-checks.md) for failure handling.
