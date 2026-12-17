# Check server rendering and browser hydration

Use the [renderer fixture](../../examples/renderer-profile/README.md) with
the [pinned tools](../development/toolchain.md#selected-versions) and the
[renderer profile](../runtime/angular-renderer-profile.md). Record the engine,
compiler, host limits and component digest with any timing measurements.

1. Render three requests with distinct inputs in the order Alice, Bob, Alice.
   Give each render a fresh Store. Check that the first and last results agree
   and that the middle result contains only Bob's data.
2. Open the server output with the matching browser assets. Keep a reference
   to the original heading and check its identity after hydration. Confirm
   that escaped text remains text, the signal click updates the page and the
   browser reports no page errors.
3. Exercise the memory, fuel and output limits independently. After each
   refusal, run a valid render and verify cleanup of the previous Store.
4. Measure cold compilation separately from Store setup and rendering. Repeat
   under the same limits before comparing changes.

Use the [reference application](angular-reference-workflow.md) for the complete
delivery path, including the node and browser.
