# Java fiber host import qualification

The explicit `teavm-activation-fibers-io-v1` selection uses the existing Java
compiler, the original declared WIT and the owned activation fibers. Normal
`tools/java_capsule.py build --runtime-profile teavm-activation-fibers-io-v1`
selects it. Projects must already declare the runtime and monotonic
clock imports. The default compiler path and `teavm-activation-fibers-v1` keep
their original C import conventions. No application source, dependency worker,
host authority or native thread is substituted by this selection.

The maintained fiber conformance world declares `run: async func`. A service
entry that can actually block its root pump on canonical readiness must retain
an asynchronous WIT function contract. The Java body still uses the supported
synchronous C ABI lowering. Component-type metadata carries the async entry
contract. A short sleep that is already due does not prove pending suspension.
Use the [resource fixture](java-resource-runtime.md) to check a pending
call that also retains a classpath resource across callbacks.

## Ownership and readiness

Every actually asynchronous WIT import is lowered using the pinned C generator.
Generated callers admit their original Wait owner before marshalling arguments,
so a declared quota refusal cannot consume an owned resource or acquire a borrow.
The reservation is released if marshalling fails before native entry. Once native
entry is attempted, only actual terminal completion permits release; uncertain
acceptance keeps the reservation through Store destruction. The generated-Java
admission control executes the real SDK bridge, resource wrapper and writer on
the JDK with a controlled registry boundary. It checks owned and borrowed quota
refusal, pre-entry Wait refund and uncertain-entry retention; it is a source control,
separate from component execution.
This fixes admission ordering. The existing writer still consumes each owned
handle while serializing it; a later argument-encoding failure does not restore
an earlier consumed handle. The malformed-string control proves the Wait refund,
not a transaction across owned arguments.

Its argument storage, result area and canonical subtask survive the suspended
Java caller. The original Java Wait owner and resource borrows remain charged
until the terminal result is decoded and the actual subtask is detached and
dropped. Immediate completion has no pending subtask to drop. Unknown native
acceptance retains ownership until Store destruction.

One activation-local canonical readiness set feeds the original Java event
queue. A pending call suspends its caller rather than the whole event pump.
With two existing host waits and no Java timer deadline, the pump waits directly
on that set; it does not allocate a third fallback timer. When a Java timer is
also pending, an unrelated ready caller can interrupt the pump's value-only
runtime wait. This uses nonblocking canonical cancellation, retains blocked
cancellation buffers, decodes a real returned result when present and waits for
physical terminal delivery before releasing storage. Resource-bearing runtime
wait signatures are rejected before generation.

## Maintained checks

Use the [Java workflow](../../.github/workflows/java-guest-feasibility.yml)
to build `--fixture fiber-io` with the verified read-only compiler cache.
Run `runtime::signed_java_host_imports_suspend_only_their_owned_callers`.
Allow 64 MiB memory, one billion fuel, a 120-second deadline and at most
two timers. Run each mode in three fresh activations and check node
idleness after each call.

| Mode | Required observable |
| --- | --- |
| 0 | The root progresses while its child awaits a host import. Thread-local values stay isolated. |
| 1 | Two native host waits overlap and both complete without a third timer. |
| 2 | A child accepted before root return drains to completion with no application shutdown call. |
| 3 | A child host completion interrupts a sleeping Java root and both drain. |

Use the private JDK reference to check the fixture's behavior with
JDK threads. Run the signed component to exercise canonical readiness
and host cleanup. Related checks cover
[unchanged worker libraries](java-published-worker-libraries.md),
[ordinary HTTP clients](java-published-http.md) and
[Java authoring](java-guest-authoring.md).
