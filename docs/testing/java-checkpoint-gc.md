# Java collection across parked continuations

Use the [fiber runtime](../runtime/java-activation-fibers.md) when a Java
dependency may park with live references. A parked continuation has to
keep its live roots without retaining unrelated garbage. The
[collection fixture](../../tools/java_checkpoint_gc_fixture.py) checks
both properties while a parent and a child take turns running.

Run the [collection workflow](../../.github/workflows/java-checkpoint-gc.yml)
on the revision under test. It builds the native tools from source and runs
the completed-thread checks after the collection checks. The separate
[compiler workflow](../../.github/workflows/java-checkpoint-context.yml)
exercises the original and patched JVM compiler on the same inputs.

## Observe collection

1. Have the child keep primitive and reference arrays, an object, a caught
   exception and a thread-local value across an ordinary monitor wait.
2. After the wait releases the monitor, let the parent reacquire it and
   request collection. Observe a newly unreachable object through a weak
   reference. A call to `System.gc()` alone cannot establish that the
   collector reclaimed the object.
3. Wake the child, then let it request another collection while its parent
   is parked inside a library call. Check each thread's original object
   identities, array contents, exception and `ThreadLocal` value after
   resumption.
4. Repeat on a fresh Store and a second tenant. Check fresh static state,
   actual task retirement and the original heap budget.

The weak observers must remain reachable without creating another strong
reference to the objects under test. Avoid manual weak clears, collection
retries and allocation-pressure loops. For scheduler progress, also check
[compiler checkpoints in captured dependencies](java-dependency-checkpoints.md).
A successful monitor handoff cannot establish that the collector ran.

## Diagnose a failure

Compare the captured Java sources with the generated continuation and
GC root operations. Check monitor ownership and the saved thread identity
across a yield. A native JDK comparison establishes the ordinary Java
result. The TeaVM guest must also pass through compilation, signing,
admission and the selected node's memory and task limits.
