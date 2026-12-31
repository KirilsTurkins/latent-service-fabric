# Check Java HTTP progress and cancellation

Run `python3 -B -m unittest tools.tests.test_java_http_fibers` for source
and controller checks. For the live cases use the
[HTTP fixture](../../examples/java-http-fiber-lifecycle) with the
`teavm-activation-fibers-io-v1` runtime. The fixture uses ordinary
`http-request:6.0`. It relies on the [selected HTTP adapter](../component-development/java-httpurlconnection.md)
and [activation scheduling](../runtime/java-activation-fibers.md).

On Linux, use the pinned JDK, Gradle, Rust and WASI SDK from the
[Java workflow](../../.github/workflows/java-guest-feasibility.yml).
Set `WASI_SDK_PATH` to the SDK root and choose a fresh output directory
outside the checkout. For example, run the signed fiber cases with

```bash
python3 -B tools/qualify_java_http_fibers.py \
  --wasi-sdk "$WASI_SDK_PATH" --output "$RUNNER_TEMP/java-http-fibers"
```

The phase, mixed, late completion and public provider checks use the same
two arguments. Each builds the CLI, node, signer, contract reader and packager
from this checkout and checks their identities again after the signed calls.
For the public provider on GitHub, select `java_http_spi` in the Java workflow.
The public client reads the response through its normal text decoder.
The fiber compiler reuses the class library's six fixed character sets for
both managed and ordinary calls. It keeps the original name validation and
unknown-charset error without initializing a mutable lookup table.

## Hold a request while another worker runs

Use actual peer events for the following checks.

1. An ordinary child Thread waits for HTTP headers while a Timer fires and a
   sibling HTTP call completes. The result checks root/child ThreadLocal values.
2. An independent single-thread executor finishes an HTTP call while another
   executor remains blocked after the first five bytes of a streamed body.
3. The root computes its return value before its accepted child completes. The
   invocation process and physical activation must remain owned until the peer
   releases the child's headers, and the returned counter must still be zero.
4. An uncaught Java root exception drains the accepted child before becoming a
   trap. This exercises the existing exception path; it does not claim that
   arbitrary native traps execute Java finally blocks.
5. One explicit cancellation is acknowledged only after a real pending request
   and charged activation have been observed. An uncertain cancellation is never
   replayed.
6. A narrowed 3,000 ms root deadline expires with a held request, before the
   unchanged HTTP grant's 5,000 ms ceiling. Cold preparation must not substitute
   for the required actual pending-request witness.
7. A narrowed 100,000,000-fuel terminal trap occurs with pending HTTP, bypassing
   guest cleanup. Exact fuel consumption and elapsed time below the original
   HTTP ceiling are required; failure to reach the peer is a failed control.

Invoke again on the same cell after each interruption. Confirm fresh static
state, the expected response, no foreign tenant contact and release of
the original provider owners.

## Read and dispose bodies

The [mixed body cases](../../tools/qualify_java_http_mixed.py) set narrower
provider limits than the generic compiler profile. Check the original
request and response ceilings on the configured provider.

source-bound in [the two-client report](java-published-http.md).

One fresh project uses normal declaration, pinned Gradle resolution, exact
captured-graph review and SHA-256 CAS. Its SDK and activation WIT bytes come
unchanged from the captured SDK. After acquiring one pinned compiler cache,
the component build uses the normal read-only/offline compiler-cache path and
the explicit existing fiber-I/O profile. A normal signed package is admitted
and deployed; no application-supplied LSF transport or scheduling hook is used.

The seven primary controls require actual peer gates, not an already-completed
future or a modeled scheduler:


## Distinguish cancellation from physical release

The [late completion check](../../tools/qualify_java_http_late.py) holds
a real response after five bytes. Run it with a single-thread executor and
with `CompletableFuture.supplyAsync`. Call `cancel(false)` while the read
is pending. The caller observes `CancellationException` while the callable
still owns its result. Release the peer and observe actual callable exit and
retirement. This checks late work in a live activation. Nothing schedules a
callback into a retired Store.
