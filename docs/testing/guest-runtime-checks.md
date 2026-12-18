# Checking a guest runtime change

Start with the [API profiles](../component-development/runtime-capabilities.md).
Identify the library entry point, its transitive dependencies and the operations
the application actually calls. A library may resolve without exercising its
network, thread or filesystem paths. Pick a test that reaches the operation in
the final component.

For an application walkthrough, [create a stateful capsule](../learn/create-a-stateful-capsule.mdx),
then [install a client](../learn/install-a-transaction-client.mdx) and
[call the capsule](../learn/call-a-stateful-capsule.mdx). The client runs in
its own process. Its transport uses the public service interface. Guest imports
and capabilities apply to the code running in the node.

## Pick the narrowest useful check

From the repository root, run `python3 -m unittest tools.tests.test_c_timed_runtime`
for the C timer control, or substitute one of the modules below. For changes to
the compiler, adapter or runtime, follow the corresponding workflow on the
changed revision. Check the job selection before interpreting the result.
A skipped job says nothing about the changed path.

| Guest | Focused module under `tools.tests` | What to exercise on the node |
| --- | --- | --- |
| C | `test_c_timed_runtime` | [Ordinary waits and sleep](../../.github/workflows/c-timed-runtime.yml) cover the clock, timeout and wake paths. [Guest authoring](../../.github/workflows/c-guest-authoring.yml) also covers standard facilities and filesystem refusals. |
| Rust | `test_rust_timer_source_controls`, `test_rust_dependency_matrix` | Use [compatibility and dependency builds](../../.github/workflows/rust-capsule-authoring.yml) for Cargo changes. For a worker that drives HTTP, check both [callback progress and worker retirement](rust-owned-thread-source.md). |
| Go | `test_go_managed_timers`, `test_go_timer_overlap` | Check timer reset, stop, expiry and queued work against the [activation model](../runtime/go-activation.md). Use [the upstream probe and private dependency jobs](../../.github/workflows/go-guest.yml) for compiler and module changes. |
| TypeScript | `test_typescript_borrow_controls`, `test_typescript_timer_races` | [Guest qualification](../../.github/workflows/typescript-guest.yml) separates signed borrow release, published and buffered Fetch, stream reachability and runtime retirement. Exercise cancellation while the body or a timer is outstanding. |
| Java | `test_java_http_fibers`, `test_java_retained_fibers` | Check the [public provider and fiber assembly](../../.github/workflows/java-guest-feasibility.yml) and [HTTP fiber lifecycle](../../.github/workflows/java-http-fiber-lifecycle.yml). Exercise a failed request and a second invocation on the same tenant. |
| .NET | `test_dotnet_managed_capacity`, `test_dotnet_managed_timers` | Use [ordinary runtime, published tasks and root return](../../.github/workflows/dotnet-guest.yml). Reach the continuation after a wait, observe cancellation and check that used capacity becomes available again. |

## Check the runtime boundary

- For C timed locks, condition waits and sleep, select both
  `c-context144-sync-cooperative-v1` and a compatible clock profile. Verify
  reacquisition after a condition timeout as well as an ordinary wake.
- For Rust HTTP, [the async driver](../../sdk/wasi-http-runtime/pump.rs) polls
  the accepted import. A synchronous readiness probe can signal the driver.
  Blocking a callback in a poll loop prevents its sibling from running. The
  driver admits up to 32 operations and 64 waiters. Drop one, then check that
  another caller can use the freed slot.
- When preparing Java tenants, match the tenant, publication, lifecycle
  generation and component in the `release prepare` reply. Expect
  `prepared: true` and `executionAuthorized: false`. Invoke separately with
  the intended provider grants and check which peer received the request.
- In the TypeScript stream adapter, distinguish the Promise result, release
  of the borrow and retirement of the provider operation. A cancelled call
  can still hold a buffer. Check the release acknowledgment before consuming
  the close, then check the provider's retirement independently.

## Interpret failures

- **Compilation or admission**. Compare the resolved inputs, the final imports
  and the granted profile. A branch removed by the compiler cannot demonstrate
  runtime refusal. Use the [TypeScript elimination control](../../.github/workflows/typescript-elimination.yml)
  to distinguish a removed use from a reached one.
- **Unsupported operation**. Assert the native failure before handling it.
  The [C and Go fallback fixtures](../../.github/workflows/sdk-explicit-fallback.yml)
  check `fopen` with `ENOTSUP` and `os.Open` with `errors.ErrUnsupported`
  respectively. The [TypeScript fallback fixture](../../.github/workflows/typescript-explicit-fallback.yml)
  catches the clock error from a transitive call to `Date.now()` without a
  selected clock profile. Recovery grants no additional capabilities.
- **Lost progress**. Follow the wait from registration through the provider
  result, timer or cancellation to the resumed task. Check which owner still
  holds the stream, body, permit or borrowed buffer. Cover a late result and
  an overlapping call so the first completion cannot wake the wrong caller.
- **Retirement**. Check successful return, trap and cancellation independently.
  Inspect pending tasks, resource handles and runtime memory after the root
  exits. Invoke again and check for a fresh Store and restored capacity.
  The [runtime invariants](invariants.md) describe cleanup and quarantine.

## Verify a stateful change across the six guests

Use an authenticated GitHub CLI with read access to workflow logs and artifacts.
Select a successful `development` push to [CI](../../.github/workflows/ci.yml)
and a successful [Developer tools](../../.github/workflows/developer-tools.yml)
build on the same revision. Set `SOURCE_SHA` to the full 40-character commit
and `CI_RUN` and `DEVELOPER_RUN` to the two numeric run IDs.

```sh
python3 -m tools.transaction_ci --ci-run "$CI_RUN" --checkout "$SOURCE_SHA"
python3 -m tools.transaction_build_matrix --developer-run "$DEVELOPER_RUN" --checkout "$SOURCE_SHA"
```

The first command finds individual passing native tests in the Rust test job.
The second checks all six compiler outputs and their input identities. To check
the installed programs, select a completed [packaged qualification](../../.github/workflows/developer-packaged-qualification.yml)
for those developer tools and the independently approved runtime. Use its run ID
as `PACKAGED_RUN`.

```sh
python3 -m tools.transaction_build_matrix --developer-run "$DEVELOPER_RUN" \
  --checkout "$SOURCE_SHA" --packaged-run "$PACKAGED_RUN"
```

The installed check joins the host observations to the chosen tools and runtime.
For browser delivery and recovery use the [stateful reference](../../examples/stateful-reference/README.md).
For native client transport behavior use the [provider workflow](sdk-provider-workflow.md).
