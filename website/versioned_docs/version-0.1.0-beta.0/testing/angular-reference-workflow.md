# Check the Angular reference application

Exercise the application through shared HTTP ingress. Check a public page,
a declared failure, an allowed provider call and a denied request. Confirm
that static assets are available before renderer preparation. Verify the
server DOM survives hydration and client navigation works. Cancel a pending
request, exercise rollback and verify that the peer and node release their
resources before teardown.

## Reproduction

Use `tools/build_angular_reference.py` for the maintained two-build application, then the ignored `phase3_reference_fixture::export_actual_angular_reference_fixtures` fixture export and `tools/run_angular_reference_workflow.py`. The runner requires the actual CLI, node, compiler, build fixtures, pinned Node.js, Chromium and installed toolchain paths. The framework and runtime support boundary is documented in [Angular builds](../component-development/angular-build.md).
