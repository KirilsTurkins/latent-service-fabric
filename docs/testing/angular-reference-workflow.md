# Check the Angular reference application

Exercise the application through shared HTTP ingress. Check a public page,
a declared failure, an allowed provider call and a denied request. Confirm
that static assets are available before renderer preparation. Verify the
server DOM survives hydration and client navigation works. Cancel a pending
request, exercise rollback and verify that the peer and node release their
resources before teardown.

## Reproduction

Use `tools/build_angular_reference.py` for the maintained two-build application, then the ignored `phase3_reference_fixture::export_actual_angular_reference_fixtures` fixture export and `tools/run_angular_reference_workflow.py`. The runner requires the actual CLI, node, compiler, build fixtures, pinned Node.js, Chromium and installed toolchain paths. The framework and runtime support boundary is documented in [Angular builds](../component-development/angular-build.md).

For comparisons, build each side with its own CLI, adapter source, signing
fixture exporter, compiler and node. The renderer profile covers the adapter
source bytes. Mixing these inputs can yield a correctly rejected publication.
Hold the Node.js and Chromium versions, served application and resource
limits fixed. Use a fresh private fixture directory for every run.

## Reading the timings

Each asset entry records the GET and conditional HEAD round trips in
nanoseconds. The render observations include guest fuel, wall time, peak
accounted memory and outbound calls alongside the CLI round trip. A failed
node startup retains the bounded diagnostic when available.

The public browser opens `/`, `/data` and `/` in separate pages in one
Chromium context. These navigations run with normal browser caching. Only
the independent DOM identity tests intercept and pause the client script.
`publicBrowser.timings` measures milliseconds from navigation start to the
first response byte, complete HTML, first contentful paint, client script
completion, hydration marker and first successful counter update. Subtract
`clickMs` from `actionMs` to isolate the click response. Script transfer
bytes can be zero on a browser cache hit. Decoded HTML and script bytes,
the publication and the scoped provider result must still match.

Compare the preparation and invocation durations with the node CPU tick
deltas in `rendererResources` and the idle cell and quota readings after
the browser sequence. The node RSS high water mark covers its lifetime.
It includes earlier work and excludes Chromium. The direct cold and warm
invocations include CLI overhead. The browser sequence includes the
independent correctness checks, so its CPU delta covers all those requests.
The peer receives one normal fetch per data navigation and one after a
forced disconnect. Browser hydration must use transferred state without
repeating the request. The server discards its activation after rendering,
and the browser removes the consumed page from transfer state.
