# C# guest SDK (experimental)

For an application tutorial, use [Creating a compiler profile](../../docs/component-development/creating-a-capsule.md)
and select your language. The language profile below describes compiler and
custom packaging details.

Follow [C# compiler profile](../../docs/component-development/dotnet-authoring.md)
for an editable project outside the checkout, compilation, signed admission,
publish/deploy/invoke, declared errors and cleanup. Client-side .NET RPC SDKs
are separate and are not used to implement guest capabilities.

The explicit [transactional aggregate template](../../docs/component-development/transactional-authoring.md)
adds disposable `State.Command`, `State.Query`, `State.Page` and logical
`Intent` owners. Nullable options preserve absence, bytes preserve opaque
versions, and `ulong` preserves every sequence bit. Generated resource drop order
and WIT metadata remain exact. The separately admitted Phase 4 profile and
signed Linux-node transaction execution matrix are tracked by #389.

## SslStream client TLS

Create a project with an IPv4 socket profile and one public DER CA certificate. Supply the pinned Mbed TLS 3.6.8 source archive to the compiler, or include it once in the offline tool bundle with `--dotnet-guest-tls-source`.

```sh
python3 tools/dotnet_capsule.py new ./client --template greeting --runtime-profile dotnet-standard-tcp-v1 --tls-ca ./ca.der
python3 tools/dotnet_capsule.py build ./client --tools ./dotnet-tools --output ./built \
  --repository https://github.com/example/client --guest-tls-source ./mbedtls-3.6.8.tar.bz2
```

The profile supports synchronous client authentication, reads and writes through `System.Net.Security.SslStream`. Grant the TCP endpoint, monotonic and wall clocks, and the random provider's `bytes` and `u64-value` operations. The transport address and the authenticated peer name can differ. The client checks the certificate chain and peer name before exposing application data. The current profile supports TLS 1.2 and TLS 1.3, server authentication and a project-owned trust anchor. Client certificates, online revocation checks and ALPN throw `NotSupportedException`.

Stock .NET and the signed capsule both exchanged encrypted data over direct TLS 1.3 and a TLS 1.2 upgrade, and rejected the wrong peer name. [Signed execution results](../../docs/testing/evidence/dotnet-sslstream-2026-12-08.json)

## Compiler and supported contract

Linux x86-64 is the qualified compiler host. The exact inputs are .NET SDK
10.0.100, Componentize.NET SDK and WitBindgen 0.8.0-preview00011, NativeAOT LLVM
10.0.0-rc.1.26306.1, WASI SDK 29.0 (LLVM 21.1.4), wit-bindgen 0.62.0 and
wasm-tools 1.256.0. The six-package NuGet lock and SHA-512 package content
hashes are checked. Application NuGet packages use the separate
[capture and review workflow](../../docs/component-development/dotnet-dependencies.md);
they cannot override the maintained compiler packages or execute arbitrary
MSBuild extensions during normal compilation.
Compiler SDK, runtime, reference-pack, NuGet and WASI trees are inventoried
before and after each build. The observation deliberately says non-hermetic,
declared-inputs-incomplete and reproducibility-not-checked.

Edit `src/Main.cs` and authoritative `wit/world.wit`; keep the captured
`vendor/lsf` SDK unchanged. The driver generates and independently checks
typed C# bindings, compares the generated inputs used by the actual compiler,
and derives package contracts from that WIT. Full-width integers use C#
`long`/`ulong` and `int`/`uint`, without JSON-number conversion.
Canonical strings preserve UTF-8 and embedded NUL; lists, records, variants,
options, typed results and resources use the generated canonical ABI.
Resource ownership belongs to imported capabilities; public RPC parameters and
results cannot transfer component resources. Authoritative contract derivation
rejects those shapes before compilation, and package validation checks the
actual compiled surface again before signing.
First-class WIT future/stream, map and fixed-size-list forms are explicitly
rejected. Async imports use a reviewed synchronous C# binding projection:
Wasmtime suspends the activation stack while host operations are pending.
This is not permission to turn asynchronous operations into blocking host I/O.

NativeAOT has no JIT or dynamic assembly loading. The compiled profile probe
checks dynamic-code flags, UTF-8 library round-trips, completed/uncompleted
activation-local tasks and explicit GC collection. WIT exports remain rooted
after trimming. Descriptor-selected reflection is qualified for the finite
`Assembly.GetType` / `Type.GetMethod` / `MethodInfo.Invoke` path described in
[the reflection programme](../../docs/testing/dotnet-reflection-qualification.md).
It requires the reviewed trimming descriptor and an explicitly declared and
granted random capability for this runtime's noncrypto hash-seed initialization.
The closed profile without that authority still refuses the operation.
Loading captured valid managed bytes with `Assembly.Load(byte[])` is explicitly
unsupported: the signed probe catches `PlatformNotSupportedException`, separately
checks the uncaught terminal trap, then verifies fresh reflected state.
Reflection.Emit and a CLR host event loop remain outside the profile. The
base synchronous profile does not enable application threads, timers or task
schedulers. Explicit [Task runtime](../../docs/component-development/dotnet-task-runtime.md),
[stackful async exports](../../docs/development/dotnet-stackful-async-exports.md)
and [finite Task waits](../../docs/testing/dotnet-finite-task-waits.md) have
separate selections, bounds and evidence; they are not a full Thread/Monitor
or CLR compatibility claim. An unresolved managed task may belong
to an activation, but cannot preserve an application after its activation
ends. Unsupported host operations trap; they do not acquire ambient authority.

## Capabilities and ownership

The generated SDK only includes imports present in the application world:

| Wrapper | Behavior |
| --- | --- |
| HTTP | Buffered request, full typed response/error, no retries. |
| Streaming HTTP | Explicit upload, body and chunk owners; finish/abort consumes upload ownership. |
| Blobs | Writer/reader/handle/chunk ownership, one-shot materialization and explicit seal/close. |
| Secrets | Explicit lease, bounded scoped byte access, zeroed local owned bytes on disposal. |
| Events | Typed publish result and full-width accepted sequence. |
| Local service | Typed payload and declared-error result; cancellation propagates to the child. |
| Random | Bounded byte count and full-width unsigned value. |
| Metrics | Typed single counter observation, bounded labels and no retries. |
| State (Phase 4) | Disposable command/fresh-query owners, typed get/put/delete/scan and bounded page owners. |
| Intents (Phase 4) | Logical binding/operation/payload staged through the canonical command owner; host-owned commitment. |

`Owner<T, TKind>` invalidates before consuming effects, rejects use after
close and concurrent/reentrant borrows, and never uses a finalizer for release.
`Scope` owns at most 256 resources, closes in reverse order and continues
closing remaining resources if a drop throws. Use `using`/explicit disposal;
GC collection is not resource cleanup. Host cancellation revokes activation
authority and releases host resources even when guest code cannot resume.
Secret disposal invalidates its owner before zeroing its local byte array with
non-elidable volatile stores. The pinned WASI library does not implement
`CryptographicOperations.ZeroMemory`; it is not used as a silent fallback.
This local wipe is not a guarantee that generated marshalling or runtime
copies are erased. Ambient entropy remains denied.

## Runtime and evidence

The selected [managed closing path](../../docs/testing/dotnet-managed-closing.md)
retains independently scheduled Tasks across unwrap aliases and tracks repeated
unwrap promises as required work. Ambiguous queue/result/settlement outcomes and
active Timer callbacks retain their original custody rather than rolling back
by assumption. The finite Task.Wait/WaitAll and signed mixed-content programmes
keep separate source identities; none qualifies general CLR threading or every
combination of the newer owner transitions.

In the selected joined-wait helper, a Task observed complete at entry returns to
the original Task.Wait exception handling without entering a new wait frame or
switching execution context. Incomplete Tasks retain the existing dispatch and
frame-restoration path; a Task completing after the entry check may still enter
that path. CLR and isolated emitted-helper controls cover this distinction;
they are not signed-component qualification.

In the aggregate-managed profile, all six public
`ManualResetEventSlim.Wait` overloads use the same validated entry.
A pending wait keeps its event, timeout, cancellation token and observed
result together until the caller's execution context has been restored.
Zero-time queries and already-signalled events return before allocating
that state. The original aggregate wait frame owns the wake timer and
restores the outer wait after nested dispatch.
[Compiler and CLR reference results](../../docs/testing/evidence/dotnet-finite-event-waits-reference-2026-12-07.json)

The selected signed `manual-reset-sibling` probe submits its
setter from a live queued waiter, rejects an eager setter before `Wait()`, and
requires the setter to observe an unset event on the waiter's same managed
thread between arming the witness and returning from `Wait()`. There is no
dispatching call between arming and the wait. The result explicitly reports
`pending=1|same-thread=1|setter=1`; the previous eager-compatible result is not
accepted. Exact captured source, known completion and post-invocation retirement
remain required, with unchanged authorities and resource limits. This is a
single-threaded WASI dispatch witness, not a general CLR scheduling guarantee.
Current-source NativeAOT and signed execution must pass before it counts as
pending-entry evidence; host projections alone do not supply that evidence.

The same selected signed programme also includes `manual-reset-context`,
`manual-reset-suppressed-context` and `manual-reset-captured-context`. Each
requires a pending same-thread setter, exact caller-value restoration and the
original flow-suppression state. Unsafe setters must see default context values
without notifying the waiting caller. The captured setter must see its own
value and retain exactly its original `0 -> 13`, `14 -> 0` notification pair;
suppressing every notification is not accepted. The saved sibling capture is
re-entered to check that it was not mutated. These cases keep the existing
activation grants, owner limits, source binding and retirement checks. They are
required runtime witnesses, not signed execution evidence until the current
NativeAOT build and signed programme pass. They do not qualify the BCL's
async-enumerable caller or general monitor waits.

The closed WASI adapter denies ambient files, sockets, wall time and entropy.
NativeAOT GC monotonic time is routed through
`latent:clock/monotonic@0.1.0`, declared in WIT and separately granted by
the operator. Missing authority fails closed. Host calls share the activation's
budget and deadline; wrappers do not retry or widen them.

An explicitly declared `latent:log/log@0.1.0` can select the
[ordinary Console source profile](../../docs/component-development/dotnet-standard-console.md)
when NativeAOT actually emits stdout/stderr imports. It preserves BCL formatting
and routes bounded UTF-8 through the existing typed log capability; it creates
no provider or grant. Provider rejection and canonical incomplete flush fail
strictly; the unchanged BCL raw Console stream's flush remains a no-op.
The guide retains the successful 45-outcome signed replay and earlier failures.
That replay binds a metadata-only composition of the original NativeAOT/core;
it is not a current BCL rebuild or broader asynchronous-runtime qualification.

Standalone capsules use a 128 MiB memory ceiling, finite one-billion fuel
ceiling and explicit 120-second cold invocation ceiling. The all-SDK harness
uses ten-billion fuel for its deliberately multi-operation cases. Its nested
service caller alone explicitly reserves 256 MiB; the callee stays at 128 MiB.
Measured NativeAOT caller and callee activations each need about 54 MiB, and
the node delegates only half the parent's remaining memory. A 128 MiB caller
cannot fund that child. This is a finite manifest and operator reservation,
not a change to production admission or delegation. Cold compile
cost is separate from warm activation cost; neither is described as free.
The retained node workflow checks fixed host baseline, active work, bounded
shared code/cache and increasing dormant deployments. No dormant application
owns a process, thread pool, cell, event loop or initialized managed heap.

`tools/qualify_dotnet_capsules.py` retains five actual standalone builds,
nine SDK builds, the ten shared runtime cases, disposable-owner misuse tests,
signed enforced-node workflow, memory/deadline/cancellation/trap recovery and
the six verbatim Bash guide steps. CI retains failed attempts and immutable
source inputs too. Local typechecks alone are not qualification evidence.
Release publication remains on hold; this does not close human review #345.
