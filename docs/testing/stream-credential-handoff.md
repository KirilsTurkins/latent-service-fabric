# Real-node stream management credential handoff

This is a contributor qualification command for the protected
[stream operator](../runtime/outbound-stream-operator.md#recovery-after-management-token-expiry).
It exercises real standalone management RPCs, durable policy receipts and
protected local recovery state. It does **not** install an outbound stream
provider, publish a signed component, invoke a guest, or open a guest socket.
The provider descriptor and publication ID are deliberately policy-metadata
fixtures. Their acceptance does not establish provider readiness or authority.

## Run the scenario

Use the repository's Python 3.13 environment and explicitly selected Linux
x86-64 `latentd` and `latent` executables. The CLI must support the current
policy commands and the opened-configuration digest check; an older binary
without that option refuses the operator's requests. From the source checkout, choose a **new**
work directory under an owner-controlled private parent:

```sh
python3.13 -m tools.outbound_stream_credential_scenario \
  --node /path/to/latentd --cli /path/to/latent \
  --work-dir /private/qualification/new-stream-handoff
```

The command is source-only; it is not a new `latent-dev` subcommand or a claim
about older published toolkits. It creates private configuration, client,
operator and catalog files without overwriting an existing work directory.
The real node checks the protected configuration before startup. A writable
ancestor, unsafe link, unsupported binary or rejected configuration fails the
scenario; there is no broader fallback.

Keep this directory private. It contains randomly generated, test-only bearer
credentials and durable journals. The command retains it for owner inspection
on success or failure, rather than deleting unresolved operations. Never use
production credentials, an existing node directory or a production listener.
A completed scenario leaves its actual policy grants durably denied and its
owned node processes stopped. A failed scenario makes no cleanup or remote
outcome claim merely because the command exited. It still attempts process-group
cleanup through the existing owner, and retains the private journal for review.

## What executes

Three independent cases cover an interrupted first provider-binding grant,
first policy grant and policy revocation. Each starts a local-experimental
standalone node with its normal durable audit and capability-policy owners.
The helper calls the actual CLI. Immediately after one selected successful
native apply, the controller deliberately withholds the response from the
operator. This is an explicit **post-success confirmation-loss injection**, not
a simulated server response, a network-failure experiment or a replay.

Each case then stops and reaps the node, replaces its management bearer in the
protected configuration, and restarts the same catalogs on the same loopback
endpoint. The old client file remains byte exact. The real authenticator must
reject its removed bearer. Recovery with that client must remain unresolved.
An authenticated foreign-tenant client must also be unable to adopt the owner.
A node operator may inspect global node identity; that does not entitle its
foreign tenant to the original policy receipt. An unavailable receipt stays
unknown, not permission to replay.

The intended replacement performs exactly four read-only handoff calls. The
scenario checks that the pending journal and retained receipts remain
byte-for-byte unchanged and that no handoff mutation occurs. It then runs the
actual source `recover` command as a separate owned process, using the selected
native CLI. Recovery must return the original operation identity and settle
only that retained intent. The original request is never resubmitted. Fresh
operator construction, completion of interrupted grant setup, durable deny and
idempotent repeated deny are checked before both node processes are reported
cleanly stopped and reaped.

The controller uses the existing process owners and a shared 90-second work
deadline. Startup observation is capped at 15 seconds; source recovery at 30
seconds; each observed client is capped at 64 calls. Existing separate bounded
shutdown and process-cleanup deadlines still apply. Executable inputs are capped
at 256 MiB each and their SHA-256/size identities are rechecked after execution.
The public result excludes credentials, raw native output and private paths.
The source-recovery output is checked for leakage before it is accepted.

## Readiness and evidence limits

Authenticated management reachability is not activation readiness. The result
retains each actual `nodeReadyAtInspection` boolean, including `false`, and
always reports `productionReadiness: false`, `installedStreamProvider: false`
and `streamExecution: false`. Workload readiness is not silently inferred from
successful policy mutations or a clean process exit.

Check the startup event against the readiness flag. The controller accepts
both `ready` and `started` when the event agrees with that flag. Inspect
each case and confirm the controller stopped both nodes. Keep the selected
binary and controller identities with the result when comparing runs.

The additional controller unit tests use explicit protocol doubles to check
response-loss selection, failure preservation, finite calls, readiness typing,
new-directory protection and public-error redaction. Run them separately:

```sh
python3.13 -m unittest tools.tests.test_outbound_stream_credential_scenario
```

This scenario does not qualify a frozen frontend, Windows, live bearer
expiry/reload, TLS credentials, DNS/address enforcement, signed standard-library
networking, provider quotas, quarantined physical owners or live stream
rotation/revocation/drain. No production gate or whole acceptance
criterion is closed by this management-only scenario.
