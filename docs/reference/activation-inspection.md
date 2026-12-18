# Authorized activation inspection

Use the [tenant administrator CLI configuration](operator-cli.md#credentials-and-limits)
to discover actual accepted ingress roots. Set `$OperatorConfig` to its path
and replace the service name if you use a different installation.

```powershell
latent --config "$OperatorConfig" --output json activation roots --service examples/java-http-adapter --page-size 32
```

Use the returned `activationId` to inspect the actual children. The CLI
queries the authorized journal index. An HTTP response header or an
application-supplied ID cannot establish that lineage. The optional
`--from-unix-millis` filter is inclusive. It cannot restore evicted rows.

Root discovery examines at most 256 retained index entries per request, with the same 32-node default, 128-node ceiling and 64 KiB projection bound. An empty page may have `nextPageToken` when the finite scan encountered roots for other services or children; follow that cursor explicitly. The cursor binds tenant, service, receive-time presence/value and a serial horizon. New roots remain outside an existing cursor's horizon. Discovery returns only roots, their accepted `targetService` and exact decimal `receivedAtUnixMillis`; unavailable or evicted history remains unknown.

Set `$ActivationId` to a root or child ID. Run the first command. Only
run the second if the response contains a `nextPageToken`. Set `$PageToken`
to that opaque value and preserve the original selector.

```powershell
latent --config "$OperatorConfig" --output json activation tree "$ActivationId" --page-size 32
latent --config "$OperatorConfig" --output json activation tree "$ActivationId" --page-size 32 --page-token "$PageToken"
```

`NodeService.InspectActivationTree` is a read-only management RPC. A tenant
administrator may read each retained node and edge in their tenant. Parent,
root and child IDs confer no result access, cancellation permission or authority
to another tenant. External invocation requests cannot forge lineage; only the
trusted broker creates child edges against its live parent owner.

The response is schema version 1. It contains only bounded identity links,
phase/terminal category, update time, actual trusted caller class and service,
and the admitted budget and effective deadline when admission occurred. It
never includes subject/claims, guest payload/result, arbitrary error message,
function/type names, provider configuration, paths or credential material.

Diagnostics are producer-owned numeric stage/reason/profile observations and
optional profile digest, configured bound and computed allocation terms.
Missing fields remain unknown; an allocation-limit or generic resource error
does not imply guest memory exhaustion. Signature/value limits, unsupported
surface/profile, missing provider/binding, admission/grant denial, queue
pressure, guest memory/fuel/resource exhaustion and provider timeout use
different reasons. Unknown client enum numbers are preserved as numbers.
`diagnosticIsTerminal` distinguishes the actual terminal failure cause from a
caught broker observation; a successful guest may have caught a provider error.

A result-codec limit after the guest returns retains the codec producer's
`Execution` / `ValueAllocationLimit` observation through `GuestTrap` and the
terminal journal record. The trap state and measured consumption stay intact;
HTTP output validation is a later stage. Arbitrary trap metadata cannot supply
this observation, and a generic untyped codec failure keeps it absent. Neither
case certifies external effect completion or proves no mutation occurred.

One request returns at most 128 nodes and 64 KiB. Zero/absent size selects 32;
clients never drain pages automatically. Cursors are opaque and tied to tenant,
anchor, retained anchor identity and this journal lifetime. Their membership
horizon excludes children created after the first page; mutable outcomes can
advance between pages. Forged or mismatched retained cursors reject.

The index has one entry per existing journal record and shares its byte/count
budgets, lock, terminal FIFO eviction and monotonic retention. Active records
are not evicted. No per-deployment watcher, graph store or payload journal is
created. Missing, foreign, expired or evicted anchors are indistinguishable:
`historyAvailable=false`. `retainedHistoryOnly=true` always; an expired cursor
is reported explicitly when its anchor has disappeared. Missing ancestors and
absence of capability telemetry never certify a complete history or prove no
external mutation. Terminal execution and physical provider cleanup remain
separate; `externalCompletion` is `unknown` in CLI output.

The shared client profile includes this RPC in Rust, Go, C, Java, .NET and
TypeScript's explicit Node transport. Browser-safe facades do not expose an
authenticated operator transport. The common fixtures cover absence, zero,
full-width unsigned values, unknown enum numbers and early preparation failure.
Final workload qualification uses the synthetic Java adapter/domain fixture
from #708 with the actual packaged node profile; facade or fixture compilation
alone is not that qualification.
