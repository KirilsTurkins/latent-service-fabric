# Buffered Fetch with the streaming HTTP interface

The profile `lsf-fetch-buffered-v1` installs `fetch`, `Request`,
`Response` and `Headers` before application and dependency module initialization.
It is selected automatically when the project explicitly selects
`spidermonkey-activation-promises-clocks-imports-v1` and its WIT world imports
`latent:http/streaming@0.3.0`. Dependency coordinates and catalogue entries do not
select the backend. The ordinary synchronous profile is unchanged.

Use the existing [captured npm workflow](typescript-dependencies.md) and
[source-owned runtime inputs](typescript-import-runtime-candidate.md). Declare
the typed capability in the application's ordinary WIT world:

```wit
import latent:http/streaming@0.3.0;
```

Application and dependency code then use the global APIs directly:

```ts
const response = await fetch('https://api.example.test/items');
if (response.ok) return await response.json();
throw new Error('HTTP status ' + response.status);
```

The operator must separately install streaming HTTP and grant the exact
destination, method and path. Runtime selection, declarations and generated
requirements grant no authority. No application transport, executor or polyfill
is required by this source path. A missing grant/provider remains an actual
typed provider failure, with no socket fallback.

For access to the observed HTTP reason phrase, select the
[phase timing interface](typescript-fetch-profiles.md#select-the-phase-contract-for-a-new-project).
The following limits apply to the streaming interface.

## Finite API boundary

| Surface | Behavior |
| --- | --- |
| `fetch` | Real Promise over async typed open/write/finish/read calls. Resolves after the complete bounded body, including for HTTP 4xx/5xx. |
| `Request` | Absolute HTTP(S) URLs without embedded credentials; fragments removed; GET, HEAD, POST, PUT, PATCH, DELETE and OPTIONS. A body is forbidden on GET/HEAD. |
| Bodies | Null, UTF-8 strings, ArrayBuffer, ArrayBuffer views and native URLSearchParams; input bytes copied, including view offsets. Null bodies stay unused; non-null bodies are one-shot. |
| Consumption | Buffered `text`, `json`, `arrayBuffer` and independent buffered clones. JSON parsing errors stay parsing errors. |
| `Headers` | Records or iterable pairs, case normalization, validated names/values, duplicate combination, sorted iteration, get/set/append/delete/forEach. Fetched response headers are immutable. |
| Media/idempotency | Content-Type and Idempotency-Key map to the existing dedicated typed metadata. An idempotency key grants no retry. |
| HTTP failures | HTTP status remains a response; transport rejection retains the original error as `cause`, and `uncertain` remains explicit. |
| Redirects | At most five GET/HEAD follow-ups, each a new authorized/charged call; cross-origin follow-ups remove every guest header. No mutation redirect/replay. |
| Abort | Each Request and clone owns a native dependent signal, preserving the original reason without sharing signal identity. An already-aborted signal makes zero calls. Later abort rejects and prevents further transfers after the pending call settles; accepted work retains capacity until cleanup. |

Request body replacement follows the [Fetch Standard's constructor order](https://fetch.spec.whatwg.org/#dom-request): an explicit non-null body supplies fresh bytes even when the input Request was consumed. It leaves the input body unchanged. Without a replacement, a successful construction transfers the unused input body exactly once. Rejected construction, including a GET/HEAD body, does not consume an otherwise unused input. A null or omitted replacement cannot revive a consumed body. Cloning still rejects a used body.

Native `URLSearchParams` bodies use the [Fetch Standard's body extraction](https://fetch.spec.whatwg.org/#concept-bodyinit-extract): the existing runtime's native URL-encoded serializer supplies the bytes, with duplicate/order, space/plus and UTF-8 encoding retained. Request and Response constructors copy the encoded bytes immediately; later parameter mutation cannot change a request or clone. An absent Content-Type becomes `application/x-www-form-urlencoded;charset=UTF-8`; explicit media types are preserved. The original 1-MiB ceiling applies to the encoded bytes, and upload chunks remain at most 64 KiB. GET/HEAD still reject even an empty non-null form body. Body extraction does not call an overridden per-object stringifier/iterator or accept a forged tag, and adds no method/destination authority, retry or replay. This is a finite body-type source/reference control, not emitted-component, native URL implementation or signed POST qualification. Streaming, FormData and Blob remain unsupported.

Ordinary encoding, copied-body consumption and media types have Node reference controls. The internal-list control follows the Fetch Standard separately: Node 24.19.0 calls an overridden per-object stringifier, while this profile uses the captured native serializer.

`Headers` accepts two-item iterable pairs as well as arrays and records. Omitted
or undefined initialization creates empty headers; null and other primitive
initializers reject. A pair must contain exactly two items: the profile stops
at a third item and closes the active iterators instead of consuming an unbounded
malformed pair. Iterator errors retain their identity, and profile-limit failures
also close the outer iterator. Focused Node reference and typed-adapter controls
cover this constructor boundary; signed component qualification remains separate.

The source profile caps each buffered body at 1 MiB, each transferred chunk at
64 KiB, headers at 64 entries/32 KiB, URLs at 2048 characters, and outstanding
operations at 16 per fresh activation. The guest heap, original deadline and
provider limits remain additional bounds; these constants are not measured
native/kernel memory reservations. Response buffering retains the incoming
parts and combined/copied buffers inside the charged guest heap.

The typed streaming provider never redirects automatically. The fetch layer
does not retry connection or mutation failures. A library may issue additional
calls; each is independently authorized and charged. Cancellation, a read error
or local close cannot establish remote rollback. Abort rejection keeps the
original reason identity and must not be interpreted as proof of no dispatch.

The wrapper copies materialized chunks into independent guest-owned buffers
before dropping their canonical owner, and drops the body after
EOF/error and an unconsumed upload after failure. Finish consumes an upload
before its possibly failing call; it is never dropped again. Cancellation does
not drop a resource during an outstanding borrow. Aborted operations continue
their registered cleanup after public Promise rejection, retain their place in
the 16-operation bound, and cannot create new transfers or redirects.
Terminal traps and expired roots still require the runtime/provider's actual
Store-destruction and quarantine mechanisms; native wrapper tests cannot qualify
those mechanisms.

## Explicit unavailable behavior

This buffered profile is not a browser or Node environment. Non-null `.body`
stream access, Blob/FormData bodies, stream readers, tee, streaming uploads,
and `getSetCookie` reject explicitly.
Fetch resolves after complete buffering, so it does not expose header-first
resolution or network backpressure to application readers. The typed contract
has no HTTP reason phrase: fetched `statusText` throws a technical unsupported
error rather than inventing one. Constructed responses preserve their supplied
status text.

Only the default `cors` mode is accepted; it supplies no browser-origin/CORS
enforcement. There is no ambient cookie jar, authorization, proxy, cache or
connection state. `credentials: 'omit'` and the default `'same-origin'` therefore
send no guest ambient credentials. Explicit protected provider credentials remain
operator-owned at each separately authorized destination. Credential/framing
headers, including Authorization, Cookie, Host and Content-Length, are rejected
before contact instead of being silently removed or forwarded.

Non-default cache/referrer/integrity/keepalive/duplex settings, credentials
`include`, other modes and unknown RequestInit fields reject explicitly.
`redirect: 'manual'` can produce an ordinary non-redirect response, but encountering
a redirect rejects because the typed API cannot express an opaque-redirect
response. `redirect: 'error'` rejects at a redirect too. Mutation redirects reject
after the original response, preserving the fact that the original mutation may
already have occurred.

Snapshot-time network use fails before Promise or provider work is admitted.
Pure `Headers`/`Response` construction and global API lookup are available for
module initialization. Top-level `new Request(...)` remains unsupported: every
Request creates a dependent native AbortSignal, whose mutable listener/weak-link
graph requires invocation admission. The engine refuses that graph while Wizer
creates a shared snapshot; the Fetch construction fixture must not bypass or
weaken this refusal. Request construction is exercised inside the async export
instead. Arbitrary Request-constructing dependency initializers are therefore
still an unmet #691 compatibility boundary. No request, credential, active
Promise or live host resource enters the initialized component snapshot. Each
invocation receives fresh mutable module/client state.

## Synthetic response construction

`new Response(body, init)` accepts a null or omitted initializer, reads its
`status` property once, and applies Web IDL unsigned-short conversion before
the Fetch 200–599 status check. The typed HTTP provider remains separate: a
malformed provider status is rejected rather than coerced into another status,
and the acquired body owner is disposed. Source controls compare ordinary cases
with Node 24.19.0 and use the Web IDL rule for negative modulo and BigInt, where
that Node version differs. These controls are not signed component qualification.

For the selected body types, `new Response` and `Response.json` convert
`ResponseInit` members in Web IDL order: `headers`, `status`, then
`statusText`. Header values become ByteStrings during conversion; status and
reason-phrase checks, header syntax and pair-length validation follow later.
The converted header values are captured before later getters can mutate the
input. `Response.json` converts its initializer before serializing its value.
The sequence converter caches each iterator's `next` method and does not close
the iterators when conversion fails. Node 24.19 rereads `next`; Web IDL is the
reference for that edge case. Node also rejects null for `Response.json`'s
initializer, although Web IDL treats it as an empty dictionary.

The temporary converted header snapshot is limited to 16,448 record fields and
1,081,344 normalized name/value characters. Sequence initializers retain the
existing 64-pair bound; a malformed pair is converted through at most 64
elements before refusal. A valid final list within the existing 64-name and
32-KiB limits fits the snapshot bounds: every duplicate contributes at least
two separator characters to the final list, while each valid name is at most
64 characters. Leading and trailing spaces and tabs are removed before the
snapshot count. Oversized malformed input can therefore refuse before later
initializer members are read. Enumerable Symbol record keys and non-ByteString
values also refuse during conversion. The record's own-key enumeration and the
snapshot's extra allocations remain subject to the original guest-memory limit;
no engine backing-store or physical-retirement measurement is implied.
Unsupported BodyInit types still refuse, and their exception precedence against
initializer getters is not qualified by this control.

## Synthetic response factories

The buffered profile supplies `Response.error()` and
`Response.redirect(url, status = 302)` from the automatically installed Response
class. These are pure response constructors: they contact no provider, follow no
redirect and confer no request authority. `error()` produces status 0, type
`error`, an empty immutable header list and a null body; public `new Response`
still requires status 200 to 599 after conversion. Both factory results and
their clones retain the immutable header guard. Reading a null body returns
empty bytes/text without marking it used; parsing that empty text as JSON still
rejects.

`redirect()` accepts strings and objects with a string-returning `toString()`,
including a URL object supplied by a compatible selected library. It supports
absolute HTTP(S) URLs under the existing 2048-character
serialized URL bound. It preserves the serialized Location, including its
fragment, and accepts only redirect statuses 301, 302, 303, 307 and 308 after
[Web IDL unsigned-short conversion](https://webidl.spec.whatwg.org/#abstract-opdef-converttoint).
There is no ambient base URL or non-HTTP redirect profile. The object has a null
body, empty response URL, `redirected: false` and type `default`, as prescribed
by the [Fetch Response factories](https://fetch.spec.whatwg.org/#response-class).
It does not enable manual/opaque redirect responses or change fetch's existing
bounded follow policy, credential stripping, grants or uncertainty behavior.
A provider failure remains a rejected fetch Promise, never a fabricated success
or an automatic `Response.error()` return.
