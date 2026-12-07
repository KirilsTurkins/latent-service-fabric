# Java capsule guest SDK

For an application tutorial, use [Creating a compiler profile](../../docs/component-development/creating-a-capsule.md)
and select your language. The language profile below describes compiler and
custom packaging details.

The [authoring guide](../../docs/component-development/java-authoring.md) creates
an editable Java project outside the runtime checkout, builds its actual source,
packages it, and demonstrates signed admission and cleanup on a local node.
This guest SDK is separate from the [external Java RPC client](../java-client).
The [typed HTTP composition guide](../../docs/component-development/java-http-composition.md)
generates a separate Java adapter and normal typed client from explicitly
selected domain operations, preserving the domain's service value profile.

The explicit [transactional aggregate template](../../docs/component-development/transactional-authoring.md)
adds `State.Command`, `State.Query` and `State.Page` plus the logical `Intent`
builder for state 0.2 and intent staging 0.1. Imported state types have one
canonical owner across the two interfaces; `Unsigned64` preserves every bit.
Page calls retain the original view and try-with-resources closes access only.
These facades and captured-source inputs require the separately admitted Phase 4
profile. Their signed Linux-node and HTTP recovery evidence is tracked by #389
and required Java slice #718, separately from the completed stateless workflow.

Compilation and local state-machine tests are not signed-node proof. The
[implementation report](../../docs/testing/java-guest-authoring.md) records the
status and exact-source evidence for the required real-component, ownership,
node and guide gates. A source-matched qualification receipt is required for an
execution claim; a compiler build does not authorize runtime release publication.

## Compiler and source contract

The maintained TeaVM **0.15.0 C backend**, Temurin **25.0.5.1+2**, Gradle **9.9.3**,
WASI-SDK **29** / Clang **21.1.4**, wit-bindgen **0.62.0 C**, and wasm-tools
**1.256.0** compile ordinary Java implementations into Wasm components.
The obsolete TeaVM-WASI generator is not used. Build machines run JVM processes;
capsules do not deploy or retain a JVM, Java server, guest host thread or event loop.

The opt-in fiber runtime rolls back a managed worker reservation when internal
startup fails before the maintained start hook accepts work. A later start
failure or unconfirmed host settlement retains its original owner until actual
cleanup. This ownership repair does not qualify custom `Thread.start` overrides;
the [runtime profile](../../docs/runtime/java-activation-fibers.md) records that
remaining reference-runtime difference.

Managed activation builds retain the **64 KiB C stack at the start of linear
memory**, including the guarded Date link path. Before preprocessing and sealing,
the compiler authenticates TeaVM's exception header and reuses automatic exception
descriptors only across disjoint handler lifetimes. Nested and recursive handlers
keep independent storage; setjmp, catch, restore and rethrow semantics are unchanged.
This replaces the earlier 128 KiB backing workaround without a larger caller grant.
Placing the downward-growing stack below static data prevents its underflow from
silently overwriting activation-owner registries; an out-of-bounds access traps the
activation instead. The 64 MiB linker maximum, Java heap limits and host ownership
budgets are unchanged, as is the non-fiber compiler command. See the
[exception-slot lifetime controls](../../docs/testing/java-exception-slot-lifetimes.md).
Finite regression controls do not promise arbitrary recursion or every library fits;
signed execution and physical cleanup still require source-matched qualification.

Edit `src/dev/latent/app/Capsule.java` and `wit/world.wit` in the created project.
The entry class implements generated `dev.latent.generated.Bindings.Exports`.
Additional Java source files beneath `src` are captured. Declare developer-selected
Maven or local/private JARs through [application dependency authoring](../../docs/component-development/java-dependencies.md),
then explicitly resolve and review their captured transitive closure. Normal
compilation consumes those bytes offline, separately from the pinned SDK locks.
Processors and generators require separate explicit approval and containment;
application Gradle scripts and compiler extension services do not run implicitly.
Reachable JNI/native calls, dynamic loading and missing runtime methods require
a selected maintained implementation or a concrete compatibility diagnostic.
Unused native asset bytes remain attributed inputs. Core Java values, records,
exceptions, lambdas and the reachable TeaVM class library used by the examples
are supported; this is not a complete JDK runtime.
The closed profile rejects ambient filesystem, console and network effects.
Explicit [standard logging](../../docs/component-development/java-standard-logging.md),
[resource loading](../../docs/testing/java-resource-runtime.md) and
[ordinary HTTP](../../docs/testing/java-http-phase-timing.md) paths use selected
runtime/compiler ports and current platform grants. Their finite evidence is
listed in the [runtime matrix](../../docs/component-development/runtime-capabilities.md);
none supplies a complete JDK runtime or ambient host access.

The builder copies application/SDK/WIT inputs to private staging, checks the
reviewed 70-JAR compiler closure and complete pinned tool distributions, records
source and generated-binding inventories, rechecks inputs and inspects the package.
An observation is unsigned until a separately authorized builder signs it.
The public repository label is operator-asserted, not source authentication.
The recipe does not claim reproducible or fully hermetic builds or a complete
transitive SBOM. Signing keys and production credentials never reach the compiler.

## Typed authoritative WIT

The bridge derives its graph from wasm-tools and current platform WIT, then
marshals through maintained generated C canonical ABI bindings. Every build
checks `bindings.lock.json` against the complete eight-capability reference and
checks application generation twice. An unsupported type fails explicitly.

Signed `s64` is Java `long`; `u64` is `Unsigned64`, retaining all 64 bits,
unsigned decimal parsing and comparisons. Narrow unsigned values use a wider
Java integer. Strings preserve strict UTF-8 and embedded NUL. Records, lists,
tuples, options, results, variants, enums, flags up to 64 bits and imported
resource ownership have typed representations. Declared WIT errors are
`Result.err`, not Java exceptions. Uncaught exceptions trap the activation.

One named exported interface is supported. Future/stream values, exported
resources, empty records, resource-valued public parameters/results, resource constructors/methods,
inline interfaces, world-owned named types and ambiguous interface versions are
rejected before compilation. Asynchronous host operations
suspend the Wasmtime activation while Java code waits synchronously. They do
not require a Java executor, hidden worker, retry queue or detached cleanup.
Owned/borrowed resources are supported on imported capability calls, not on the
node's public JSON RPC exports, including nested resource values. Unsupported
public signatures are rejected before Java compilation rather than at invocation.

## Capability ownership

The opt-in [standard URLConnection profile](../../docs/component-development/java-httpurlconnection.md)
also has a [finite signed real-provider gate](../../docs/testing/java-standard-http.md)
using ordinary construction, body streams and error/cleanup paths. It shares
the same typed provider authority and owners. One unchanged published client now
passes that finite matrix through its default factory. Two-client/private-library
and complete runtime qualification remain open under #688.

The nine [stateless Java examples](examples) exercise their eight capability interfaces. The table also describes the separately selected Phase 4 transaction template:

| Capability | Java ownership and outcomes |
| --- | --- |
| Buffered HTTP | Typed request/response and exact permission/uncertainty errors; no retry. |
| Streaming HTTP | Try-with-resources upload/body/chunk owners; finish/abort consumes; trailers preserve invalid-state errors. |
| Blob | `Handle` owns opaque u64 reader/writer handles; seal consumes; retained chunks remain owned after reader close. |
| Secrets | `SensitiveBytes` adopts and clears the returned array on close; application copies have separate lifetimes. |
| Events | Exact receipt and uncertainty result; no outbox, retry or consumer-completion claim. |
| Local service | Exact returned/declared/platform outcomes and host-controlled child budgets. |
| Random | Exact u64 values, bounded bytes and typed invalid-length errors. |
| Custom metrics | Configured instruments, bounded labels and exact budget/unavailable errors. |
| State (Phase 4) | Scoped command/fresh-query owners, typed get/put/delete/scan, bounded pages and explicit close. |
| Intents (Phase 4) | Logical binding/operation/payload staged through the canonical command owner; host-owned commitment. |

Canonical resource aliases share consumed/borrowed state. Close is idempotent;
consuming operations invalidate before dispatch. Borrow and consume cannot
overlap on canonical resource owners. Destructors are not retried if they fail.
The SDK has no finalizer or background resource release. Abandoned resources
remain charged until the host reclaims the activation; the wrapper does not
announce an early refund. Cancellation does not prove an external effect was
undone. Secret and private wire buffers are explicitly cleared where owned;
applications must not copy them into immutable strings or logs.

## Inbound buffered web responses (development)

`BufferedWebResponseValidator` inspects an application's inbound
`latent:web/application@0.1.0` response before returning its generated record.
It is distinct from the outbound HTTP provider capability above. Its
`latent.browser.response-ownership.v1` helper covers status/body rules, bounded
lowercase header grammar, host-reserved/credential/framing collisions, redirects,
identity encoding, strict HTTPS cookies and UTF-8 HTML. It performs no IO and
grants no platform authority.

```java
import dev.latent.guest.BufferedWebResponseValidator;
import dev.latent.guest.BufferedWebResponseValidator.*;

byte[] body = "{\"ok\":true}".getBytes(java.nio.charset.StandardCharsets.UTF_8);
BufferedWebResponseValidator.requireValid(Method.POST, Scheme.HTTPS, 200,
    java.util.List.of(new Header("cache-control", "no-store".getBytes(java.nio.charset.StandardCharsets.US_ASCII))),
    "application/json", body, null);
```

Pass the actual request method/scheme and actual current response fields;
nullable media/representation length mean omitted typed fields. Reuse the
decoded body bytes when constructing the generated response. `validate` returns
a fixed `Reason` and `requireValid` throws its fixed code, with no raw header,
token or body. The host remains authoritative and rejects invalid output with a
fixed `no-store` 502 and the 12-byte ASCII body `Bad gateway\n` (empty for HEAD).
It consumes application cache inputs but keeps dynamic browser/proxy output
`no-store`. See the complete
[header ownership and referrer decision](../../docs/security/browser-boundary.md#response-headers).

The maintained authoring qualification compiles this SDK helper, exercises its
negative responses and compares every ownership field/prefix/limit to the shared
native contract. JVM checks alone are not signed-node or browser proof.

## Standard sockets and published mail libraries

The runtime supports numeric IPv4 `InetAddress` values built from dotted
decimal text or four bytes. `InetAddress.getAddress()` returns a fresh byte
array, and `getAllByName` returns a fresh array for a numeric address or
the guest loopback default. Link-local, private and multicast scope tests
inspect those four bytes locally.

A resolved `InetSocketAddress` retains one address object. `getAddress()`
returns that object, or `null` for an unresolved endpoint. The original
hostname remains available through `getHostName()` and `getHostString()`.
These accessors perform no reverse lookup. Only the original resolved
endpoint can connect using its hostname grant. Constructing another endpoint
from the returned `InetAddress` uses numeric connect authority.

The mail qualification records the node's resident, proportional, private
and shared memory before, during and after a parked read when the operating
system exposes those measurements. The signed invocation also reports its
own peak memory. A 2 MiB caller budget exercises refusal on the same
publication, followed by a separate tenant in the original cell.

The signed socket qualification builds the published Angus Mail 2.0.5
`WriteTimeoutSocket`. Its ordinary constructor owns the scheduled executor
that brackets each write. Stock JDK 25 and the signed capsule echoed the same
four bytes and reported the same EOF when the peer closed before replying.
The numeric, hostname and Angus workloads have separate bounded publications.
[Captured JARs, original stream operations and signed results](../../docs/testing/evidence/java-angus-owned-socket-deadline-2026-12-06.json).

### Guest TLS with JSSE

Create an independent client with `new --tls-ca ca.der` and build it with
`--guest-tls-source mbedtls-3.6.8.tar.bz2`. The project retains the public DER
trust anchor in `tls/ca.der`. The compiler verifies the upstream archive and
links Mbed TLS 3.6.8 into the capsule. An installed toolkit assembled with
`--java-guest-tls-source` carries the same archive for offline builds.
[Mbed TLS release](https://github.com/Mbed-TLS/mbedtls/releases/tag/mbedtls-3.6.8)

`SSLSocketFactory.getDefault()` opens a client socket directly. Its layered
`createSocket(tcp, peerName, port, autoClose)` supports STARTTLS on an existing
connection. The guest verifies the certificate chain, validity dates and peer
name before exchanging application data. `SSLParameters` can select TLS 1.2
or 1.3 and the supported AES-GCM suites. The capsule uses the granted TCP
endpoint, entropy and both clocks. Its trust anchor grants no network access.
This client profile supports server authentication with one project-supplied CA.
The signed fixture and the stock JDK share the exchange in
`tools/fixtures/java-standard-tls/ClientExchange.java`.

## Execution and memory boundaries

The opt-in [Java fiber profile](../../docs/runtime/java-activation-fibers.md)
includes ordinary scheduled executors as well as thread/future ownership.
Nested executor withdrawal, stopped wrappers, repeated occurrences and ambiguous
queue/result settlement keep their original owners until confirmed retirement.
`CompletableFuture.obtrudeValue` and `obtrudeException` replace the observed
outcome without cancelling a queued or running producer; its original owners
remain charged until physical retirement. Cancellation observations create a
new exception with the original cancellation as its cause, as in the tested
JDK 25; that exception uses the existing guest heap.
`completedStage`, `failedStage` and `minimalCompletionStage` provide the tested
restricted stage operations and independent `toCompletableFuture` copies. The
view uses the existing CompletableFuture class with a restricted-state field,
so its concrete class identity differs from the JDK's private MinimalStage.
The field and stage objects use the original bounded Java heap; their exact
TeaVM object-size cost has not been measured. Creating a view or converting it
to a future uses the original queued-work and Result owners, even for a ready
stage, and can be refused under those limits.

Pending futures support `orTimeout` and `completeOnTimeout`. Both return the
original future. The first deadline supplies a `TimeoutException` or the selected
value if the future is still pending. Completing or cancelling the future
withdraws its outstanding deadlines. The first pending deadline creates a
single managed scheduled pool for the activation. Its queue, workers and timers
use the same limits and retirement rules as explicit scheduled work.

Both `CompletableFuture.delayedExecutor` overloads use that scheduler. Each
`execute` call starts its own delay. When the delay expires, the timer worker
submits the command to the selected executor. The two-argument overload uses
the activation's default async pool. A caller can reuse the same delayed
executor for later submissions.

The signed workload also parks twelve ordinary Java threads and collects the
heap while their stack-local arrays remain reachable. A node configured for
eight tasks admitted seven workers alongside the root. A sixteen-task node
ran all twelve workers using the same signed component and memory grant.
[Reference and signed results](../../docs/testing/evidence/java-delayed-executors-and-parked-stacks-2026-12-07.json)

The socket workload compares expiry, a fallback value racing a longer timeout,
and early completion and cancellation against the stock JDK over one TCP
connection per call.
`FutureTask` exposes its cancelled state while an application thread's
`interrupt()` hook runs. A separate private gate prevents its runner from being
reused until that interrupt attempt returns, retaining the original Result owner
through physical completion. Each FutureTask allocates one additional private
monitor object in the existing bounded Java heap; contended acquisition can
suspend the runner, and the exact TeaVM memory cost has not been measured.
The default-executor asynchronous stage methods honor subclass overrides of
`defaultExecutor()` and `newIncompleteFuture()` without invoking a separate
overridable explicit-executor overload.
Scheduled futures from different pools compare their deadlines at one monotonic
clock reading. Equal deadlines use each task's original queued-work admission
identity, including across pools. As with concurrently submitted JDK tasks,
overlapping or reentrant submissions need not have a predetermined order.
`invokeAny` uses an executor subclass's `newTaskFor` result and submits a distinct
delivery future. Each accepted delivery uses its own Result owner under the
existing limit; an SDK `FutureTask` also admits its Result when it starts, and a
scheduled pool retains its existing scheduled-task owners. A
refused admission does not run the task. Cancelled or running deliveries retain
their owners until withdrawal or physical return. If task delivery throws before
completing its result, `invokeAny` reports the failure rather than waiting
indefinitely on that incomplete result.
Scheduled pools count a worker being constructed by a `ThreadFactory` toward
their configured parallelism. They release their own pool monitor before calling
the factory, so another thread can submit or shut down while it runs; a caller
already holding that monitor can still prevent progress. A factory or managed
worker registration in progress fences root retirement. This adds one counter
to each scheduled pool within the existing Java heap limit. `Thread.start` and
other pool operations keep their existing locking. If the factory itself throws
after a submission is queued, the original exception reaches the caller but
that task and any nested accepted tasks keep their owners; a later worker can
still run them.
With no worker, `shutdownNow()` can return the retained tasks. A scheduled pool
also retains work when a factory
returns `null`: root drain remains pending until the work runs or is withdrawn.
With no runnable worker or pending host call, the existing root wait uses the
original deadline and a Timer admission; a refused wait fails closed without
releasing the work.
If a manually run periodic future reaches a throwing factory while requeueing,
its new occurrence and advanced deadline remain owned. The SDK returns each
owned occurrence from `shutdownNow()`. In the tested JDK 25 duplicate-reference
case, that call returned fewer entries than the queue held.
Fixed, single-thread and cached managed pools count a factory call in progress
toward their worker limit. They release their own pool monitor before calling
the factory or starting its returned thread, so another thread can submit or
shut down while the factory runs. A caller that already holds that monitor can
still block progress. An in-progress factory or managed-worker registration
fences root retirement. Cached pools, including the default async facility,
reuse idle workers, create workers for additional accepted work, and retain
their single-attempt null-factory rejection. A cached factory returning an
already-live thread fails with `IllegalThreadStateException` without adopting
or interrupting that thread.
This growth remains bounded by the original host owner limits and Java heap;
it adds no host grant.

Both fixed and cached pools count a submission before requesting its Queue
owner. If shutdown reenters that admission, the unpublished submission is
rejected and its original owners are settled before the Executor can retire.
An unconfirmed admission or rollback keeps the pool and any admitted entry
rooted until Store destruction. The count is bounded and uses no new host grant.

A managed-pool submission that creates a worker retains its original QueuedWork
and, where applicable, Result owners while the factory runs. That first task is
not exposed in the FIFO: shutdown before worker commitment rejects it, while
previously accepted nested tasks remain owned. After commitment, an immediate
shutdown does not return that first task; the worker may run it, as in the
observed JDK behavior. For fixed pools, if the factory returns null, the
original task transfers to the FIFO behind any already accepted submissions
and the factory is retried once when no worker exists or is starting. With no
worker, root drain remains pending until the accepted work runs or is
withdrawn. A fallback factory error preserves the queued entries and original
error. Cached pools reject a first task when their factory returns null.

Cached pools hand work to a worker only after it enters its idle wait. The
original Queue and Result owners stay charged until that worker physically
claims the task; `shutdownNow()` does not return the committed handoff. A
caller holding the public pool monitor can still delay the worker's execution.
Idle-worker links use the existing bounded Java heap and no additional host
owner; scanning the list and waking waiters scales with the existing worker
count.

A committed callback observes the stop interruption even when its factory or
idle-wait/host-settlement path consumed the original wakeup. The worker checks
for a concurrent `shutdownNow()` again after clearing an earlier interrupt. If
an application `Thread` hook throws while preparing that status, the callback
is not run: its original Item and remaining Result/action ownership are retained,
completion is fenced, and the acknowledged Queue settlement is not retried.

The ordinary `shutdown-now` signed fixture now also selects cached-worker
handoffs before its existing four scenarios: immediate stop, graceful stop,
callback failure, and a committed first task whose startup wrapper consumes the
stop interruption. A factory that refuses all additional workers makes a
successful later submission the idle-handoff witness; sleeps, thread-state
inspection, and a fixed number of yields are not used as evidence. The same
application bytes go to the reference JDK and guest compiler. The fixed
cached-handoff branch selects this existing signed qualification independently
of the scheduled-library programme, with unchanged budgets and physical-idle
checks. Selection and JVM source results are not signed execution evidence.

The first-task reservation is an intrusive link on the already charged entry;
its worker retains only the original Queue lease identity, not the command or
entry. The reservation, identity and counters use the existing bounded Java heap
and do not add host owners or grants. Distinct live Queue leases avoid preference
counter overflow or identity reuse. If insertion or owner settlement cannot be
classified, the original entry and unsettled owners remain rooted and activation
completion is fenced; a confirmed withdrawal or physical claim settles them
once. A managed or ordinary thread start also claims its Thread identity on its
existing Work before owner registration, so a reentrant admission from another
pool cannot replace that Work. This claim uses the existing Java heap and fences
root completion until registration has been published or refused. The source
controls exercise these cases with host doubles; signed guest execution has not
been qualified by those controls.
`isShutdown` and `isTerminated` for managed and scheduled pools do not acquire
the public executor monitor. Termination becomes visible only after the original
Executor owner settles; a denied or uncertain settlement keeps termination
false. Other pool operations retain their existing locks.
Compiler progress checks distinguish suspendable checkpoints from finite
nonsuspendable loops; source that cannot establish bounded progress is rejected.
GC roots across parked continuations have a separate
[diagnostic/qualification track](../../docs/testing/java-checkpoint-gc.md), whose
failed signed attempts must not be described as successful collection support.

An operator must enable `engine.javaGuest: true`. It installs a separately
identified bounded engine/cache/AOT profile, rejects pooling and mixed renderer
profiles, and does not raise operator limits. Other nodes keep exceptions and
Wasm GC support disabled. The TeaVM managed heap inside linear memory starts at
1 MiB and can grow to 4 MiB by default. Set `managedHeapBytes` in the capsule
project, or pass `new --managed-heap-bytes`, to select a different ceiling in
whole MiB. The ceiling and the exception reservation must fit the declared
invocation memory budget. Wasm stacks, static data and native allocations
consume the same total budget. Under the activation fiber profile, standard
`Runtime.maxMemory()` reports this ceiling. `Runtime.totalMemory()` and
`Runtime.freeMemory()` report the collector's current capacity and free space.
The Angus socket qualification samples all three around a 256 KiB array
allocation and collects with the array both queued and retired. The signed
component and stock JDK record their own heap sizes and the same buffer checksum.
Wasm exceptions use a non-moving GC reservation of 4 MiB, initially
64 KiB, with no growth reservation or guard. The full reservation is charged
before Store creation because Wasmtime 47 has no GC-growth limiter callback.
The activation's memory budget includes that charge plus every linear memory.

Templates request 64 MiB aggregate memory, 1 billion fuel and an explicit
120-second cold-invocation allowance. Cold compilation is included in that
deadline; warm activation timings are measured separately. The node defaults
are unchanged, and the qualification retains its 100 ms deadline/cancel cases.
Marshalling payloads are capped at 8 MiB, non-byte lists at 65536 items, graph
depth at 32, imports at 256 and exports at 64. These protocol limits do not
promise every maximum-size value fits the selected managed heap. Allocation failure
is bounded and terminal. A Java `OutOfMemoryError` is a guest trap; an aggregate
host memory/fuel denial is resource exhaustion. Fresh calls receive new Stores
and static state. Only shared bounded compiled images may outlive activations.

TeaVM runtime clock calls are visible monotonic/wall WIT imports. Installed
providers and explicit publication/service/caller-scoped grants are required,
even for a greeting. No entropy is implicitly granted. Async host waits,
resource retention, cancellation and fuel remain controlled by LSF.

The SDK records the exact original and adapted generated C files containing
TeaVM 0.15 exception spill pointers. It qualifies each saved pointer itself as
volatile so optimized setjmp/longjmp exception handling preserves Java
references through catch and finally blocks. Scalar spills, application Java
bytes, compiler JARs and the maintained `-O2` optimization level are unchanged.
Unexpected spill declarations fail before generated files are changed.

## Reproduce and inspect

With the exact pinned tools on PATH and `WASI_SDK_PATH` set, run from the checkout:

```sh
python3 tools/java_guest/lock.py
python3 tools/qualify_java_capsules.py --output /tmp/java-authoring-new-attempt --wasi-sdk "$WASI_SDK_PATH"
```

Use a new outside-checkout output path every time. `qualification.json` is
written only after five standalone builds, all nine actual SDK component tests,
signed-node success/denial/failure/recovery and physical reclamation, and the
six printed guide blocks pass. `QUALIFICATION-FAILED.json`, `BUILD-FAILED.json`,
`compiler-logs/` and bounded command logs retain failed-stage evidence.

The earlier `tools/qualify_java_bridge.py` and
`java_runtime_probe --typed` are useful compiler/value diagnostics, but
deliberately do not claim signed admission or node qualification.
Runtime release publication stays on HOLD and #345 remains a separate human review.
