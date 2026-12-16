# Use the default .NET HTTP handler

For a dependency that constructs `new HttpClient()`, the NativeAOT compiler
composes the WASI HTTP implementation with the typed LSF streaming provider.
This also supports selected [Flurl and Refit clients](dotnet-published-http.md).
An application does not need to inject a handler. Grant the exact method,
destination and path to the publication.

## Declared authority and exact composition

The compiler selects support from the parsed authoritative application WIT and
the actual emitted NativeAOT component graph. Retained WASI HTTP imports alone
grant no network authority. All final LSF imports must belong to the declared
application imports; ambient WASI imports must be eliminated by exact component
composition and rejected by ordinary host admission if any survive.

| Source declaration and emitted graph | Adapter | HTTP behavior |
| --- | --- | --- |
| `latent:clock/monotonic@0.1.0` | `closed` | Exact retained HTTP interfaces return `http-request-denied`; closed streams return their actual `closed` state; filesystem operations return `not-permitted` |
| Clock plus `latent:runtime/activation@0.1.0` | `runtime` | The same HTTP denial, plus activation-owned canonical timer readiness |
| Clock plus direct generated `latent:http/streaming@0.3.0` calls without activation | `closed` | Generated typed SDK calls remain independently admitted; retained WASI HTTP interfaces still deny default BCL requests |
| Clock plus activation plus typed HTTP, without both emitted WASI HTTP interfaces | `runtime` | Generated typed SDK calls remain independent of the default BCL adapter |
| Clock plus activation plus `latent:http/streaming@0.3.0`, with emitted `wasi:http/types@0.2.0` and `wasi:http/outgoing-handler@0.2.0` | `http` | BCL HTTP operations use independently admitted typed HTTP calls and owned upload, body and chunk resources |

The full HTTP profile requires all three exact declared imports and both actual
outgoing WASI HTTP interfaces. Preflight validates declarations without selecting
the BCL HTTP adapter from absent compiler output. Existing generated streaming
SDK fixtures need no activation declaration to preserve their direct typed calls.
A grant for
`latent:network/streams@0.1.0` cannot enable the default HTTP backend. Unknown WASI
interfaces, changed interface versions and undeclared emitted LSF imports fail
selection. Exact function and resource shapes still require actual composition
and the frozen host-ABI compatibility checks.

Check `runtime-profile.json` in the build for the selected adapter, declared
and emitted imports and the raw component. The installer builds each adapter
from pinned Rust inputs. The build rechecks the recipe after compilation.
At admission, the host enforces the actual imports and grants.

## Ownership and readiness

The guest bridge retains original typed import futures until their actual
completion or destruction. A bounded activation-local canonical waitable set
uses the pinned wit-bindgen 0.62 task ABI. Polling one completed resource keeps
other pending calls owned; disposal cancels the exact original subtask. It never
retries an accepted request or creates a replacement activation budget.

Only successful completion of `wait-for` makes a timer ready. Cancellation,
revocation and failed waits cannot become elapsed time. Nonblocking response and
body operations can remain genuinely incomplete. Only verified typed HTTP EOF
becomes the closed input-stream state that the BCL reads as EOF. Pending,
truncated and failed reads keep their error behavior. The same WASI IO resource
identities are shared by the BCL, HTTP bodies and closed compiler support.

Finite guest limits are 64 simultaneously live resource/metadata owners, 32
tracked operations, 64 canonical waitables, 32 headers / 8 KiB header storage,
16 KiB body chunks and 1 MiB request bytes. These limits supplement the original
Wasm memory ledger and independently narrower host/provider limits. They are
not a physical native-memory measurement. Original host reservations remain
charged through actual physical future/socket destruction.

## Request and response behavior

The bridge supports the seven methods in the typed HTTP capability. Host,
framing, credential, hop and content-encoding headers remain provider-controlled.
Content type, known body length and idempotency key use their existing typed
request fields. Unsupported request options return configuration errors.
The provider uses identity encoding. Do not rely on automatic decompression,
redirects, proxy settings, cookies or machine trust. Review the
[HTTPS checks](../testing/dotnet-https-libraries.md) for a TLS endpoint.
For synchronous requests see [HttpClient.Send](dotnet-wasi-synchronous-send.md).

A response body can outlive receipt of its headers. Dispose the response
even when the caller rejects a status code or stops reading early. The
opaque WASI `future-trailers` resource keeps its original body live. The
compiler cannot invent observable trailer values or a successful drain.

## Failure and retry

Original host failure categories remain sticky on the exchange. Local body or
protocol faults after a started import keep conservative uncertainty and abort
that exact owner. The WASI error
enum distinguishes denied requests, DNS failure and incomplete response and
carries `latent-http-*` markers in `internal-error` for the remaining typed
categories, including uncertainty. The original pinned BCL's `ErrorCodeToString`
discards that payload. The captured compiler now derives a private copy of its
exact WASI `System.Net.Http.dll` using the already locked ILLink Mono.Cecil
assembly. The tool preserves only ten finite adapter-owned categories as
`INTERNAL_ERROR:latent-http-*`; arbitrary, malformed or sensitive payloads retain
`INTERNAL_ERROR`. All other variants keep their original conversion.

Exercise body length mismatches, unsupported trailers and cancellation while
a response is pending. A disconnected peer may have accepted a POST before
the client saw an error. Reconcile the remote outcome before retrying.
A library call is immediate. The [transaction profile](../component-development/transactional-authoring.md)
uses a separate intent for supported post-commit delivery.

See [library response cases](dotnet-published-http.md#check-the-failure-path),
[mixed content and tenant isolation](../testing/dotnet-http-mixed.md)
and [managed tasks](../component-development/dotnet-task-runtime.md).
