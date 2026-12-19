# Native Windows capsule qualification

Start with the [Windows setup](windows-developer-workflow.md). Run
`lsf test` for the installed Linux node under managed WSL2. For a separate
native comparison, select the [portable host](../../tools/portable-test-host/README.md)
explicitly and give controlled-development consent. It executes compiled
components on Windows x86-64. It does not host service deployments.

## Check the selected package

1. Authenticate the candidate and verify the frontend inventory, including
   the portable executable digest, against the independently selected
   publisher and source. Reject a partial package before running it.
2. Build the six guest applications and collect the typed results on the
   installed WSL2 node. Keep the exact components, capsule descriptors,
   contracts, test cases and selected ABI from this run.
3. Stop and retire only the test workspaces and distribution owned by the
   qualification. Check that the distribution is no longer registered.
   Run the same components in fresh native processes without a checkout or
   guest compiler.
4. Compare the typed results and exact input bytes. A node result of
   `resource-exhausted` can correspond to native `fuel-exhausted` or
   `memory-exhausted` only for the corresponding limit case. Deterministic
   values must match.

## Acceptance checks

| Check | What to verify |
| --- | --- |
| Language coverage | Run Rust, C, Java, C#, Go and TypeScript components and reap each process. |
| Import boundary | Exercise context, logging, monotonic and wall clocks, random, metrics and buffered HTTP. Cover unsigned maxima, absent results, declared errors and explicit denial. |
| Fresh invocation | Exercise a trap, fuel and memory exhaustion, a deadline and cancellation before startup. Check a fresh Store succeeds after each failure. A fixed guest clock must not freeze host interruption. |
| Unsupported requirements | Reject unsupported imports before entry. Require a real node for Linux deployment and cancellation during execution. |
| Resource cleanup | Check listener release, exporter termination, drained queues and reusable invocation state. |

## Supported boundary

The [request validator](../../tools/portable-test-host/src/request.rs)
and [portable scenario selector](../../tools/dev_workflow/scenarios.py)
define the accepted inputs. The result identifies the host, ABI, component,
fixtures and omitted Linux checks. Portable execution cannot establish
Linux admission, authentication, protected storage, pressure monitoring,
compiler isolation, native-cache behavior or production performance.
Guest fuel and memory limits do not bound total process or compiler memory.
