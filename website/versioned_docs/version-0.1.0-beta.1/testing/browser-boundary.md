# Verify the browser boundary

Run these checks when changing the [same-origin policy](../security/browser-boundary.md),
renderer, response validation or static client. Keep public requests separate
from authenticated management inspection. Use isolated test credentials and
a disposable catalog.

## Check the renderer and HTTP boundary

Use [the contributor toolchain](../development/toolchain.md) from the repository
root. Run the hydration and application checks before building the real browser
fixture.

```bash
node --test tools/tests/browser_hydration.test.mjs tools/tests/browser_application.test.mjs
```

The [renderer job](../../tools/ci_lane_worker.py) builds the public component and
browser assets. It selects a matching Cargo inventory, Node, Chromium and
renderer profile, then runs `browser-boundary` and `http-response-policy`
with the same inputs. A skipped prerequisite or a browser unit test alone
does not exercise those selections.

1. Navigate to the published page, reload a nested URL and verify that the
   browser loads the immutable client. Check the allowed origin, credential
   handling, response policy and private network restrictions.
2. Run an allowed request and a denied request. Confirm that a personalized
   response cannot leak through the shared cache. Check that the next
   authorized response still succeeds.
3. Inspect the root and child activation records using current tenant-scoped
   authority. Compare the failure stage with the response observed at ingress.
   Keep the codec and HTTP limits distinct.

| Input | Expected diagnostic |
| --- | --- |
| 65 response headers reach the HTTP validator | Execution completes. Output validation records a nonterminal `HttpResponseRejected`. |
| A 16,385-byte value exceeds the codec bound before HTTP validation | The guest traps. The execution stage records the terminal `ValueAllocationLimit`. |

Review the `browser-boundary-observations` artifact for the build, browser
and application results. Check the exact source, component and browser
identities. Stop the fixture and remove only its disposable catalog and
test data. The [original local observations](https://github.com/KirilsTurkins/latent-service-fabric/blob/8958b9eff8cbb0c83ccfb066592bcd8183775687/docs/testing/browser-boundary.md)
describe earlier runs with explicit test authority and a root-container
browser. Those runs do not establish hostile-code isolation.

## Check a stateful application

Run the [Angular application](angular-reference-workflow.md) through shared
HTTP ingress. For transactions, follow [Recover a draft](../learn/recover-a-draft.mdx).
Verify that rendering and hydration issue reads only, a stale edit fails, and
a committed edit with a lost response can be recovered using the original
command identity. Recheck permissions before reading the result. Repeat the
flow with the selected guest backend and release. A fresh browser session
must not receive another user's state or historical security headers.
