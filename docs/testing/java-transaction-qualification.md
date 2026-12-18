# Signed Java transaction qualification

Use a private Linux workspace with Python 3.13 or newer. The test signer uses
short-lived local trust. Run only on an isolated test node with synthetic data,
a dedicated HTTPS recipient and protected test credentials. Each run needs a
fresh directory. Keep keys, private inputs and run output outside the checkout.

## Prepare the guest inputs

Start with the [Java transaction recipe](../component-development/transactional-authoring.md)
and the [installed HTTP provider](../development/deferred-http-installation.md).
Use `latentd inspect-configured-http-effects --config "$Config"` to read the
actual adapter's idempotency profile. A profile string alone grants no access.

The installed signer checks the [selected compiler source and input digests](../../tools/fixtures/java-transaction/installed-http.json).
Use the corresponding five `tools/compile_transaction_guests.py --language java`
output directories. The schema, diagnostics, acceptance and post-stage builds
use the selected `--java-current-http-profile`. The early-call input has no
deferred recipient. The checked-in pins select complete compiler outputs,
including the report and component. Rebuilding with a different toolchain,
recipe, source or recipient requires a separate input review.

| Directory variable | Compilation option | Contents |
| --- | --- | --- |
| `Schema` | `--java-schema-put-once` | Aggregate, three schema variants and the HTTP negative control |
| `Diagnostic` | `--java-post-stage-diagnostic` | Failures after staging |
| `Acceptance` | `--java-state-acceptance` | Value boundaries and forbidden child call |
| `Early` | `--java-early-http-denial` | Immediate call before staging |
| `Poststage` | `--java-poststage-http-denial` | Immediate call after staging |

Run from the repository root with absolute paths. Choose a new `Inputs`
directory. The preparation tool verifies all ten captures, copies their
portable files and prints the digests of five selection documents. It leaves
the source captures and signer pins unchanged.

```bash
umask 077
python3 -m tools.java_transaction_qualification.installed_capture \
  --schema "$Schema" --diagnostic "$Diagnostic" --acceptance "$Acceptance" \
  --early-http "$Early" --poststage "$Poststage" --output "$Inputs"
```

## Run the signed node

Set `Bin` to the directory containing the matching native tools and their
`examples` directory. Supply the actual native build commit in `NativeCommit`.
Use a clean checkout for the conductor. Set `Endpoint` and `Installation` to
the selected recipient declaration and installed provider input, and `Tls` to
the private fixture directory containing `ca.der`, `server.pem` and `key.pem`.
Set `SelectionsDigest` to the reviewed `selections` digest, including its
`sha256:` prefix. Run one campaign at a time on the dedicated endpoint.

```bash
native=(--cli "$Bin/latent" --node "$Bin/latentd"
  --aot-compiler "$Bin/latent-aot-compiler"
  --contracts-tool "$Bin/examples/capsule_contracts"
  --signer "$Bin/examples/capsule_authoring"
  --native-source-commit "$NativeCommit" --conductor-source-commit "$(git rev-parse HEAD)")
recipient=(--current-http-endpoint "$Endpoint" --current-http-installation "$Installation"
  --current-http-tls "$Tls")
full=(--recovery-helper "$Bin/latentd" --recovery-source-commit "$NativeCommit"
  --portable "$Inputs/portable" --current-selections "$Inputs/selections.json"
  --current-selections-digest "$SelectionsDigest")

python3 tools/run_java_transaction_http_qualification.py \
  "${native[@]}" "${recipient[@]}" "${full[@]}" --output "$Runs/terminal"
python3 tools/run_java_pending_recovery_qualification.py \
  "${native[@]}" "${recipient[@]}" "${full[@]}" --output "$Runs/pending"
python3 tools/run_java_pending_recovery_qualification.py --pending-migration \
  "${native[@]}" "${recipient[@]}" "${full[@]}" --output "$Runs/pending-migration"
python3 tools/run_java_precommit_crash_qualification.py \
  "${native[@]}" "${recipient[@]}" "${full[@]}" --output "$Runs/precommit"
```

The terminal campaign compares HTTP responses with original durable lookups,
replays commands and business rejections, checks authorization changes,
exercises rollback and uses the installed recovery helper for migration and
restore. A compatible reader keeps the old schema until the reviewed writer
has completed migration. Deploy the new writer before resuming the namespace.
See [migration and restore](installed-transaction-recovery.md).

The separate `--pending-migration` program pauses delivery with a V1 edit
still to send. It checks refusal with no pause selected and with another
receipt ID, reopens the checkpoint and both migration steps, and reads the
original pending work and terminal rejection under the signed V2 writer.
The writer selects the [original HTTP sender](../development/deferred-http-installation.md#retain-a-previous-http-sender)
under current service policy. The program submits a V2 edit on the fresh
view and checks both original effect identities before explicit dispatcher
resume. Expect one first-attempt acknowledgement for each publication and
four distinct recipient mutations in total, including the two before
quiescence. Keep a fresh output directory and use the same test recipient.

For a separate policy review, the terminal runner accepts
`--prepare-authority-only`. Resume with the exact `--resume-candidate` and
`--candidate-digest`. Neither signing nor inspection authorizes a namespace
or dispatch policy. The pending and precommit runners use independent nodes.
A live command still holding its owner reports in progress. A retained pending
command without that owner requires recovery. Neither observation authorizes
a replacement command.

## Check values and forbidden calls

Select the matching `--capture` directory under `$Inputs/portable`, the
`--selection` file in `$Inputs` and its own reviewed `--selection-digest`.
Pass `"${native[@]}"` to each runner. Only the values and post-stage checks
also take `"${recipient[@]}"`. This example uses the reviewed values digest.

```bash
python3 tools/run_java_values_qualification.py "${native[@]}" "${recipient[@]}" \
  --capture "$Inputs/portable/put-once-values" --selection "$Inputs/values.json" \
  --selection-digest "$ValuesDigest" --output "$Runs/values"
```

| Runner in `tools/` | Capture | Selection | Required observation |
| --- | --- | --- | --- |
| `run_java_values_qualification.py` | `put-once-values` | `values.json` | HTTP 400 for a delta above u32 with no command or state change, then exact u32 maximum, high-bit and maximum u64 values, UTF-8 data, absent values and fresh instances |
| `run_java_child_qualification.py` | `forbidden-child` | `child.json` | The package rejects the required synchronous invocation import as its only violation, before signing |
| `run_java_early_http_qualification.py` | `forbidden-http-before-stage` | `early-http.json` | Typed denial, no TCP contact and no state change |
| `run_java_values_qualification.py` | `put-once-poststage-http-denial` | `poststage.json` | Typed denial after staging, retained rejection, no committed state or intent and no recipient POST |

In the values run, the first update writes two keys. Read one entry and
save the returned continuation. After two more commits, the signed scan
must reject that continuation in a fresh activation. The fixture unwraps
the refused guest operation, so HTTP returns 502 with an empty query
receipt and no state view. A new scan starts from the prefix. Never use a
continuation as a request for a historical snapshot.

The same run sends an out-of-range byte in the prefix and in a present
optional cursor, then a limit above u32. All three are rejected before
execution. A valid maximum byte finds no matching entries. A two-entry
scan and a point query must agree on the latest view. Inspect command
and pending-effect counts before and after the reads.

For a separate [six-client recovery run](installed-transaction-recovery.md#recover-with-all-six-external-sdks),
pass the prepared SDK products with `--client-products` and use a fresh
output directory. This selects reply loss and recovery instead of the
unsigned value boundary checks.

Both HTTP denial guests use a fixed loopback destination. Run them in an
isolated test network where the unprivileged test process can bind
`127.0.0.1:1`. Reserve that port for the observer. The post-stage check opts
into `signed-service-integration-deny-guest-http`. It requires the HTTP
signature and an intent import, zero outbound budget and no guest HTTP grant.

Read each campaign's private receipt separately. A child package refusal
qualifies admission rejection only. Signed guest execution, transaction
commit, provider acknowledgement, recipient delivery and packaged installation
are distinct results. Confirm physical retirement before reopening stores.
For a lost response, recover the original identity through the
[installed RPCs](../development/installed-transaction-rpc.md).
