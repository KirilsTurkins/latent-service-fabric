# Accepted late facility callbacks in Java and .NET

A callback that already entered must complete its supported resource, clock,
entropy and logging work after an ordinary cancellation/disposal request. The
root joins that work before the activation physically retires. This does not
claim callback execution after Store destruction, an asynchronous console flush
queue, native threads, or whole Java/.NET runtime qualification.

Java uses an ordinary one-shot `TimerTask`, two independent classpath streams
from an outside transitive JAR, and a monitor rendezvous. The root observes the
entered callback, requires `TimerTask.cancel()` to return false, cancels its
Timer, then releases the callback. The callback checks its separate ThreadLocal,
finishes both streams and immutable UTF-8/NUL/empty resources, reads monotonic
and wall clocks, draws eight SecureRandom bytes, closes the readers and emits
one synchronous PrintStream marker. The root joins its finally notification.

.NET uses an ordinary one-shot `Timer` and two manifest-resource streams from
an outside transitive package. Its entered callback requests its own
`DisposeAsync()` and requires the returned ValueTask to remain incomplete.
It finishes the resource/clock/RandomNumberGenerator work, emits one ordinary
Console marker, executes finally, and supplies the actual disposal Task to the
root. The root joins both the callback completion and that exact disposal Task.
AsyncLocal flows through the ordinary captured ExecutionContext.

## Check the lifecycle

Build the captured project offline and sign the component. Use two separately
authorized tenants in the same execution cell. If you prepare a release before
invoking it, verify the exact tenant and publication and expect
`executionAuthorized: false`. Preparation grants no runtime access.

Check rejection with a missing grant and a foreign credential before trying
the late callback and a fresh invocation for each tenant. Verify the exact
resource bytes, completion marker and charged log bytes. Wait for guest,
cell, cleanup and provider owners to retire between calls. Verify clean
node shutdown and zero peer contacts. Compare JDK or CLR reference behavior
separately from execution on the signed guest.
