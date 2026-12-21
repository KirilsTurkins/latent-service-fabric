# Install or build LSF

Choose the **developer toolkit** to create and test an application, or the
**native Linux runtime** for a persistent standalone server. The target version
is **0.1.0-beta.1**. Check [GitHub Releases](https://github.com/KirilsTurkins/latent-service-fabric/releases)
for the signed assets before starting. The developer toolkit includes a disposable
test node and six compiler choices. The server runtime has its own installer,
security profiles and systemd service. Use the same version throughout.

For transactions, choose the transaction compiler and provision protected
storage on the execution host. A default stateless node will refuse the
transaction profile. For older downloads, select the matching website version.

## Choose your starting point

| What you want to do | Follow this guide |
| --- | --- |
| Create and test a local application | [Install the launcher and build an application](start/application-development.md) |
| Try a server without administrative privileges | [Rootless evaluation](how-to/install-lsf.md#try-a-native-server) |
| Install a persistent Linux server | [Native installation below](#install-the-native-runtime) |
| Test a write, rejection and restart on an installed node | [Native counter](#check-a-native-counter-after-installation), using a signed publication and a fresh namespace |
| Build and inspect LSF itself | [Run your first node from source](start/first-node.md) |
| Write a capsule after starting a node | [Create a capsule](component-development/creating-a-capsule.md) |
| Connect an existing application | [Use a client SDK](learn/use-a-client.mdx) |
| Serve a static website | [Deliver a website](how-to/deliver-a-website.md), including Angular/PrimeNG and Docusaurus builds |
| Render Angular on the server | [Angular walkthrough](learn/build-and-deliver-angular.mdx) |
| Run a node in a Linux container | [Container runtime](operations/container-runtime.md), storage, private probes and ownership handover |
| Change LSF itself | [Contribute](contribute/index.md) and [install the contributor toolchain](development/toolchain.md) |

Running an SDK client does not install or start the node. Start one node first,
then use its local connection profile in your application. Management RPCs stay
on loopback; for a remote server, use a local SSH session. Application HTTP
traffic uses a separately configured [HTTP listener](reference/http-ingress.md).

## Native installation requirements

The native installer targets **Ubuntu Server 24.04 on x86_64**, with kernel 6.8+,
glibc 2.39+, SSE2 and Python 3.12+. It checks filesystem locking/synchronization,
protected files, dynamic libraries and host pressure observations under the
intended node identity. External capsule execution also needs the approved
Landlock ABI 3/seccomp compiler sandbox.

The release includes authenticated acceptance receipts for the published
archive. They cover the local and enforced profiles, reboot, a retained
deployment, recovery and the [upgrade from beta.0](../packaging/linux/INSTALL.md#upgrade-from-beta0-to-beta1).
Review the [execution profiles](runtime/execution-security-profiles.md)
before selecting a node configuration.

No container runtime is required for native installation. OCI registries distribute
application packages independently of how you install LSF itself.

## Install the native runtime

Download the archive, `release.json`, `lsf-install.pyz`, `SHA256SUMS` and
`SHA256SUMS.sigstore.json` from the selected release. Do not use the `dev-native-`
assets for a server. They belong to the disposable development toolkit.

On a connected machine with a trusted GitHub CLI, this Bash command selects
just the five server files from the beta release. Use a private transfer
directory and check the version against the approval for your server.

```bash
set -eu
umask 077
VERSION=0.1.0-beta.1
Transfer=$(mktemp -d "$HOME/lsf-release.XXXXXXXX")
Archive="lsf-$VERSION-x86_64-unknown-linux-gnu.tar.gz"
gh release download "$VERSION" --repo KirilsTurkins/latent-service-fabric \
  --dir "$Transfer" --pattern "$Archive" --pattern release.json \
  --pattern lsf-install.pyz --pattern SHA256SUMS --pattern SHA256SUMS.sigstore.json
for file in "$Archive" release.json lsf-install.pyz SHA256SUMS SHA256SUMS.sigstore.json
do
  test -s "$Transfer/$file"
done
printf 'Files to verify in %s\n' "$Transfer"
```

A completed download only confirms that all five files arrived. On the target,
use a new private directory owned by the installer account. For systemd that
account is root. Obtain the approved tag commit and trust roots separately.
Authenticate the checksum file and verify the downloads before running the installer.

The [bundled installation instructions](../packaging/linux/INSTALL.md) cover the
complete procedure, including exact command syntax and verification inputs:

1. [Verify the publisher and bundle](../packaging/linux/INSTALL.md#prerequisites-and-independent-bootstrap-trust)
   before running downloaded code. Obtain trust roots and the approved identity
   policy independently of the bundle.
2. Choose [rootless evaluation](../packaging/linux/INSTALL.md#rootless-evaluation)
   for a foreground process in private user-owned directories, or
   [persistent server installation](../packaging/linux/INSTALL.md#persistent-server)
   for a non-root systemd service.
3. Configure the selected profile and credentials, start the node, and check
   [authenticated readiness](../packaging/linux/INSTALL.md#status-drain-and-hardening).
4. [Deploy and invoke the bundled example](../packaging/linux/INSTALL.md#first-retained-invocation)
   before delivering your own applications.
5. Use [consistent backups and recovery](../packaging/linux/INSTALL.md#reinstall-upgrade-and-recovery)
   when changing installations. Check the declared upgrade pair before upgrading.

The installer does not configure public management access, firewall rules,
reverse proxies, application HTTP ingress or clusters. One service owns the node
and its transient compiler children; it does not create a service process per
capsule.

[Removal and purge](../packaging/linux/INSTALL.md#removal-and-separately-confirmed-purge)
are separate operations. Review the retained data and backup requirements before
choosing destructive purge.

## Check a native counter after installation

Use this check on a **fresh, isolated installation** to see a committed
write, a durable rejection and a read that survives restart. The bundled
[native counter](../packaging/linux/examples/counter/component.rs) takes
two [positional arguments](../packaging/linux/examples/counter/world.wit).
It uses no broker. The [six-language tutorial](learn/create-a-stateful-capsule.mdx)
has a different contract and also publishes events. Use separate stores for
the two exercises because both use the same example namespace.

### Prepare the test as the operator

1. Set `PREFIX` to `/opt/lsf` for the service or the absolute foreground
   installation directory. [Check the five counter files](reference/operator-cli.md#check-a-deployment-offline)
   under `$PREFIX/current/examples/counter`. Expect two operations and
   `requestDispatched: false`.
2. On the stopped node, configure [managed state and checkpoint directories](development/installed-transaction-rpc.md#prepare-managed-directories)
   on local ext4, enforced admission, audit, capability policies and the
   `phase4` budget profile. Authorize the signed package and its builder.
   Installing the runtime does not sign your application or grant state access.
3. [Publish the signed package](package-delivery.md) and save its publication
   ID as `Publication`. Use deployment `native-counter` for service
   `examples/native-counter`. Both `update` and `query` will use route
   and binding `native-counter`.
   Set up the state provider and grant the operator namespace creation and
   inspection. Give the invocation caller only the approved counter operations
   and access to its own results. Keep their absolute CLI configuration paths
   in `OperatorConfig` and `InvokeConfig` respectively.
4. Start with an unbound namespace and no other application data in this
   test store. The [VM exercise](../tools/native_vm_counter.py) shows the
   package, authority and lifecycle steps with temporary test identities.
   Keep those credentials and grants out of real deployments.

In Bash, start in a new private directory with the four variables above
set. Create the namespace once. Confirm the following example quotas fit
the operator's configured tenant limits first.

```bash
set -euo pipefail
umask 077
Counter="$PREFIX/current/examples/counter"
cli=("$PREFIX/current/bin/latent" --phase4 --output json --rpc-timeout-ms 120000)
scope=(--namespace transactional-aggregate --incarnation 1)
python3 - "$Counter/transaction-binding.json" <<'PY'
import json, sys
from pathlib import Path
binding = json.loads(Path(sys.argv[1]).read_bytes())
quota = dict(stateKeys="64", stateBytes="4194304", resultRows="64",
             resultBytes="8388608", effectRows="96", effectBytes="4194304",
             payloadBytes="4194304", recoveryBytes="1048576")
with open('namespace.json', 'x') as out:
    json.dump(dict(stateSchema=binding['stateSchema'], quota=quota), out)
PY
"${cli[@]}" --config "$OperatorConfig" state create "${scope[@]}" \
  --authorization-publication "$Publication" --operation-id create-counter \
  --expected-generation 0 --configuration namespace.json
```

Check `data.auditAcknowledgement`. If the reply is lost, use
`state operation` with the same namespace, incarnation, publication and
operation ID. After creation, stop cleanly. Set `state.createIfMissing`
to `false`, install the two operation entries, restart and
[prepare the publication](reference/operator-cli.md#commands).

### Commit once and reject once

In the same shell, copy the signed deployment's resource limits with a
shorter timeout. The query has no write or effect allowance.

```bash
python3 - "$Counter/deployment.json" <<'PY'
import json, sys
from pathlib import Path
limits = json.loads(Path(sys.argv[1]).read_bytes())['spec']['resources']
write = dict(limits, wallTimeLimitMillis=20000)
read = dict(write, stateWriteBytes=0)
for name, data in [('write', write), ('read', read), ('query', []),
                   ('commit', [7, False]), ('reject', [90, True])]:
    with open(name + '.json', 'x') as out:
        json.dump(data, out)
PY
caller=("${cli[@]}" --config "$InvokeConfig" transaction)
target=("${scope[@]}" --service examples/native-counter --route native-counter
        --contract examples:native-counter/api@1.0.0)
"${caller[@]}" invoke "${target[@]}" --function update --client-key counter-commit \
  --input commit.json --budget write.json > committed.json
minimum=$(python3 -c 'import json; print(json.load(open("committed.json"))["data"]["command"]["commit"]["committedVersion"]["data"])')
rc=0
"${caller[@]}" invoke "${target[@]}" --function update --client-key counter-reject \
  --input reject.json --budget write.json > rejected.json || rc=$?
test "$rc" -eq 3
```

Check `data.command.outcome` in both files. Expect
`COMMAND_OUTCOME_COMMITTED` and `COMMAND_OUTCOME_REJECTED`. Exit 3
reports a declared error. The second request stages an addition of 90 and
then rejects it. Only the first changes the count. If a reply is lost,
stop submitting commands. In a new shell restore the variables and the
`cli`, `caller`, `scope` and `target` arrays. Run only the matching lookup
below. Never infer a rejection from a timeout.

### Recover and read after restart

Restart the node with the original protected directories. Keep the same
shell, inputs and caller. A retained rejection still returns exit 3.

```bash
original=("${scope[@]}" --authorization-publication "$Publication" --operation update)
"${caller[@]}" lookup "${original[@]}" --client-key counter-commit
rc=0
"${caller[@]}" lookup "${original[@]}" --client-key counter-reject || rc=$?
test "$rc" -eq 3
"${caller[@]}" query "${target[@]}" --function query --minimum-view-version "$minimum" \
  --input query.json --budget read.json > view.json
python3 - <<'PY'
import base64, json
from pathlib import Path
payload = json.loads(Path('view.json').read_bytes())['data']['invocation']['result']['value']['payload']
print(json.loads(base64.b64decode(payload['data'], validate=True)))
PY
"${cli[@]}" --config "$OperatorConfig" state inspect "${scope[@]}" \
  --authorization-publication "$Publication"
```

The lookup returns each original command ID and outcome. The fresh view
returns 7. Expect `data.namespace.commandCount` to remain `"2"` and
`pendingEffectCount` to be `"0"`. The read creates no command. For a
missing first response, take `minimum` from the committed lookup's
`data.command.commit.committedVersion.data` before querying. If either
outcome is uncertain, follow [original command recovery](operations/transaction-recovery.md#preserve-the-original-command).

Stop the test installation cleanly. Keep the store and checkpoint together
for another lookup, or follow [removal and separate purge](../packaging/linux/INSTALL.md#removal-and-separately-confirmed-purge)
for the disposable installation. Remove the private input and receipt files
only when you no longer need to recover those commands.

## Building a native release

Maintainers use the [native release gate](development/native-release-gate.md).
It requires a clean reviewed source, matching package versions, real VM checks
for the exact archive, independent publisher verification and explicit publication
approval. Building a candidate or passing ordinary CI does not publish a release.
