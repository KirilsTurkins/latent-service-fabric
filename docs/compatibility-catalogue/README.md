# Informational compatibility catalogue

## SDK results by execution path

The rows below point to the source revision and measurements for each path.
An application does not need a catalogue entry to use these APIs.

| Developer task | What ran | Where to inspect the results |
| --- | --- | --- |
| Add, update and remove a dependency | Three builds per language, with a separate offline copy and a fixed SDK lock | [Six source projects](../testing/evidence/sdk-pr-2413-c510e97/README.md#dependency-changes-on-signed-nodes) and [candidate builds](../testing/evidence/sdk-pr-2413-c510e97/candidate.json) |
| Call a typed HTTP service | Signed clients in all six languages, including published clients and outside projects | [Observed requests](../testing/evidence/sdk-pr-2413-c510e97/README.md#http-requests-observed-by-the-peer) and [attempt accounting](../testing/sdk-http-qualification.md#http-attempts-and-uncertain-outcomes) |
| Schedule work inside a call | Language-specific tasks, workers, timers and queues | [Six signed campaigns](../testing/evidence/sdk-pr-2413-c510e97/README.md#signed-runtime-campaigns), [profile limits](../component-development/runtime-capabilities.md) and [late release under load](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49101297774/job/151039816349) |
| Compare first and warm calls | Component size, execution time, resident memory and final release | [Same-component controls](../testing/evidence/sdk-pr-2413-c510e97/README.md#same-component-controls) and [retirement](../testing/evidence/sdk-pr-2413-c510e97/README.md#observing-final-budget-release) |
| Use a permitted TCP endpoint | Published clients, refusals, recovery, cancellation and ownership | [Protocol matrix](../testing/outbound-stream-conformance.md#finite-protocol-and-language-matrix) and [Linux ownership](../testing/evidence/sdk-pr-2413-c510e97/README.md#linux-stream-ownership) |
| Serve a buffered Java request | Ordinary Java HTTP handlers registered on shared ingress | [Java server profile and routing](../component-development/java-httpserver.md) |
| Compare installed applications | 24 WSL cases matched 24 native Windows portable cases. Rust also ran on direct Linux, over SSH and in a devcontainer | [Installed SDK results](../testing/evidence/sdk-installed-c5306c4/README.md) and [collection instructions](../testing/sdk-http-qualification.md#installed-candidates) |

The [later Java delivery test](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49180578445/job/151298717242)
at `ae87b53a1ec3ad38064214675548d7a4baa50a0c` ran Eclipse Angus through its
public SMTP transport. The local peer accepted one message from the stock JDK
and one from the signed component. An ungranted port saw zero contacts.
These connections used cleartext TCP without credentials. A separate JSSE
component covered direct TLS, STARTTLS and certificate rejection.
The [source and timing record](../testing/evidence/sdk-java-smtp-ae87b53.json)
includes the hashes of all four JARs, component and peer evidence. With
Angus Mail 2.0.5 the client measured 138 ms for denial and 502 ms for
delivery. These are individual calls on the selected runner.

## Earlier comparisons

The [PR #2413 comparison](../testing/evidence/sdk-pr-2413-c510e97/README.md)
shows the six signed runtime campaigns beside the dependency and HTTP jobs.
The [installed clients](../testing/evidence/sdk-pr-2413-c510e97/socket-clients.md)
include both outside coordinates for hiredis, lettre and Go SMTP. The C
workflow also covers [libcurl recovery](../testing/sdk-network-qualification.md#libcurl-recovery-on-the-same-cell).
The candidate section identifies a separate developer tools build. Its
clean-host checks have no result in this report.

The [PR #2411 socket report](../testing/evidence/sdk-pr-2411-76aa171/socket-clients.md)
links all six language jobs to their installed client components. The
[source comparison](../testing/evidence/sdk-pr-2411-76aa171/README.md)
separates measurements for those applications from the shared provider
tests and booted Linux guest.

The [SDK comparison for PR #2409](../testing/evidence/sdk-pr-2409-c11b41d/README.md)
links each original job and lists the compiler outputs, invocation costs and
warm calls after removing each dependency. See the [socket client table](../testing/evidence/sdk-pr-2409-c11b41d/socket-clients.md)
for the exact library versions and component identities.

The [signed socket programmes](../testing/sdk-network-qualification.md)
can also emit an optional catalogue directly from the five workflow archives
for one commit. Each row links to its signed job. Use the companion JSON to
trace the selected package, component, node and runtime profile.
See the [nine signed socket builds](socket-clients-2026-12-13.md) and
[corresponding observations](../testing/evidence/sdk-network-installed-2026-12-13.json).

Version 4 records eleven package observations across all six SDK languages.
Each entry identifies the original workflow and binds its claims to retained
documents. The three new entries cover the FreeBSD libfetch source profile and
the published Rust clients Waki and Golem WASI HTTP. The edition retains 41
original documents. [Read the catalogue](v4/README.md) ·
[Machine-readable entries](v4/catalogue.json)

The reader also accepts earlier editions.
[Version 3](v3/README.md) · [Version 2](v2/README.md) ·
[Version 1](v1/README.md) · [Schema](v1/schema.json)

An unknown coordinate has the same opportunity to build and execute as a listed
coordinate using the same implemented API/profile and explicit authority.

Read and verify the retained document bytes and entry bindings from a checkout:

```sh
python -m tools.compatibility_catalogue docs/compatibility-catalogue/v4/catalogue.json
python -m tools.compatibility_catalogue docs/compatibility-catalogue/v4/catalogue.json --json
```

The reader performs no network request, build, installation, grant or invocation.
Missing or tampered catalogue evidence fails this optional reader. It does not
change the normal build or runtime path. Structural separation is distinct from
the six-language actual-component catalogue-absence campaign required by #694.

Each entry binds a package coordinate, version and original artifact digest to
retained package metadata. Its key also binds the full captured graph,
features/configuration, source/component, compiler materials, tested engine
closure, runtime/backend, automatic platform transformations and WIT bindings.
Every binding identifies an exact JSON pointer and value digest inside a bounded
retained public document. Document records retain their original workflow source,
run, job, artifact and archive member. The schema alone cannot verify these
relationships; the reader additionally verifies bytes, pointers, package facts
and matching source/component identities for actual-component observations.

The classifications have separate meanings:

| Status | Meaning |
| --- | --- |
| `tested-default-path` | The named finite cases passed in actual signed components using ordinary default construction. It does not qualify every member of the library or another configuration. |
| `supported-ordinary-configuration` | An identified ordinary configuration has compiler or actual-component support evidence. This does not turn it into a tested default path. |
| `optional-adapter-assisted` | The example supplies an optional application adapter. It cannot satisfy default-path requirements. |
| `known-incompatible` | Retained compiler/component evidence identifies a concrete unsupported or blocked condition in the named scope. A package name alone is not a blocker. |
| `untested` | The scope has no execution result. An absent entry has this same meaning; it is never permission denial. |

To add a result, retain bounded public JSON from its original qualification,
record the artifact/member and exact byte identity, and bind each dimension to
those documents. Record the package facts through `packageBindings`; retain
limitations and observed cases. Calculate the entry identity with
`tools.compatibility_catalogue.identity` over the complete entry without its
`identity` field, then run the reader. This calculation is a content key, not an
execution attestation. Review the original execution and claims before publishing.
Do not add credentials, protocol payloads, signing material or private locations.
Changing any scope, claim or document provenance creates a different entry
identity. The entry binds the complete document manifest as well as selected values. Preserve original
receipts and failed/not-run distinctions when adding later observations.

The first entry reuses the original Java HTTP-request execution from run
38859355061/job116837864409, artifact12033094958, source
`160107c857a70f141d2ab74d79fe195d40498ebe`. Actions run, job and artifact
metadata identify that source. The artifact name retains an older `a77af596` label;
its filename is not used as source attribution. The retained documents are byte-exact
public members from that artifact. This is a historical thirteen-case plain HTTP
observation, not a new run or a current-development qualification. In particular,
the compiler's original profile document retains `qualification=pending`; its
separate signed receipt supplies the finite execution result. Neither receipt is
rewritten to make the other appear more qualified.

Version 2 adds the exact Ky 2.2.0, Wretch 3.0.9 and outside private consumer
from the signed TypeScript phase programme at source
`01d913aae212bd3f5dd14550d5b78187c39008bd`,
[run 39459627034/job 118755383589](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39459627034/job/118755383589),
artifact 12282212612. The ten TypeScript documents and six historical Java
documents are byte-exact original artifact members. The npm entries
use the original captured `node_modules/ky` and `node_modules/wretch` locations
as their bound coordinates; the adjacent version and original archive digest
identify the packages. The private entry binds its original name, version and
captured package tree. It does not publish the private source payload.

These entries describe their respective calls within one shared 27-guest,
four-pre-entry-refusal programme, including two-tenant reuse and physical
retirement. They do not assign every shared case to every client. The named
2,000,000,000-fuel profile and finite owner limits remain explicit. Runtime
selection receipts retain their original unknown/not-evaluated qualification;
the separate signed receipt supplies the actual finite result. The catalogue
does not infer a catalogue-absence result, new TLS qualification, native-memory
bound or complete ticket closure from this evidence.

The same edition also adds unchanged Sling v1.4.0 and Requests v0.24.3 from
[Go run 39461611124/job 118762220036](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39461611124/job/118762220036),
source `1ad058275522672ccd566d78ab718c5c6485a176`, artifact 12284315082.
Seven additional byte-exact documents bind the package coordinates, original
artifacts, captured graph, compiler/runtime transformations, WIT and signed
nineteen-case/four-pre-entry-refusal programme. Its single component crosses
two tenants with fifteen real peer contacts and physical/provider retirement.
This is the original v4/6f5 execution; the maintained workflow's later f919
acquisition configuration supplies no new guest execution. Managed-v5 accounting,
HTTPS and production stream/kernel qualification remain separate. Version 2 now
contains six entries backed by twenty-three original public documents.

[Version 3 publication #1245](https://github.com/KirilsTurkins/latent-service-fabric/pull/1245)
preserves those six entries and adds Flurl.Http 4.0.2 and Refit 16.4.0 from the
original source `7ee` twenty-call/two-refusal signed .NET programme. Refit retains
its supported ordinary captured serializer/generator configuration; optional
handler cases supply no default-client credit. The original failed `7e3`
progress writer and runtime-selection unknown/not-run labels remain intact.
This catalogue update supplies no new execution, HTTPS, full-runtime or
native/kernel-accounting qualification.

The C metadata and range programme exercised 24 signed cases on the maintained
FreeBSD source profile. The Rust programme ran Waki 0.5.1 and Golem WASI HTTP
0.2.0 together, with the original response held while a sibling made progress.
[Signed C job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/47418843374/job/145341690256) ·
[Signed Rust job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/47080499788/job/144162864878)

The following documents describe the reusable API and runtime contracts.

- [Dependency and API diagnostics](../component-development/library-compatibility.md)
- [Go invocation runtime](../runtime/go-activation.md)
- [Java invocation runtime](../runtime/java-activation-fibers.md)
- [Exact host ABI profiles](../runtime/host-abi-profile.md)
- [Approved outbound stream contract and remaining installation gates](../runtime/outbound-stream-profile.md)

Those documents describe their own implemented/proposed boundaries. A package
entry does not enable scheduling, typed HTTP, raw streams, inbound handlers or an
unavailable standard API. Native reference results do not qualify an emitted
guest. None of these entries proves allocator/kernel bounds, clean-host delivery,
arbitrary middleware retry safety or the complete six-language gate. #694 remains
open for its remaining implementation, tutorials, measurements and qualifications.
