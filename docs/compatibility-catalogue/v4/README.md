# Library compatibility observations

This versioned catalogue records finite historical observations. It grants no
authority and does not control dependency resolution, builds or admission.
An absent entry means untested. Entries do not certify a package or transfer
results to another graph, configuration, compiler, engine, runtime or backend.

| Language | Package | Status | Exercised surface |
| --- | --- | --- | --- |
| java | com.github.kevinsawicki:http-request:6.0 | tested-default-path | Plain HTTP URLConnection default factories, parsed bodies and finite owner retirement |
| typescript | node_modules/ky | tested-default-path | Ky 2.2.0: ordinary global fetch, parsed JSON and finite phase lifecycle |
| typescript | node_modules/wretch | tested-default-path | Wretch 3.0.9: ordinary global fetch, parsed JSON and finite phase lifecycle |
| typescript | outside-fetch-phase | tested-default-path | Outside developer-owned Wretch consumer: ordinary global fetch, parsed JSON and finite phase lifecycle |
| go | github.com/dghubble/sling | tested-default-path | Ordinary default net/http client, parsed domain JSON and finite two-tenant lifecycle |
| go | github.com/carlmjohnson/requests | tested-default-path | Ordinary default net/http client, parsed domain JSON and finite two-tenant lifecycle |
| dotnet | flurl.http | tested-default-path | Ordinary default HTTP transport with parsed domain/status bodies and finite cancellation/retirement |
| dotnet | refit | supported-ordinary-configuration | Ordinary default HTTP transport with parsed domain/status bodies and finite cancellation/retirement |
| c | src/libfetch/fetch.c | supported-ordinary-configuration | FreeBSD libfetch metadata, ranges, conditional requests and bounded response handling through the maintained typed HTTP profile |
| rust | waki | tested-default-path | waki over WASI HTTP in an ordinary captured Cargo application with two independent worker pools |
| rust | golem-wasi-http | tested-default-path | golem-wasi-http over WASI HTTP in an ordinary captured Cargo application with two independent worker pools |

## com.github.kevinsawicki:http-request:6.0

Entry identity: `sha256:141b833bc2c6da263c63513067b707261c96adeb9bb276086651a74c4d882095`.

Observed:
- Thirteen signed/admitted cases passed through ordinary client factories and the typed HTTP provider.
- Eleven primary peer contacts, one mutation and no secondary contact; node and peer cleanup retained.
- The exact original JAR is captured; deterministic classpath selection and compiler-owned platform substitutions are recorded separately.

Limits:
- One published client; no two-client or private-client acceptance.
- Plain HTTP synchronous factory/body/early-close subset; full async/cancel/HTTPS matrix pending.
- Native RSS is sampled; no allocator/native/kernel upper-bound claim.
- This historical observation does not qualify current development, HTTPS, a second independent client or all runtime APIs.
- The compiler profile receipt retains qualification=pending; the separate signed receipt supplies only the thirteen listed outcomes.
- The native node binary identifies the tested engine closure; this catalogue does not infer a standalone engine hash or allocator bound.

## node_modules/ky

Entry identity: `sha256:f29eefa613a5ebe18853f1dc1ebb04cda69294bebc9192e5b800b7da8739ad68`.

Observed:
- Unmodified ordinary client code affects parsed domain results through global fetch, without an injected application transport.
- The exact shared component passed 27 guest invocations and four pre-entry refusals across the recorded phase/default-client and two-tenant programme.
- All 31 invocation retirements retain physical-owner and provider checks; two public-abort barriers keep outstanding owners charged before peer release.
- Original source, captured graph, package bytes, native producer and emitted runtime/compiler/WIT identities are retained independently.

Limits:
- This finite historical component/profile observation does not certify every API, middleware retry, TLS or raw socket path.
- The phase programme uses the named 2,000,000,000 initial-fuel profile and owner limits64 tasks/2executors/64queue/8waits/8timers/8results/256native; no minimum-cost claim.
- Per-client evidence is restricted to that client's actual recorded calls; aggregate phase and tenant counts are shared programme results.
- The runtime selection still records qualification=unknown/apiSupport=not-evaluated; the separate signed receipt supplies finite passing evidence.
- No allocator/kernel upper bound, clean-host distribution, full six-language gate or catalogue-absence result is inferred from this programme.

## node_modules/wretch

Entry identity: `sha256:e5768614e114e75789174a19771f289ea15e53ab544e081e9323d7662f840731`.

Observed:
- Unmodified ordinary client code affects parsed domain results through global fetch, without an injected application transport.
- The exact shared component passed 27 guest invocations and four pre-entry refusals across the recorded phase/default-client and two-tenant programme.
- All 31 invocation retirements retain physical-owner and provider checks; two public-abort barriers keep outstanding owners charged before peer release.
- Original source, captured graph, package bytes, native producer and emitted runtime/compiler/WIT identities are retained independently.

Limits:
- This finite historical component/profile observation does not certify every API, middleware retry, TLS or raw socket path.
- The phase programme uses the named 2,000,000,000 initial-fuel profile and owner limits64 tasks/2executors/64queue/8waits/8timers/8results/256native; no minimum-cost claim.
- Per-client evidence is restricted to that client's actual recorded calls; aggregate phase and tenant counts are shared programme results.
- The runtime selection still records qualification=unknown/apiSupport=not-evaluated; the separate signed receipt supplies finite passing evidence.
- No allocator/kernel upper bound, clean-host distribution, full six-language gate or catalogue-absence result is inferred from this programme.

## outside-fetch-phase

Entry identity: `sha256:50606937b1203c986a8fc5f39498a59cd0f86f4a7dd22595ddd240bec8f8f6c9`.

Observed:
- Unmodified ordinary client code affects parsed domain results through global fetch, without an injected application transport.
- The exact shared component passed 27 guest invocations and four pre-entry refusals across the recorded phase/default-client and two-tenant programme.
- All 31 invocation retirements retain physical-owner and provider checks; two public-abort barriers keep outstanding owners charged before peer release.
- Original source, captured graph, package bytes, native producer and emitted runtime/compiler/WIT identities are retained independently.

Limits:
- This finite historical component/profile observation does not certify every API, middleware retry, TLS or raw socket path.
- The phase programme uses the named 2,000,000,000 initial-fuel profile and owner limits64 tasks/2executors/64queue/8waits/8timers/8results/256native; no minimum-cost claim.
- Per-client evidence is restricted to that client's actual recorded calls; aggregate phase and tenant counts are shared programme results.
- The runtime selection still records qualification=unknown/apiSupport=not-evaluated; the separate signed receipt supplies finite passing evidence.
- No allocator/kernel upper bound, clean-host distribution, full six-language gate or catalogue-absence result is inferred from this programme.

## github.com/dghubble/sling

Entry identity: `sha256:8d435cb84e44a928af44ecfe7f1a79f6a9a8e472be61b0774b1503ee31a95898`.

Observed:
- Unchanged published client code uses its ordinary default http.Client and affects actual domain parsing, without an injected application transport.
- One fresh captured catalogue-free component passed the shared nineteen-case and four-pre-entry-refusal programme across two tenants.
- Exactly fifteen authorized peer contacts and nineteen post-guest physical-owner/provider zero observations are retained with clean node shutdown.
- The captured private dependency supplies ordinary goroutine/WaitGroup/time.Sleep/embed behavior; its source is not published in this catalogue.

Limits:
- Each client is qualified only for its respective recorded cases; shared programme counts do not assign every case to every library.
- Historical go-component-activation-v4 uses8tasks/2executors/8queue/16waits/8timers/8results/8native; no managed-v5 maintenance-accounting result is inferred.
- The executed native producer is6f5, with its exact source/product evidence. Future f919 reader configuration is not a new nineteen-case execution.
- The engine binding identifies the actual native node binary; no independent engine hash, allocator/kernel bound, HTTPS or production stream qualification is claimed.
- The runtime-selection receipt retains its original unknown/not-evaluated scope; the separate signed receipt supplies the finite passing result.

## github.com/carlmjohnson/requests

Entry identity: `sha256:39420a66bd0ab770834ecd72f9d360a94e1493fe3993143b61df2763ed982e00`.

Observed:
- Unchanged published client code uses its ordinary default http.Client and affects actual domain parsing, without an injected application transport.
- One fresh captured catalogue-free component passed the shared nineteen-case and four-pre-entry-refusal programme across two tenants.
- Exactly fifteen authorized peer contacts and nineteen post-guest physical-owner/provider zero observations are retained with clean node shutdown.
- The captured private dependency supplies ordinary goroutine/WaitGroup/time.Sleep/embed behavior; its source is not published in this catalogue.

Limits:
- Each client is qualified only for its respective recorded cases; shared programme counts do not assign every case to every library.
- Historical go-component-activation-v4 uses8tasks/2executors/8queue/16waits/8timers/8results/8native; no managed-v5 maintenance-accounting result is inferred.
- The executed native producer is6f5, with its exact source/product evidence. Future f919 reader configuration is not a new nineteen-case execution.
- The engine binding identifies the actual native node binary; no independent engine hash, allocator/kernel bound, HTTPS or production stream qualification is claimed.
- The runtime-selection receipt retains its original unknown/not-evaluated scope; the separate signed receipt supplies the finite passing result.

## flurl.http

Entry identity: `sha256:291cfd966c29425d4038de9c2d82e60657749aea6ef9f05fd55a077dfdfe65f9`.

Observed:
- Unchanged published NuGet code uses its ordinary factory and default HttpClient transport; no injected handler, scheduler or privileged host plugin supplies default-path credit.
- The shared original component passes twenty signed library/private-dependency/extension outcomes and two pre-entry refusals on replay source7ee.
- The shared programme retains fifteen exact contacts, eleven completed writes, one uncertain POST without replay, twenty-two physical/provider retirements and clean reaped shutdown.
- Normal catalogue-free NativeAOT construction captures the original NuGet generator with exact isolated approval and two varied outside package identities.

Limits:
- Only this library's named cases in the raw node receipt apply; shared counts do not assign every case to each library. Optional guest DelegatingHandler cases give no default-library credit.
- Flurl uses new FlurlClient(); Refit uses ordinary CreateHttpClient/ForGenerated with captured SystemTextJson metadata and its original approved generator.
- Original build source7e3 succeeded through packaging but its progress writer failed; the separately retained source7ee replay supplies passing signed outcomes without recompilation.
- This is the finite typed-HTTP profile on the original f919 node binary. No HTTPS, fullCLR/default-pool, arbitrary handler/options, socket, kernel or production accounting result is inferred.
- Runtime/build-time unknown or not-run labels retain their original meaning; only the separate signed receipt supplies finite execution evidence. No result transfers to a changed graph/configuration/compiler/engine/runtime/backend.

## refit

Entry identity: `sha256:b3a82b0d32ffbef7ada3463862dbd49dc8d09368fd9367f55fa93a71f2de5282`.

Observed:
- Unchanged published NuGet code uses its ordinary factory and default HttpClient transport; no injected handler, scheduler or privileged host plugin supplies default-path credit.
- The shared original component passes twenty signed library/private-dependency/extension outcomes and two pre-entry refusals on replay source7ee.
- The shared programme retains fifteen exact contacts, eleven completed writes, one uncertain POST without replay, twenty-two physical/provider retirements and clean reaped shutdown.
- Normal catalogue-free NativeAOT construction captures the original NuGet generator with exact isolated approval and two varied outside package identities.

Limits:
- Only this library's named cases in the raw node receipt apply; shared counts do not assign every case to each library. Optional guest DelegatingHandler cases give no default-library credit.
- Flurl uses new FlurlClient(); Refit uses ordinary CreateHttpClient/ForGenerated with captured SystemTextJson metadata and its original approved generator.
- Original build source7e3 succeeded through packaging but its progress writer failed; the separately retained source7ee replay supplies passing signed outcomes without recompilation.
- This is the finite typed-HTTP profile on the original f919 node binary. No HTTPS, fullCLR/default-pool, arbitrary handler/options, socket, kernel or production accounting result is inferred.
- Runtime/build-time unknown or not-run labels retain their original meaning; only the separate signed receipt supplies finite execution evidence. No result transfers to a changed graph/configuration/compiler/engine/runtime/backend.

## src/libfetch/fetch.c

Entry identity: `sha256:6cf1443e77f1e8eaea9f368103ab8f70c08c130687c30b43b57db970f8987be5`.

Observed:
- The signed C component exercised 24 cases covering HTTP metadata, ranges, conditional requests, a missing grant, deadlines and a fresh request after timeout.
- The peer recorded actual request and response bytes. Each of the 24 cases ended with zero measured physical owners and active provider counters.
- The programme also exercised a node with the HTTP provider absent.

Limits:
- The coordinate and digest identify the original FreeBSD fetch.c at the recorded Git revision. The source manifest lists the separately captured headers and the maintained HTTP and libc port.
- This fixture selected c-libfetch-http-v1 from its captured SDK. Its runtime receipt records an absent external application graph.
- The exercised transport is typed HTTP. Raw sockets, guest TLS and arbitrary libfetch configuration require separate qualification.

## waki

Entry identity: `sha256:90877a084ec1b61ac3cde50b2e20214758528892c8f57418cbce6a26762fac69`.

Observed:
- The normal Rust builder captured the original client crate and linked the published client through the selected WASI HTTP adapter.
- The signed application parsed both clients’ responses. One pool completed work while the peer held the other pool’s original response.
- The peer recorded four requests and the node reaped its process after the application completed.

Limits:
- Results apply to the captured crate features, the pinned Rust standard library, the selected adapter and this component.
- Both clients ran in the same component. The four peer requests and the two independent worker pools describe their shared workload.
- This programme used typed HTTP. Standard TCP, TLS and general executor compatibility require separate observations.

## golem-wasi-http

Entry identity: `sha256:c1dc51a3bd15c900806813bde74b5b693320c82f8a7f4e86c00889c87c0c42e5`.

Observed:
- The normal Rust builder captured the original client crate and linked the published client through the selected WASI HTTP adapter.
- The signed application parsed both clients’ responses. One pool completed work while the peer held the other pool’s original response.
- The peer recorded four requests and the node reaped its process after the application completed.

Limits:
- Results apply to the captured crate features, the pinned Rust standard library, the selected adapter and this component.
- Both clients ran in the same component. The four peer requests and the two independent worker pools describe their shared workload.
- This programme used typed HTTP. Standard TCP, TLS and general executor compatibility require separate observations.

The adjacent JSON retains each bound value and its exact public receipt
document, JSON pointer, digest and original workflow/artifact identity.
The reader verifies retained bytes and bindings; it does not authenticate
a new execution or turn a receipt label into independent qualification.
