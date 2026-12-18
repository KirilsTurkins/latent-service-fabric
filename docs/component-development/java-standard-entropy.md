# Java bounded standard entropy

The `lsf.java.bounded-entropy.v1` port installs SDK-owned method bodies
on the pinned TeaVM standard `java.security.SecureRandom` class. Ordinary
application and dependency imports stay unchanged. The compiler verifies the
original class layout, preserves the original model and SDK template owners,
and rejects an unknown or repeated replacement. Caller package names do not
select compatibility.

The normal captured WIT must declare `latent:random/random@0.1.0`; the operator
must separately supply its approved provider, binding, policy and finite budget.
The port adds no import or grant. Without the declaration, a nonempty read throws
`ProviderException` with `bounded-entropy-capability-not-declared`. The compiler
does not retain the C backend's deterministic `Random` fallback for SecureRandom.

| Standard API | Finite behavior |
| --- | --- |
| Default constructor | No entropy read or build-time initialization. |
| `nextBytes`, `generateSeed`, static `getSeed` | At most 4096 bytes per call from the declared bounded entropy provider. Empty reads require no host call. |
| `nextInt`, `nextLong`, `nextBoolean`, `nextFloat`, `nextDouble` | Ordinary numeric distributions consume the same provider through the standard virtual methods. No SDK random seed or shared generator is retained. |
| Provider errors | Invalid length, exhausted budget and unavailable source throw distinct `ProviderException` codes. Failed reads preserve the caller's buffer; temporary provider bytes are wiped. |
| Algorithm selection | `getAlgorithm()` reports `LSF-BoundedEntropy`; `getInstance` accepts that exact name. Other named algorithms fail with `NoSuchAlgorithmException`. |
| Caller seeds / reseed | Seeded construction, byte seeds, nonzero long seeds and reseed throw `UnsupportedOperationException`. A zero long seed has no effect, including the superclass-construction call. |
| Provider registries, parameter objects, arbitrary algorithms, serialization and other unlisted APIs | No compatibility claim; ordinary compiler diagnostics remain authoritative. |

Negative seed lengths and null buffers retain their standard argument failures.
No partial output, uncharged worker, entropy handle, application-owned entropy
source, ambient OS import or filesystem fallback is installed. Entropy bytes
are acquired during invocation; compiler analysis loads only verified tooling
models and does not execute application or provider initialization. Runtime
clock support remains independent of application entropy authority.

Account for the implementation behind each standard call. In the pinned TeaVM
model, `RandomGenerator.nextBoolean()` delegates to `nextInt()` and consumes
four bytes. The numeric test sequence consumes `4 + 8 + 4 + 3 + 8 = 27` bytes.
Use the JDK to check returned values and argument handling. Use the guest
provider counters to measure consumption.

The [signed Java checks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/38925592063/job/117056182241)
exercise 12 invocations against the system entropy provider. They check
generated-byte counters, per-call and per-activation limits, unchanged
buffers on failure, fresh statics and retirement of the original owners.

The supported and narrowed API behavior is described against the
[JDK SecureRandom contract](https://docs.oracle.com/en/java/javase/25/docs/api/java.base/java/security/SecureRandom.html)
and the pinned
[TeaVM class library](https://github.com/konsoletyper/teavm/blob/0.15.0/classlib/src/main/java/org/teavm/classlib/java/security/TSecureRandom.java).
