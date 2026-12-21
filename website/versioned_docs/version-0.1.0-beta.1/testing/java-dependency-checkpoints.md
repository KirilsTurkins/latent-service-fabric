# Java published dependency checkpoints

Use this check when an unchanged library can spin while the child that
would release it is parked. Run the six signed calls from a clean Linux
checkout with the pinned Rust, JDK, Gradle, WASI SDK and guest binding tools.
The checkout builds the CLI, node, signer, packager and contract reader with
their ordinary features. Use an output directory outside the checkout.

```sh
python3 -B tools/qualify_java_dependency_checkpoints.py \
  --build-native --wasi-sdk "$WASI_SDK_PATH" --output "$RUNNER_TEMP/java-checkpoints"
```

The runner records the source revision and hashes of the five binaries
and rechecks them after execution. Supply an existing verified Gradle
compiler cache with `--read-only-cache`, or let the runner compile a
greeting first. In the [workflow](../../.github/workflows/java-dependency-checkpoints.yml),
select `current` for `native-origin` to build both the guest and the
native products from the selected revision.

## Check the dependency loop
The fixture calls unchanged Commons Lang 3.14.0 `AtomicSafeInitializer.get()`.
The original Maven archive digest is
`7b96bf3ee68949abb5bc465559ac270e0551596fa34523fddf890ec418dde13c`.
Its [published implementation](https://github.com/apache/commons-lang/blob/rel/commons-lang-3.14.0/src/main/java/org/apache/commons/lang3/concurrent/AtomicSafeInitializer.java)
contains an atomic-reference spin loop. A child wins initialization and waits
until the root signals that it is about to call `get()`. The root then enters
that dependency method immediately, with no application yield or wait in between.
The cooperative guest can finish only by scheduling the child from a dependency
checkpoint. The JAR and application source receive no injected executor or yield.

The second mode holds a reentrant monitor across that call and checks its
ownership before release. Both modes check independent logical ThreadLocal
values, one initialization, a retained array and original caught exception,
start/join behavior and fresh static state. For a test with actual
collection, use the [parked-continuation fixture](java-checkpoint-gc.md).

The real maintained compiler plugin is also executed against the selected JAR's
passively loaded TeaVM IR. It must add one checkpoint per real loop header while
retaining every original instruction. Unselected classes, class initializers and
`@Unmanaged` methods retain their exclusions. This model control initializes no
application class and remains separate from reference-JDK and signed execution.

The maintained compiler additionally checks the final resolved caller closure of
the SDK's `Activation.checkpoint` before async classification and coroutine
transformation. A direct or transitive call from `<clinit>`, a method marked
`@Unmanaged`, or a class marked `@Unmanaged` fails compilation. Managed
shared helpers keep their checkpoints. The exact pinned
private `Fiber.start()V` is the managed-entry boundary: it installs the current
Fiber before running its callback, so its callers are outside that new context.
The boundary requires its resolved body to match the original Fiber body parsed
directly from the same authenticated compiler JAR, with the same method flags
and the pinned production `PreOptimizingClassHolderSource` pass, bounded
instruction operands, phi inputs and normal control flow. The pinned body's
operandless NOPs retain their exact type, position and count. Empty,
altered, exceptional or unknown instruction bodies cannot establish that proof.
Other methods and overloads receive no such exemption. The independent walk
allows at most 65,536 methods and 262,144 combined call-site/caller-edge visits.
Incomplete metadata or an exceeded bound refuses compilation. Direct loops in
`@Unmanaged` classes are also excluded from instrumentation.

## Interpret a failure

Check the compiler diagnostic before changing a grant. The compatibility
report maps an unsupported calling context to `missing-runtime-port` and
an unresolved analysis to `unresolved-behavior`. Check the final caller
graph, including edges discovered when dependency analysis completes.
A JVM model run can exercise those decisions without invoking a guest.
Six signed calls reuse one node across two tenants, following two pre-entry
runtime-grant denials. The original 64 MiB memory, one-billion fuel, 4 MiB Java
heap and Java activation owner limits remain unchanged. Only monotonic clock,
wall clock and activation runtime authority are granted. Every actual call must
return the expected result and revision with a known outcome. Verify
that the caller has exited and physical owners are idle after each
call. Stop the node and the observation peer and check that the peer
received no requests.
