# Ordinary Java classpath resource conformance

The maintained [greeting](../../examples/java-resource-conformance/Capsule.java)
uses two real local JARs absent from the dependency catalogue. The parent calls
the transitive child through unchanged Java code. Normal `add-local`, resolve,
exact lock review and content-addressed capture bind both archives and the
child's resource entries. The original source, class and JAR directory is then
removed. The component is built offline against the verified compiler cache;
the application needs no resource callback or custom runtime bridge.

The child uses ordinary `Class.getResourceAsStream` and
`ClassLoader.getResourceAsStream` for UTF8 text containing NUL, opaque binary,
an empty file, a missing name and independent stream positions. Closing one
stream must preserve the other. These are fresh `ByteArrayInputStream` values;
their standard close method need not invalidate the closed stream. An
application-declared Unicode logical path is tested separately. The captured
JAR archive path grammar remains unchanged; no wider archive-name acceptance is
implied. A null name must preserve `NullPointerException`.

The same ordinary export returns `System.currentTimeMillis()` and two ordered
`System.nanoTime()` longs as decimal strings. The wall value must exceed32 bits
and lie between host observations. The monotonic origin is activation-local;
the receipt states whether the actual sample exceeds32 bits, without pretending
a short activation demonstrates a long interval. No sleep, test clock or host
override is added. The existing int64 producer mapping and millisecond wall
resolution are preserved. The
[existing .NET wall observation](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-utc-resource-control-2026-10-12.json)
already records full-width ticks and Unix milliseconds and is not rerun here.

The resource check takes the authenticated native tools and four companion
components from the same Java workflow. It compiles a fresh greeting, runs
the 29 standard calls and adds ten data, clock, trap and recovery calls.
Keep the CPU and memory bounds and the separate CLOCK grant. The calls
must create no outbound requests, log entries or effects. Check physical
retirement and zero active provider owners after each call.

Run the finite source controls with:

```powershell
python -B -m unittest tools.tests.test_java_resource_conformance -v
```

These controls inspect the source and build inputs. The
[signed node checks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39383037165/job/118496297846)
also verify the seven data results, check an explicit trap and repeat the
binary read in a fresh activation. Check both clock readings as 64-bit
values. Wall time must fall in the recorded host interval and monotonic
time uses the activation's own origin. Keep the compiler warm-up greeting
separate from the component that ran.

For concurrent callbacks and cancellation behavior, see the
[Java runtime guide](../runtime/java-activation-fibers.md).
