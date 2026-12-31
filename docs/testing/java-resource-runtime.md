# Java resources retained by ordinary timer callbacks

The [resource fixture](../../examples/java-resource-runtime) uses
`teavm-activation-fibers-io-v1`. Its greeting export must be an
`async func` so the root can wait for a pending import. See
[host imports](java-fiber-host-io.md) for the entry contract.
An application calls an outside parent JAR, which depends on a second resource
JAR. The normal add-local, resolve, exact review and CAS path captures both JARs
and their UTF-8/NUL, binary and empty data before the originals are removed.

Ordinary `Timer`/`TimerTask` callbacks retain independent standard classpath
streams. One callback must wait on a monitor until its sibling enters. Root and
callback `ThreadLocal` values remain distinct. The callbacks read standard
clocks, draw eight bytes through `SecureRandom`, and use `PrintStream` logging.
The secure API requires the existing `RANDOM.bytes` operation, not the unrelated
scalar `u64-value` operation. Each standard facility still requires an explicit
declaration and operator grant. This fixture supplies no SDK executor, logger,
entropy callback or manual task pump.

## Check a joined call

Start with `python3 -B -m unittest tools.tests.test_java_joined_owners`
to check the ownership rules. For a signed execution, follow the
[fixture's call sequence](../../tools/qualify_java_resource_runtime.py).
Retain the same application, JARs, WIT and grants across positive cases.
The programme has eleven joined calls and two missing-runtime denials.
It includes overlapping callbacks, clear, a root trap, caught callback error,
accepted-root timer cancellation/deadline and fresh same/foreign-tenant reads.
In the caught case check the exact exception class and resource recovery.
Do not infer a root trap from an uncaught `TimerTask` exception.
Before cancellation/deadline, a fresh fixed native record must prove either
accepted timer-to-`begin_wait`, or the original `wait-for` future returning
`Poll::Pending`. All five physical guest owners and current provider charges
remain mandatory. Audit loss/refusal is never positive barrier evidence.
The fixture limits tasks, executors, queue entries, waits, timers, results
and native owners to 8, 2, 8, 16, 8, 8 and 8 respectively. It also limits
memory to 64 MiB, fuel to one billion and log output to 256 bytes.

## Diagnose a changed stream

Each open creates a fresh array. The compiler-owned
`ByteArrayInputStream` subclass copies before advancing, rejects negative
lengths without changing position and bounds the count before addition.
Check subsequent reads after a range failure. Test maximum, zero and
bounded lengths, synchronization of `readAllBytes` and the final EOF.
Keep the pinned class-library JAR and inherited methods unchanged.

Use the [late callback checks](java-dotnet-late-facilities.md) for
completion after an ordinary cancellation or disposal request.
## Published Java line readers

The synchronous Java SDK implements both legacy `String(byte[], int)` constructors, including the offset/count overload. Eclipse Angus Mail 2.0.5 still uses the four-argument overload when `LineInputStream` decodes an 8-bit reply. The conversion takes the low eight bits of the high-byte argument and the unsigned low byte from each selected array element. It validates the range before copying and preserves the JDK exception order.

`System.getProperties()` exposes the activation's mutable property table. `System.setProperties(p)` replaces that table and `System.setProperties(null)` restores the guest defaults on the next access. The target directory properties evaluate to `/tmp` and `/`. Access to filesystem objects continues through the closed filesystem profile.

On Linux, `python3 -B tools/qualify_java_angus_reader.py --native DIR --wasi-sdk DIR --output DIR` builds the ordinary external Java application. Supply the five native binaries and pinned compiler tools used by the `Published Java line reader` workflow. The command compares the original four reviewed JARs on the reference JDK, publishes the resulting component in two tenants, and checks grants, cleanup and the signed return values.

Check CR, LF and CRLF, embedded bytes 0, 128 and 255, EOF, array slices
and property replacement. For an actual mail client, follow the
[managed service profile](../component-development/java-dependencies.md#managed-service-initialization)
and [SMTP exchange](outbound-stream-conformance.md#reading-the-approved-profile-results).
