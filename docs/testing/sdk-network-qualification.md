# Signed socket programmes across six SDKs

For typed HTTP clients use the [separate HTTP report](sdk-http-qualification.md).
An HTTP grant authorizes only the declared HTTP operations.

The [13 December catalogue](../compatibility-catalogue/socket-clients-2026-12-13.md)
and [machine-readable results](evidence/sdk-network-installed-2026-12-13.json)
cover nine signed builds across all six languages on the head of
[#2408](https://github.com/KirilsTurkins/latent-service-fabric/pull/2408).
Each programme links to its original job. The observations describe the
selected implementations and grants at that revision.

The [later six-language results](evidence/sdk-pr-2413-c510e97/socket-clients.md)
pair the [shared provider and Linux ownership tests](evidence/sdk-pr-2413-c510e97/README.md#shared-stream-provider-tests)
with each language's signed socket client. The Java row there covers the
published timeout socket. Read `smtpTransport` in later Java results for the
separate public transport, its component identity and the peer's exact dialogue.
Only a result with `delivery` set to true includes an acknowledged message.
The delivery report reads each original signed invocation to compare its
revision, result and outbound charge. The rejected call must spend zero
requests and the successful send must spend one. Elapsed time includes
the CLI. Guest peak memory and fuel come from the node's consumption record.
TLS negotiation and certificate rejection belong to the separate JSSE cases.

The two Rust cleartext clients now exercise an activation timer before
opening the SMTP connection. The [signed trial](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49045155232)
used one wait per invocation. Both clients rejected missing timer authority
before contacting either peer. The collector reads the profile from the
digest-checked socket composition and retains the wait ceiling alongside
the refusal. Earlier numeric clients omit the timer observations. The
catalogue's STARTTLS clients used the separate wall clock and entropy profile.
A [second trial](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056748923)
combined those grants with timers. It checked each missing grant before
contact for both package coordinates.

When the signed TypeScript job supplies a packaged operator, the collector
includes `operatorRecovery` on that client. It matches the frontend build to
the checkout and checks the commands used during credential replacement. A
second installation runs two rounds. Each holds one connection open while a
second activation must return false without outbound dispatch. The first
connection retires before the second round begins. After EOF a fresh call
must reach the peer on the same node. The final drain must report exactly two
capacity refusals, one peak slot and zero remaining owners. Its
`retirement-unconfirmed` outcome leaves kernel retirement unproved. Earlier
archives without a packaged frontend omit this observation.

The credential handoff installation also exercises the tenant limit. It has
two execution cells, two provider slots and a one-slot tenant cap. While the
first read is pending, a second call by the same tenant must return false
without another dial. One provider slot must remain available. The drain
must report one tenant refusal and zero provider-wide refusals. The native
[two-tenant trial](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48985928847)
used separate grants in the same broker and verified that the other tenant
could use the spare slot. Standalone bindings remain scoped to the installed
provider's tenant.

On a shared test node with a single cell, the foreign tenant now samples
broker counters immediately before and after each invocation. Each call
with grants must yield one reuse decision after Store destruction, including
the intentional trap. No quarantine decision or runtime root may remain.
An import-free Rust component can execute without opening a broker session.
Its report preserves the measured count even when it is zero.

Where available, `guardedStacks` records the change in broker stack mappings,
unmaps and their virtual byte counts for each recovery call, including traps.
Both idle samples must balance. A zero delta means that no guarded stack was
mapped for a session on this broker during that interval. Older reports without
the counters omit the field. Process residency is measured separately.

The [signed C and Rust run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49051066277)
includes eight foreign resource calls across the two libcurl installations.
The collector stores them in `libcurlRecovery` under the C workflow with
the libcurl component digest. Each lettre variant reports three recovery
calls for cleartext SMTP and four for STARTTLS, including a fresh resource
read after certificate refusal. The collector checks the second publication,
its own component digest and its exact grants for each programme.

The Java TLS job reuses the resource component built for the mail client.
After the signed JSSE client rejects the peer name, a separately authorized
tenant reads two resource streams, traps on purpose and reads a binary
resource in a fresh activation. All three invocations use the same single
cell. The collector checks idle owners and queues as well as accepted TCP
connections. The three stock calls and three signed calls account for six
connections, including two rejected handshakes. The resource service needs
only clock grants. Older TLS reports omit `foreignRecovery`.

The [six-guest report](evidence/sdk-network-six-guests-2026-12-12.json) covers
commit [436d79a](https://github.com/KirilsTurkins/latent-service-fabric/commit/436d79a54f6580425106c407dcad621a20c27dfb).
Five hosted jobs ran nine installed client variants. All nine recorded dependency
resolution, authoring time, component size and node residency. Six also recorded
release preparation. The report lists each encrypted exchange and certificate
refusal under the client that exercised it. The runs used controlled peers and
the qualification provider. Production host accounting is tracked in [#738](https://github.com/KirilsTurkins/latent-service-fabric/issues/738).

Run the report against one source commit using existing GitHub Actions run IDs. It reads the original job checkout, the digest of the artifact uploaded during that job attempt, the component build and the signed peer observations. It uses the GitHub CLI with read access to this repository. No compiler or node build runs during collection.

When GitHub retains several uploads with the same name after a rerun, the
collector selects the upload created during the successful job attempt. It
rejects missing, expired or ambiguous results and checks the source commit,
workflow run, size and digest before reading the report.

The C and Rust jobs run concurrently after one native build. They use the
same five executables transferred by artifact ID within the workflow run.
Both verify the build's digest before execution and recheck all five files
after teardown. The report retains each job, archive and member digest
under `jobsByLanguage`. It checks that both manifests match and that the
process samples identify the shared node. Earlier combined archives still
use their original single-job record.

| Guest | Installed client | Workflow | Observations selected from the original signed programme |
| --- | --- | --- | --- |
| C | hiredis | `c-stream-authority.yml` | Two outside library coordinates, a Redis ECHO reply, denied alternate port, fresh call and zero remaining stream owners |
| Rust | lettre and socket2 | `c-stream-authority.yml` | Two independently captured projects, an accepted SMTP message, a denied connection, fresh delivery and zero remaining stream owners |
| Go | go-smtp | `go-smtp-tls-runtime.yml` | Two outside modules, acknowledged delivery, a denied alternate with zero peer contacts, fresh delivery and clean shutdown |
| Java | Eclipse Angus | `java-standard-socket.yml` | An ordinary mail socket reads its reply, a denied call makes zero contacts, a fresh socket succeeds and provider counters retire |
| TypeScript | is-port-reachable | `typescript-guest.yml` | The published npm client reaches its granted endpoint, reports the alternate as unreachable and succeeds again after provider drain and restart |
| .NET | MailKit | `dotnet-standard-socket.yml` | The client observes SMTP message acceptance, a refused alternate, disabled grants, independent recovery and zero remaining stream owners |

Supply the C workflow once. When a Go pull-request run already selected the two outside modules, reuse it. For an explicit Go run, select profile `v7`, program `published` and `qualify-outside-smtp=true`. For TypeScript socket changes, the existing pull request workflow shares its compiled engine with the installed-node job when the merge checkout and pull request head have identical Git trees. The signed job checks out the original head. A manual run on the chosen branch with `qualify-stream-reachability=true` also exercises the installed programme, including when development has advanced.

```sh
python tools/sdk_network_qualification.py --commit "$commit" \
  --run "$c_and_rust_run" --run "$go_run" --run "$java_run" \
  --run "$typescript_run" --run "$dotnet_run" --output signed-sockets.json \
  --catalogue signed-sockets.md
```

The optional `--catalogue` view identifies the published client in each
application graph. It retains the original package digest, selected tree,
runtime profile, build and binding or compiler identity, node executable
and tested component in the JSON report. It renders a Markdown table only
when all six languages passed. Omit the option for older archives without
dependency or process measurements. Neither output changes package eligibility.

The collector accepts archives up to 64 MiB. It reads only the named result and build records, with an 8 MiB limit for the original captured dependency file inventory and 2 MiB for each other record. The published Go run also retains its compiler evidence in that archive.

Each installed client reports charged CPU fuel, peak guest bytes and outbound requests for its permitted, denied and fresh calls. The report uses the case names from each original run. Wall time is in microseconds where the language job recorded it. A missing wall-time field appears as `null`. For TypeScript, the three signed invocation records must identify the same publication, component and revision. These numbers measure each invocation under its admitted budget. The node's process memory and the language allocator require separate observations.

Each component reports its assembled byte length and the elapsed authoring build time in seconds. Sizes come from the component selected for signing or its digest-verified build observation. The Go compiler carries its original build duration into the outside module report. A missing measurement in an older archive appears as `null`.

Each source resolution records the elapsed nanoseconds of the original resolver call and the byte length of its candidate lock. The selected file count and byte total include each mounted occurrence. The unique totals count each SHA-256 digest once, even when two artifacts select identical bytes. The collector checks the digest of the installed component’s original dependency inventory and recounts its selected files and byte totals. Counts describe selected dependency files. Archive compression, build caches and compiler memory have separate costs.

The TypeScript interval covers the ordinary CLI resolution entry point. Java includes any bounded acquisition retry performed by its published Maven fixture. Other languages time their maintained resolver directly. Lock review, compilation and the signed calls run separately.

The `guestTls` section names each encrypted client and the digest of its signed component.
It reports direct TLS and STARTTLS independently, with the versions observed by the peer.
C and Rust use the published SMTP clients, Go uses two outside module coordinates,
and .NET reports both SslStream and MailKit. Java and TypeScript report their standard
TLS sockets. Certificate refusals appear only when that programme checked them.
An older upload without the TLS result has an empty list. The report retains the original
artifact paths for both the single-product and combined Java uploads.

The SSLSocket and SslStream jobs can reuse the separately compiled resource
service from the same language. After the wrong-name refusal a second tenant
runs on the same cell, traps and performs a fresh read. Its .NET service also
checks secure entropy before the grant and uses parallel workers after the
refusal. The collector checks all six original peer connections, no extra
contacts, zero live stream owners and an empty queue after each resource call.

The TypeScript protocol job runs each signed TLS case in a private installation on
Linux shared memory. The report records `nodeStorage.kind` as `volatile-linux-shm`
and `durabilityQualified` as false. This exercises the journal and the original
socket deadlines without measuring persistent storage latency. Use the separate
disk-backed operator and restart tests for recovery. Older reports omit this field.

The report counts installed client variants and how many supplied each measurement in `costCoverage`.

Each measured client runs on an owned Linux node. The same process ID, start time and executable digest identify the node before, during and after a client call. Each sample records its monotonic start and finish, process-group RSS and high-water RSS, and the root process’s proportional, private and shared resident bytes when the kernel supplies them. The connected sample carries the provider’s observed connection and wait counts. The C, Rust and MailKit peers hold their original reply. The Go controller pauses its original peer while the guest waits. Java reports the ordinary Angus direct-read case, and the npm client also supplies its cold baseline. Older samples without process identity have a null residency result. These process-wide values include the engine, allocator and node infrastructure. The guest’s invocation budget and peak memory are reported separately.

Where the installed client ran an explicit `release prepare`, the report records the publication, lifecycle generation and elapsed nanoseconds of that command. The collector checks the response against the original component and selects the original tenant installation. This interval includes the CLI and the node's preparation work. The preparation record preserves the observed installation and its cache state is unspecified.

The output records each workflow run, attempt, job link, artifact digest and the digest of every input member consulted. Each client includes its original component and compiler observation. An omitted or skipped programme receives `not-run`. An active workflow receives `in-progress` and a failed workflow receives `workflow-failed`. Incomplete collections write their available results and exit with status 2. Source, artifact or component mismatches fail verification. Choose a new output path on every invocation so earlier observations remain available.

The report covers the permitted and denied connections, case inventory and shutdown of these installed clients. The individual job artifacts contain protocol-specific outcomes, ownership observations and additional workloads. Production transport qualification, per-runtime scheduling, packaged-controller coverage and resource measurements have their own acceptance criteria in [#740](https://github.com/KirilsTurkins/latent-service-fabric/issues/740) and [#694](https://github.com/KirilsTurkins/latent-service-fabric/issues/694).

## SMTP response limits

The first Rust coordinate runs the same signed component on a separate
loopback installation for the lettre 0.11.26 parser. Its 100,000-byte
response limit exceeds the ordinary installation's 24,576-byte transfer
limit. The parser installation reserves a 131,072-byte transfer allowance
and grants 128 operations and 262,144 bytes per direction. The ordinary
installation, application source and execution budget are unchanged.

A complete 100,000-byte greeting must allow delivery. A line without a
terminator at that size and two continuation lines that consume the whole
allowance must report an oversized response. A shorter truncated greeting
must report an incomplete response. The peer requires zero mail commands
after each rejection. An independent tenant runs after every refusal and
the original application then delivers again. The report separates guest
memory and fuel for each case from node residency. The peer holds back the
last byte of each greeting. The provider must report every preceding byte
delivered and zero bytes written by the client on both sides of the process
sample. The two tenant observations keep native reservations, confirmations,
runtime high-water marks and pending growth separate. The short greeting on
the fresh delivery supplies a comparison under the same grant. Earlier
reports measured the held final reply only on the exact-limit delivery.

## An opening during DNS

The libcurl hostname case withholds the first DNS reply while the stream
operator inspects the original deployment. One opening occupies one slot.
The TCP peer has had no contact. After the inspection the resolver answers
both questions and the same call completes one HTTP exchange. The signed
report records these counters under `duringResolution` separately from
the zero owners and zero quarantined connections after the call.

## Certificate replacement controls

The SSLSocket, SslStream and Node TLS clients use one loopback listener.
Both stock and signed clients first complete direct TLS and STARTTLS, then
reject a wrong hostname. For the fourth connection the server selects a
certificate for the correct hostname issued by a different test CA. The client
must reject it. The original chain must succeed on the fifth connection.
The .NET client also enforces its leaf pin, so the result does not isolate a
chain failure from a pin mismatch. Each failed signed handshake is followed
by an independent tenant call, a trap and a fresh call on that installation.
Java and .NET start a second installation for the issuer case. TypeScript
keeps its separate journal per handshake.

The `trustChallenge` field records the four public certificate digests and
the leaf sequence for both runs. Earlier three-case reports cover wrong
hostnames only. The Go STARTTLS client separately replaces its explicit
guest trust root and verifies successful delivery under the new authority.

The installed Go node must refuse four changes to a client identity before
reporting readiness. The first file is missing, writable by its group, a
symbolic link or one byte larger than the 4096-byte secret limit. Only a
synthetic file receives group write access. Each process must exit with
the provider startup error and no standard output. The runner restores
the original input before starting the same node again. After readiness
it replaces both private files with public placeholders. The two signed
client sessions for each identity must still use the certificates loaded
at startup. Operators should provision a new credential generation and
change the explicit grant for rotation. Replacing a file alone does not
revoke the installed value.

The Go mutual STARTTLS programme separately reads its own private client
key through the protected guest secret interface. The peer changes trust
from an Ed25519 certificate to a P-256 certificate during the first identity's
TLS 1.2 session. That session finishes. A new connection with the retired
certificate fails before the peer accepts another SMTP command. The new
identity then succeeds with both TLS versions.

The packaged operator queries the tenant journal for the rejected handshake.
The report compares the counts with the original attempts and outcomes.
An uncertain final write is retained if the only subsequent operation is
close. A second tenant exercises its own resource on the same cell without
stream or secret grants. Only public certificate fingerprints and operation
summaries appear in the catalogue.

## Reading the tenant memory table

The six clients use the same tenant counters while their peer holds a reply.
The signed service must occupy the only active session in that tenant.
The table pairs the broker reading with the process sample for that wait.
The native reservation covers the confirmed live allocations. The runtime
peak sum records each session's high-water mark. Pending growth is capacity
held during a growth request. Adding the columns would count some bytes twice.
A busy ledger has no byte reading. Older reports without these counters
keep their original process measurements.

## Synchronous and managed sessions

Both .NET profiles occupy a broker session while waiting for the peer.
The synchronous MailKit message uses no activation scheduler. The collector
requires zero runtime roots, no new guarded stacks and no task or timer
activity for this sample. The separate `dotnet-managed-tcp-v1` component
reports its own digest and samples for queued and delayed flushes. Both
hold a runtime root and a native owner. The delayed case also uses a timer.
Each profile must return its session and report a reusable Store.

## libcurl recovery on the same cell

The [signed C run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49077449113)
used separate installations for STARTTLS and HTTPS. On each, another tenant
ran a C resource worker after five protocol outcomes and stream revocation.
STARTTLS covered a missing offer, a refused upgrade, a different root, a
wrong key pin and a lost final reply. HTTPS covered an HTTP error, truncated
body, incomplete TLS shutdown, a callback refusal and a denied redirect.
All 12 calls completed without contacting a peer. The worker had activation
and native thread grants only. Its result cannot resolve the earlier
delivery's uncertain outcome.
