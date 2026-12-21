# Java activation fibers

Select `teavm-activation-fibers-v1` for the supported Java thread and
executor APIs. The TeaVM C backend represents logical threads as fibers
in the component. They share the guest's memory ceiling and the operator's
activation limits. A Java daemon thread still belongs to this invocation.
For project setup see [Java authoring](../component-development/java-authoring.md).

## Start and join a worker

The SDK-owned TeaVM compiler plugin reserves a shared-runtime task owner before
`Thread.start` queues its event. Actual thread completion settles that owner.
The original TeaVM continuation transformation saves GC roots and restores
current-thread identity. `isAlive` distinguishes an unstarted thread from a live
one; `join` loops after notifications, releases and reacquires the thread monitor,
and retains requested timeout and interruption behavior. Internal event deadlines
use monotonic time while ordinary application wall-clock reads remain wall time.

The compiler admits a worker before publishing its start event. If startup
fails before the hook accepts it, the runtime can release the reservation
after the host confirms settlement. An uncertain start retains the owner.
Avoid factories that override public `Thread.start()`. The selected port
can invoke that override even when a native JDK pool would use an internal
thread container.

## Executors and futures

The SDK class-library implementation supplies `Executors.newSingleThreadExecutor`,
`newFixedThreadPool` and `newCachedThreadPool`, including ordinary `ThreadFactory` overloads. Each pool
has its own FIFO queue and honors its requested parallelism with lazy Java worker
fibers. Submissions reserve executor, queued-work and pending-result records;
blocked future and termination waits reserve wait records. A cancelled running
future keeps its pending-result owner until the callable's physical `finally`
finishes. Completed results and returned queued tasks stay inside the accounted
Java heap. All logical ceilings come from the explicit host runtime configuration.

The activation-owned default `CompletableFuture` facility grows workers lazily
under those same task and queue ceilings. Its idle workers use untimed waits
and retire during root drain, leaving finite timer slots for application waits.
Explicit cached executors retain their standard 60-second idle expiration.

`FutureTask` supports runnable/callable construction, pending get, timed get,
completion/error/cancellation, readable result state, subclass `done` callbacks,
and protected `runAndReset` without completing a successfully reset future.
A callback runs outside the future's monitor, so another thread can read a
completed result while that callback blocks. `AbstractExecutorService` implements
standard submit, ordered `invokeAll` and first-successful-completion `invokeAny`.
Factories and class substitutions apply only to these exact standard classes;
application and library API references remain unchanged. TimeUnit conversions
saturate and finite waits preserve positive submillisecond timeouts. Duration
conversion truncates negative fractions toward zero; ChronoUnit conversion uses
the seven standard TimeUnit units. Cached workers retain their original host
ceilings and retire after an uninterrupted 60-second idle period.

The default and explicit-executor forms of
`CompletableFuture.delayedExecutor` share the activation's scheduler.
Every `execute` call starts its own delay. When the delay expires the
timer worker submits to the specified executor or to the default async
pool. Reusing the executor for a second submission starts a new delay.

`orTimeout` and `completeOnTimeout` act on the original future. The first
deadline that reaches a pending future supplies the exception or value.
Completion or cancellation withdraws outstanding deadlines. A repeated
scheduled occurrence retains its own accepted owner through cancellation
and settlement. See the [scheduler cases](../../.github/workflows/java-scheduled-development.yml).

## Wait, timeout and shutdown

The owned compiler hooks keep TeaVM's actual sleep and monitor continuations.
They reserve a single wait owner and, for a timed wait, a timer owner before
installing its maintained listener. The original callback resumes the Java wait
frame after monitor reacquisition. That frame closes the timer and wait owners
before returning or throwing to application code. Standard wait argument
validation precedes monitor ownership checks; interruption clears the current
thread's flag at the standard throwing boundary. Absolute deadlines saturate
without shortening a large requested timeout.

Each timed Java frame holds one host timer created through `timer-start`. Its
captured monotonic deadline also controls the maintained TeaVM queue entry.
The pump uses `timer-next` only for an exact queue-deadline match and keeps the
timer charged until the resumed frame confirms `timer-stop`. Unmatched queue
waits retain their separately charged `wait-for` path. The pump pairs a queue
delay with its first clock sample; the second sample still checks whether an
event is due.

Root completion closes independent admission, while accepted application threads
and running callbacks may still submit necessary continuations. Idle pool workers
remain available during that drain. Once no accepted application work remains,
the pump retires idle workers, executes their ordinary finally blocks, and settles
the executor owners. Starting retirement invalidates the queue delay calculated
before interruption, so the pump processes the newly offered worker callbacks
before parking. Explicit `shutdown`/`shutdownNow` and `close` keep their
standard rejection, queue-return, interruption and await-termination behavior.

If a call stalls after its entry point returns, check the accepted workers,
their pending results, timers and queue entries. A parked worker with no
known wake source prevents successful retirement. Inspect the logical task
and wait tokens separately from the native storage and component memory.
A result cannot release a still-running callback.

## Compiler diagnostics and measured construction

The compiler selects checkpoints from the application class files and
captured JAR closure. The trusted parser reads declared packages without
loading the application in the compiler JVM. The compiler records a bounded
source index and rejects ambiguous package and SourceFile ownership.
Loop headers use TeaVM's thread context switch. Class initializers and
explicitly unmanaged methods cannot assume arbitrary suspension. An
unbounded nonsuspendable poll needs a supported control-flow path.

If construction fails, identify which boundary rejected the input.

1. Check the JDK, TeaVM, C compiler and sysroot against the captured build
   inventory. Rebuild stale compiler inputs together.
2. Check the generated C and the measured core and component sizes.
   Generated methods with many handlers can dominate compilation. Inspect
   function limits separately from the guest's runtime heap.
3. Check WIT and public exports after component assembly. Use the
   [Java jobs](../../.github/workflows/java-guest-feasibility.yml) to
   distinguish compilation, resource conformance, provider and fiber checks.
4. For a runtime problem include a worker parked across collection, a
   capacity refusal and a fresh invocation. Check the objects retained by
   the suspended continuation as well as result values.

## Managed library initialization and exception handling

The [managed service option](../component-development/java-dependencies.md#managed-service-initialization)
lets a captured library initialize on the first guest thread that uses it.
A second thread waits for that initialization to finish. An interrupt during
the wait is restored on return. Recursive use by the initializing thread
does not restart the initializer. Other calls to a failed class see
`NoClassDefFoundError`. Each new Store begins with fresh class state.

When a generated method contains many exception handlers, saving the native
return point at every try block can dominate compilation. For the opt-in
profile, the [compiler](../../tools/java_guest/service_exceptions.py) recognizes
the pinned TeaVM output after preprocessing. It shares one return point per
invocation for methods with at least four eligible regions. A stack of tags
identifies the active tries. The original handler switches still choose the
Java catch clause. A miss continues at the next enclosing try. The generated
spill variables, GC root operations and call-site IDs remain in place.

The root array has fixed-size storage on the same native stack. Modified
registers and parameters are volatile across a nonlocal return. Recursive
invocations and resumed fibers get independent frames. Unknown handler IDs
or inconsistent nesting trap. This optimization does not intercept a
WebAssembly trap or imply that guest cleanup ran after an aborted call.

The asynchronous import path keeps the request byte array in the fiber
frame. The native bridge gets a pointer to its contents only for the
synchronous copy at the start of the operation. This lets collection move
the array while a wait is pending. The writer holds its resource borrows
until the call finishes and clears the array on close.

During construction, the managed profile applies the initial pattern with
the base `SimpleDateFormat` implementation, as on the JDK. Later calls still
dispatch to the subclass. Jakarta Mail relies on this distinction to
construct a formatter that rejects subsequent pattern changes.

## Standard Socket on a protected TCP endpoint

An ordinary Java dependency can construct `new Socket(host, port)` on the
activation-fiber I/O profile when the project declares the approved outbound
stream capability and the operator grants the TCP endpoint. The socket exposes
binary InputStream and OutputStream operations, bounded partial transfers,
read timeouts, EOF, half-close and close. A read deadline raises
`SocketTimeoutException` with its transferred-byte count. A refusal reports the
confirmed prefix and whether earlier operations may have reached the peer.
A socket permits one read and one write at the same time in 16 KiB windows.
A caller sharing a stream with another reader or writer waits on the socket
monitor before borrowing the connection. A queued reader's `SO_TIMEOUT`
includes its wait behind the first reader. Its platform thread retains its
interrupt status. Closing wakes queued callers, shuts down any active I/O and
waits for the original borrow to return before consuming the connection.

A client can also construct `new Socket()`, set `SO_TIMEOUT` and connect later
with `connect(address)` or `connect(address, timeoutMillis)`. The two-stage
client accepts canonical dotted IPv4 addresses under the base stream contract. `createUnresolved` produces
an unresolved address value. Connecting it raises `UnknownHostException` and
closes the socket before provider contact. A positive connect timeout applies
to the dial and leaves the configured read timeout intact. After a successful
connection, `isConnected()`, `isBound()` and `getPort()` retain their values
after close, as on Temurin 25.

For a two-stage hostname connection, declare both
`latent:network-named-ipv4/addresses@0.1.0` and
`latent:network-nonblocking/streams@0.2.0` alongside the original TCP contract.
The operator grants `resolve-ipv4` and the required stream operations for the
hostname and port. A resolve followed by a connect consumes two outbound
requests from the same activation budget. Constructing `InetSocketAddress(hostname, port)` then looks
up the permitted IPv4 address. The address retains the supplied hostname and
an opaque host reference. `Socket.connect(address)` uses that reference even
when the address compares equal to a separately constructed numeric endpoint.
A positive connect timeout covers the original attempt and its readiness wait.

A denied lookup produces an unresolved address. Explicit
`InetSocketAddress.createUnresolved` skips the lookup. Connecting either
unresolved value raises `UnknownHostException`. Named IPv4 TCP does not
grant a general DNS resolver, IPv6 or service-name lookup. For certificate
verification review the separate [JSSE selection](../../sdk/java-guest/README.md#guest-tls-with-jsse).
