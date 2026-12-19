# Native LSF bundle

Experimental standalone software, not production or hostile-multitenancy
certification. A bundle is usable only after its publisher identity, exact
source, attestations and release-specific acceptance evidence are approved.
The historical `0.1.0-alpha.3` release is source-only; this tooling does not
retroactively turn it into a verified binary release.

## Prerequisites and independent bootstrap trust

The native bundle targets **Ubuntu Server 24.04, Linux x86_64, kernel 6.8
or newer, glibc 2.39 or newer, SSE2, Python 3.12 or newer**, local POSIX
filesystems with descriptor/xattr inspection, exclusive file locks and directory
fsync, and readable `/proc/pressure/cpu` and `/proc/pressure/memory`.
Install OS packages `python3`, `libc6`, `libgcc-s1`, `coreutils`, `grep` and,
for a persistent server, `systemd` and `passwd` using your trusted OS provisioning
process. `ldd` comes from `libc-bin`. Isolated compilation additionally requires
working Landlock ABI 3 and seccomp; the real compiler probe, not a kernel version
comparison, decides availability. No Rust, guest compiler, Docker, Podman,
Kubernetes, registry, application provider, or external orchestrator is needed
to install and run the native binaries. Other distributions, ARM64 and musl are
not declared supported by this release.

The release manifest includes the exact transaction host ABI and the bundled
transaction engine version, along with the transaction schemas. The installer
checks a state-enabled configuration against that authenticated ABI. Durability
uses the protected local ext4 store and immediate commits. Enable state
explicitly in the protected node configuration before starting the service.

The archive includes a precompiled transaction example under
`examples/counter/`. Check `component.wasm` against its entry in `release.json`.
The accompanying WIT, Rust source, schema, transaction binding, Cargo lock and
guest SPDX inventory describe the update and read operations. The example
stages a little-endian 64-bit counter update before deciding whether to reject
it. A rejected update must leave the previous value readable.

After installation, check the exact files together with the installed client.
Set `PREFIX` to `/opt/lsf` for systemd or `$HOME/lsf-evaluation` for the
rootless example. No credentials or running node are required.

```bash
COUNTER="$PREFIX/current/examples/counter"
"$PREFIX/current/bin/latent" --output json --phase4 validate deployment \
  "$COUNTER/deployment.json" --capsule "$COUNTER/capsule.json" \
  --component "$COUNTER/component.wasm" \
  --transaction-binding "$COUNTER/transaction-binding.json" \
  --binding native-counter --namespace transactional-aggregate \
  --state-schema "$COUNTER/state-schema.json"
```

Expect two declared operations and `requestDispatched` set to `false`.
Compare the component, companion and schema digests with the verified files.
If they differ, stop and check the selected installation. This comparison
does not run the component or change stored data.

These files are package inputs. Publishing them requires an independently
authorized publisher and builder, current evidence and explicit state grants.
The installer leaves state disabled by default. The native VM test uses its
own temporary public test policy, which must stay out of an operator deployment.

For first initialization on a stopped systemd node, set
`state.createIfMissing` to `true` and `state.checkpointRoot` to
`/var/lib/lsf/state-checkpoint` in the protected node configuration. Run the
installed bootstrap to prepare the private directories and check them as
`lsf:lsf`.

```sh
sudo python3 -I /opt/lsf/current/lsf-install.pyz prepare-state-roots --system
```

This creates `/var/lib/lsf/state` and `/var/lib/lsf/state-checkpoint` in the
recorded data root. Both must be private mode-0700 directories on ext4. Start
the service explicitly after preflight succeeds. The installer checks that the
managed service cgroup is empty before creating either root. After first initialization,
set `state.createIfMissing` to `false` and preserve both roots for reinstall or
upgrade. If you manage a separate checkpoint path, prepare it with the same
ownership and permissions and run preflight as the service account. Snapshot
and restore destinations use the authenticated transaction recovery workflow. For
foreground operation with enforced admission, allow six seconds after the
node has stopped cleanly before starting it again so the original admission
lease can expire.

For a foreground installation, use the directory from your original install.
Set `state.checkpointRoot` to the absolute path of
`$LSF_DIRECTORY/data/state-checkpoint` in the protected configuration and
prepare the roots as the same unprivileged user.

```sh
python3 -I "$LSF_DIRECTORY/current/lsf-install.pyz" prepare-state-roots --directory "$LSF_DIRECTORY"
```

After namespace creation, stop the node cleanly and restart it so the data
operations open the new namespace. Keep the two original roots, the store
identity and configuration epoch. A missing state configuration on a host with
a state directory must fail preflight. Run the following check on the stopped
installation before activating a retained store.

```sh
python3 -I "$LSF_DIRECTORY/current/lsf-install.pyz" preflight --directory "$LSF_DIRECTORY" --retained-state
```

For a version upgrade with state enabled, the installer runs the candidate's
retained-state check against the stopped original store before selecting the
candidate. It checks the engine metadata, store identity, row and quota bounds,
and the retained records with the candidate's decoders under the original root
lock. The check opens the database read-only. If it fails, the original release
stays selected. A stateful systemd upgrade or removal also checks the node's
exit status after draining. If the service was force-stopped or reported a
shutdown failure, recover with the original release and complete a clean stop
before retrying. Pending effects and inbox records remain in the original
store.

Before executing **any downloaded installer or verifier code**, independently
provision GitHub CLI **2.96.0 or newer**, Sigstore trusted roots, and the exact
approved release version/commit through your OS/release-verification provisioning
process. Ubuntu's default `gh` package may be too old; check its version. Do not
bootstrap `gh` from an unverified binary shipped beside the LSF archive.

Publisher authentication uses GitHub artifact attestations, not a newly invented
project bootstrap key. The release identity is this exact repository and workflow:

```text
repository: KirilsTurkins/latent-service-fabric
workflow: .github/workflows/native-runtime-release.yml
OIDC issuer: https://token.actions.githubusercontent.com
certificate SAN: https://github.com/KirilsTurkins/latent-service-fabric/.github/workflows/native-runtime-release.yml@refs/tags/<approved-version>
source and signer digests: <exact-approved-40-hex-commit>
```

On a separately trusted, connected provisioning machine, the independently
installed `gh attestation trusted-root > trusted_root.jsonl` retrieves the
Sigstore Public Good and GitHub roots using GitHub CLI's maintained trust
bootstrap. Provision that file and the identity policy separately from the LSF
release directory, with protected ownership and non-writable ancestors. Root
updates/revocations are an operator trust decision, not something the installer
downloads. Never accept an archive's own roots or policy as independent trust.
See the upstream [verification manual](https://cli.github.com/manual/gh_attestation_verify)
and [offline trusted-root command](https://cli.github.com/manual/gh_attestation_trusted-root).

Provision these five release files into a private staging directory owned by
the identity that will execute the installer:

- `lsf-<version>-x86_64-unknown-linux-gnu.tar.gz`
- `lsf-install.pyz`
- `release.json`
- `SHA256SUMS`
- `SHA256SUMS.sigstore.json`, the GitHub/Sigstore attestation bundle including
  certificate and transparency verification material for the exact checksum file

For privileged installation, verify in a **root-owned 0700 directory**, not in
another user's writable downloads directory. Use an initial local SSH session
and `sudo -i`; copy the five fixed files into that directory with ordinary OS
tools, then change into it. Public trust material must have root-owned,
non-writable ancestors. For rootless evaluation, use a private user-owned staging
directory and a root-owned or same-user protected trust path.

Set `VERSION` and `COMMIT` to the independently approved version and full commit;
`TRUSTED_ROOT` to the separately provisioned absolute root-file path; and
`PUBLISHER_POLICY` to a protected absolute path outside the release directory.
Create the operator policy with OS tools, not by importing release code:

```bash
umask 077
cat > "$PUBLISHER_POLICY" <<EOF
{"schemaVersion":"latent.native-publisher-policy.v1","repository":"KirilsTurkins/latent-service-fabric","workflow":".github/workflows/native-runtime-release.yml","sourceRef":"refs/tags/$VERSION","sourceCommit":"$COMMIT","version":"$VERSION","purpose":"release"}
EOF
```

Then authenticate the checksum file and bootstrap using only the independently
installed verifier and OS tools. No downloaded Python code runs before these
commands succeed:

```bash
set -eu
umask 077
/usr/bin/gh attestation verify SHA256SUMS \
  --bundle SHA256SUMS.sigstore.json --custom-trusted-root "$TRUSTED_ROOT" \
  --repo KirilsTurkins/latent-service-fabric --hostname github.com \
  --cert-identity "https://github.com/KirilsTurkins/latent-service-fabric/.github/workflows/native-runtime-release.yml@refs/tags/$VERSION" \
  --cert-oidc-issuer https://token.actions.githubusercontent.com \
  --source-ref "refs/tags/$VERSION" --source-digest "$COMMIT" --signer-digest "$COMMIT" \
  --deny-self-hosted-runners --predicate-type https://slsa.dev/provenance/v1
sha256sum --check --strict SHA256SUMS
grep -Fx -- "$(sha256sum lsf-install.pyz)" SHA256SUMS >/dev/null
python3 -I ./lsf-install.pyz verify --version "$VERSION" \
  --release-directory "$PWD" --publisher-policy "$PUBLISHER_POLICY" --trusted-root "$TRUSTED_ROOT"
```

Only the final command executes the now authenticated bootstrap. It repeats
attestation verification, requires the certificate's exact repository/workflow,
tag, source/signing commit, issuer and GitHub-hosted runner, and then
binds version/source/target/toolchain/engine to the manifest, hashes the opened
archive descriptor, and accepts only bounded manifest-listed regular USTAR
files. There is no network access, toolchain download or `curl | sudo sh` path.
Both `--bundle` and `--custom-trusted-root` are mandatory: verification requires
no GitHub login, network fetch, transparency-log lookup or TUF refresh. The
disconnected VM gate also checks this with networking denied. The installed
manifest records non-secret verifier/root/attestation hashes and policy identity.
The attested predicate is not treated as independent authority: exact source
and signer restrictions are enforced against GitHub's OIDC certificate fields.

## Rootless evaluation

Run as an ordinary user. This explicitly selects controlled local workloads and
does not establish external publisher admission or compiler isolation:

```bash
python3 -I ./lsf-install.pyz install --directory "$HOME/lsf-evaluation" \
  --version "$VERSION" --release-directory "$PWD" \
  --publisher-policy "$PUBLISHER_POLICY" --trusted-root "$TRUSTED_ROOT" \
  --profile local-experimental-v1 --acknowledge-experimental --port 50051
python3 -I ./lsf-install.pyz run-local --directory "$HOME/lsf-evaluation"
```

The second command stays in the foreground and replaces the helper with
`latentd`. Keep that terminal open; use another local terminal for administration.
Ctrl-C initiates bounded drain. This path does not create an account, change
`/etc`, install a service or invoke systemd. Use the generated private
`$HOME/lsf-evaluation/config/client/client.json` with the packaged CLI. The
foreground command holds one installation-local lock; stop it before changing
or removing that evaluation. Running the executable directly bypasses this
installer coordination and is not the documented lifecycle path.

## Persistent server

The installer creates or strictly validates the dedicated non-login `lsf` system
account and exclusive primary group. It never runs the node as root or recursively
chowns pre-existing trees. Untracked configuration/data roots, symlinks, hard links,
extended ACLs and unexpected ownership or permissions are refused, not repaired.

For controlled local workloads, run the following as root after verification:

```bash
python3 -I ./lsf-install.pyz install --system --version "$VERSION" \
  --release-directory "$PWD" --publisher-policy "$PUBLISHER_POLICY" --trusted-root "$TRUSTED_ROOT" \
  --profile local-experimental-v1 --acknowledge-experimental --start --enable
```

For external capsules, independently provision a complete current admission
policy, then explicitly select the enforced profile:

```bash
python3 -I ./lsf-install.pyz install --system --version "$VERSION" \
  --release-directory "$PWD" --publisher-policy "$PUBLISHER_POLICY" --trusted-root "$TRUSTED_ROOT" \
  --profile external-capsule-v1 --trust-policy /root/lsf-admission-policy.json \
  --start --enable
```

This requires the **actual** `external-capsule-v1` checks: enforced admission,
protected credentials/trust, approved exact compiler, protected host key,
Landlock/seccomp readiness, compatible host ABI/runtime and authenticated native
loading. The installer creates one fresh 32-byte host key exclusively for this
profile, outside data and cache. Existing keys are never overwritten. Missing
trust or failed checks leave the transaction unactivated. Supply the missing
prerequisite and repeat the exact authenticated command with `--resume`; do not
remove the profile marker, weaken the profile, use fixture signing identities,
regenerate a key, or enable in-process compilation to get past a failure.

Omitting `--start` never starts a stopped service. Omitting `--enable` never enables
boot startup. Existing enablement is preserved on reinstall/upgrade. A start
must pass finite authenticated `latent node get` activation-readiness checks;
`active`, an open port, or successful `check-config` alone is not readiness.

### Layout and credentials

| Path | Ownership and purpose |
| --- | --- |
| `/opt/lsf/releases/<version>` | Root-owned immutable native tools, example, metadata and license texts. |
| `/opt/lsf/current` | Installer-managed relative pointer, never service-writable. |
| `/opt/lsf/installed.json` | Non-secret version, file, publisher and owned-root inventory. |
| `/etc/lsf/node.json` | Root:`lsf` 0640 credential-bearing configuration; no live reload. |
| `/etc/lsf/client/client.json` | Root-only 0600 client credential in a root-only directory. |
| `/etc/lsf/private/native-aot.key` | `lsf` 0600, private service-owned parent, external profile only. |
| `/var/lib/lsf` | `lsf` 0700 persistent catalogs, profiles, deployments and operation identities. |
| `/var/cache/lsf` | `lsf` 0700 bounded replaceable native caches; never key authority. |
| `/etc/systemd/system/lsf.service` | One root-owned service for the node, not per capsule. |

The existing protocol uses one unique random bearer credential copied into
separately protected node and client documents; these are not reusable project
defaults. Tokens and key bytes never appear in arguments or normal diagnostic
output. The service readiness helper creates a private short-lived client file
from the node's already-authorized credential and removes it after the read-only
checks. Administration stays on literal IPv4 loopback. No public bind, firewall
rule, reverse proxy, TLS bypass, cluster, or application HTTP ingress is configured.

## First retained invocation

For the local profile, in the second local terminal set `PREFIX` to `/opt/lsf`
(root administrator) or `$HOME/lsf-evaluation` (ordinary user), and `CLIENT` to the
corresponding private client path above. Create a private results directory:

```bash
umask 077
mkdir -m 700 lsf-first-invocation
cd lsf-first-invocation
CLI="$PREFIX/current/bin/latent"
EXAMPLE="$PREFIX/current/examples/echo"
"$CLI" --config "$CLIENT" --output json release publish \
  --manifest "$EXAMPLE/capsule.json" --component "$EXAMPLE/echo-capsule.wasm" \
  --contracts "$EXAMPLE/contracts.json" --operation-id native-example-publish \
  --expected-generation 0 > published.json
python3 - "$EXAMPLE/deployment.json" <<'PY'
import json, sys
with open(sys.argv[1]) as source:
    deployment = json.load(source)
with open("published.json") as source:
    release = json.load(source)["data"]["release"]
deployment["spec"]["release"] = release["digest"]
deployment["spec"]["publication"] = release["publication"]["id"]
with open("deployment.json", "x") as target:
    json.dump(deployment, target)
PY
"$CLI" --config "$CLIENT" --output json deployment apply deployment.json \
  --expected-generation 0 --expected-state-version 0 --operation-id native-example-deploy
"$CLI" --config "$CLIENT" --output json invoke --service examples/echo \
  --contract examples:echo/api@0.1.0 --function echo --input "$EXAMPLE/input.json" \
  --activation-id native-example-first --cpu-fuel 1000000 --memory-bytes 4194304 \
  --log-bytes 16384 --wall-time-ms 5000 --rpc-timeout-ms 5000
```

The zero deployment-state precondition is for a fresh node only. Read the current
`deployment get echo-production --operation-snapshot` state on a nonempty node;
never replace a stale precondition automatically. Each mutation is issued once.
On an uncertain response, query the exact publication/deployment operation ID
or activation ID; do not blindly replay. **Do not delete this deployment.**
After server reboot, invoke again with a new activation ID to exercise retained
publication and deployment identities, not a new publish/deploy sequence.

Raw publication is not accepted by enforced admission. For the external profile,
an authorized publisher must separately supply a signed package/evidence for
the exact bundled component and the operator's policy. Use `release publish-package`
with that evidence and retain the returned publication reference. Neither the
runtime bundle signature nor its SBOM grants capsule publication authority.
No private package-signing key or expiring synthetic trust is installed by default.

## Status, drain and hardening

```bash
systemctl status lsf.service --no-pager
journalctl -u lsf.service -n 80 --no-pager
sudo -u lsf python3 -I /opt/lsf/current/lsf-install.pyz preflight --system
sudo -u lsf python3 -I /opt/lsf/current/lsf-install.pyz readiness --system
systemctl restart lsf.service
systemctl stop lsf.service
```

SIGTERM is the drain/shutdown operation. The installer accepts node drain
intervals up to five seconds. The service allows 90 seconds for the runtime's
separate cleanup/transport/worker joins, then terminates the entire owned cgroup.
`KillMode=mixed` initially signals the main node so it can cancel and reap its
compiler children; forced killing is failure, not a clean shutdown proof. Check
the node's final `stopped` record with `clean:true`. Restart bursts are bounded.

Managed systemd upgrade and removal require the unified cgroup-v2 hierarchy at
`/sys/fs/cgroup`. After stopping, the installer checks the fixed
`system.slice/lsf.service` group even if systemd has cleared `ControlGroup`.
An existing group must report `populated 0` in `cgroup.events`; an empty
`cgroup.procs` file alone does not exclude live processes in descendant groups.
An absent service group is accepted only after the v2 hierarchy is observed.
Missing, unreadable or malformed event files are a failed retirement check,
not permission to continue; restore observability and retry without removing
state, changing cgroup paths or weakening the shutdown checks.

The unit restricts privileges, writable paths and core dumps. It deliberately
does not use `MemoryDenyWriteExecute`, PID hiding, a second blanket syscall filter
or private-user remapping: Wasmtime executable mappings and the approved compiler's
proc/descriptor authentication must remain possible. Do not weaken the compiler
sandbox or run as root to accommodate a hardening failure. Service resource
limits are whole-node administrative limits, not per-activation budgets or measured
RSS. Dormant deployments allocate no additional processes, services or listeners.

## Reinstall, upgrade and recovery

### Compare an installed release before scheduling downtime

From the authenticated **target** download, run the usual offline verification
with the installation location. Use the same verifier, publisher policy and
trust root you checked during bootstrap. For an existing managed node run as
root with `--system`. For a rootless node run as its owner and replace
`--system` with `--directory "$HOME/lsf-evaluation"`.

```bash
python3 -I ./lsf-install.pyz verify --system --version "$VERSION" \
  --release-directory "$PWD" --publisher-policy "$PUBLISHER_POLICY" \
  --trusted-root "$TRUSTED_ROOT"
```

Review the `transition` object. Compare `installed` and `target` for the
source commits, archives, LICENSE and NOTICE digests, compiler, host ABI,
storage engine and systemd unit. Read the actual target terms supplied with
the release. A digest identifies a file and cannot grant permission.
`upgradeRequired` identifies a version change. A non-null
`compilerApprovalSha256` identifies the separate, exact compiler decision.
Verify that value against the signed manifest before approving it.

If the node enables `rendererProfile`, compare both
`angularContractSha256` values before planning a version change. This is
the file hash of `config/angular-renderer.json`. Its `profileDigest`
identifies the adapter used by published web applications. An absent or
different contract on an active Angular installation refuses the upgrade.
Keep the original runtime and its catalogs intact. Rebuild and admit the
web package against the target profile on a separate installation and
check its routes before planning a migration. Disabling the renderer does
not convert a retained package. Installations without this optional profile
can use the ordinary compatibility checks.

This comparison uses the existing installer lock. It reads the protected
settings without starting or stopping a service, extracting the candidate,
opening the business store or writing a journal. With a retained installation
the status is `removed`. A successful comparison still reports
`storageChecked: false`. Schedule the backup and stopped-store checks below.

To bind a maintenance window to this review, save the full
`transition.sha256`, including `sha256:`, as `REVIEWED_TRANSITION`.
Add `--expect-transition-sha256 "$REVIEWED_TRANSITION"` to your install
command along with the applicable profile and upgrade flags. The installer
compares the release, installation, recorded roots and state settings under
its lock before journaling. A mismatch leaves the existing selection intact.
Review the changes before choosing another digest. An interrupted install
requires the same argument on `--resume`. This pin covers the selection
and settings at the start of installation. It cannot replace current
authorization, an explicit compiler approval, or the actual storage checks.

### Replace or recover an installation

Repeat the exact signed install command for idempotent same-version repair/check;
configuration, credentials, keys and catalogs remain unchanged. Durable audit
is explicitly enabled for managed publication/deployment receipts. Conflicting
operations serialize under a descriptor lock. A failure or interruption before
commit retains `transaction.json`; retry **the same verified release and profile**
with `--resume`. There is no automatic binary rollback or profile fallback.
Corrupt journals, partial credential/key writes, unknown files or substitutions
fail closed and require a stopped-node restoration of a verified complete backup.

Different versions require `--upgrade`, a signed `compatibility.upgradeFrom`
entry matching the installed version, source commit and archive digest, and
successful candidate `check-config` under the service identity. A running
server upgrade also requires `--start`. Keep at most four release inventories.
Dependencies must match. A retained store requires compatible Wasmtime, host
ABI and transaction formats. The installer performs no data migration.

### Upgrade from beta.0 to beta.1

The supported predecessor is the published `0.1.0-beta.0` Linux archive.
The new runtime uses Wasmtime 48.0.12 in place of 48.0.11. The installer
checks the reviewed engine identities, unchanged loader requirements,
host ABI and redb 5.0.1 storage format. It preserves compatible state.
Another build under the same version string has a different identity.
Check renderer compatibility before replacing a node with active web
publications.

1. Schedule downtime. Stop the old node, back up the complete installation
   as described below, and retain the original verified download separately.
2. [Verify the beta download](#prerequisites-and-independent-bootstrap-trust).
   Use its installer to inspect the existing installation as shown above.
   Check the source, compiler, license and archive identities. Save the
   mandatory `transition.sha256` in `REVIEWED_TRANSITION`.
3. As the original rootless owner, run the following in the new download.
   Keep the same installation directory and port.

```bash
python3 -I ./lsf-install.pyz install --directory "$HOME/lsf-evaluation" \
  --version "$VERSION" --release-directory "$PWD" --publisher-policy "$PUBLISHER_POLICY" \
  --trusted-root "$TRUSTED_ROOT" --profile local-experimental-v1 --acknowledge-experimental \
  --upgrade --expect-transition-sha256 "$REVIEWED_TRANSITION" --port 50051
python3 -I ./lsf-install.pyz run-local --directory "$HOME/lsf-evaluation"
```

For a system service repeat the [original install command](#persistent-server)
from the verified beta download, preserving the original profile. Add
`--upgrade --expect-transition-sha256 "$REVIEWED_TRANSITION"`. For enforced
admission, also pass `--approve-compiler-sha256` with the reviewed compiler
digest. Keep the existing admission policy and signing authority.

Check readiness and invoke the retained deployment. Its publication ID
and component digest must match your pre-upgrade record. For an existing
store, look up an earlier committed command and rejection using their
original identities, then make a fresh read at the required minimum view.
Verify the namespace incarnation and reconcile pending effects before
resuming delivery. A stateless node acquires no state authority during
an upgrade.

Recovery requires the matching complete backup. A binary downgrade cannot
restore business history or undo external actions.

### Check existing transaction state

For an existing stateful installation, the candidate checks retained
transaction formats after physical stop and before release selection. The
same check runs when reinstalling a removed runtime that kept its state,
including the same version. The candidate must find the original store mode,
checkpoint and owner locks. It compares the dispatch epoch, clock floor and
enrolled inbox history against the stopped store. The check cannot repair a
missing marker or create a new checkpoint. If it fails, keep the store,
external checkpoint, catalogs and configuration together. Restore the
complete matching backup if they were separated. A held owner requires a
clean stop before another attempt.

For an initial installation, use ordinary preflight and start the node once
before testing retained state. Even with `createIfMissing`, two empty roots
cannot prove that a previous installation survived. When local immutable
payloads are configured, retain the original `provider-blobs-<id>` directory
with its owner, lock, object files and durable mode. Candidate checks reopen
that directory, verify its binding and read the bytes required by the retained
state, results and effects. A missing owner, changed provider epoch or corrupt
object prevents activation. The check cannot enable retention on an ordinary
provider or grant access to any payload.

If that check refuses an upgrade of a running systemd service requested with
`--start`, the installer verifies the original release, unit and retained store,
then starts the still-selected original service and checks authenticated
readiness. The candidate remains unselected, the upgrade returns an error, and
its journal remains available for an explicit `--resume`. An originally stopped
service stays stopped.

For a refused rootless upgrade, use the independently verified candidate
bootstrap to run the still-selected original release explicitly.

```bash
python3 -I ./lsf-install.pyz run-local --directory "$LSF_ROOT" --original-after-refused-upgrade
```

This checks the original release inventory and uses the existing exclusive run
lock. It preserves the refused upgrade journal. Stop the original node cleanly
before retrying the same verified upgrade with `--resume`. Once the candidate
passes retained-state preflight, use that same verified candidate and
`--resume` to finish any interrupted activation.

New examples never overwrite operator configuration. An external-profile compiler
change additionally requires `--approve-compiler-sha256` with the exact new
authenticated digest. Only that explicitly approved configuration field changes,
after bounded shutdown; credentials, host key, all other settings and admission
policy remain intact. A temporary protected prospective config probes the new
compiler before activation. Changing the publisher workflow requires a separate
reviewed policy; candidate identities cannot silently upgrade into releases.

The installer checks the compiler decision and any operator-modified service
unit before journaling a new transition. If an earlier installer interrupted
an upgrade solely because it recorded no compiler approval, first confirm
the original release is still selected. With this installer, repeat the
same upgrade and supply both `--resume` and the independently approved
`--approve-compiler-sha256` value. Only the exact compiler in the original
target is eligible. A different target or previously recorded approval
is refused. Never delete the journal to work around a refusal.

Before a supported upgrade, stop the service, verify `MainPID=0` and an empty
owned compiler cgroup, and make a private, consistent backup of `/etc/lsf`,
`/var/lib/lsf`, the installed manifest and exact verified release. Include the
profile marker, admission generations, clock floors and operation ledgers.
Preserve the catalog's internal content-addressed hard links in the backup;
flattening them into unrelated copies changes its shared-content representation.
Validate backup hard links as backward references to regular files inside the
selected data/cache roots, never credentials, symlinks or outside paths.
Do not copy live catalogs and call that a consistent backup. Keep backups
outside caches and protect them like credentials. Restoring requires a stopped
node and its compatible original release/config/key/state set. Switching to an
old executable does not undo a storage-format migration. Runtime upgrade/recovery
is separate from capsule rollout/rollback.

## Removal and separately confirmed purge

Keep the independently verified bootstrap/release files outside the installation.
Use that bootstrap as root for system removal or as the evaluation owner for
local removal:

```bash
python3 -I ./lsf-install.pyz remove --system
python3 -I ./lsf-install.pyz status --system
python3 -I ./lsf-install.pyz purge --system --confirm-installation "$INSTALLATION_ID"
```

For a rootless installation, replace `--system` with
`--directory "$HOME/lsf-evaluation"` after stopping the foreground node.
Removal stops/disables only the installed node service, removes only verified
tracked runtime/unit files, and retains config, client credentials, keys, catalogs
and caches. Reinstall the same verified release to recover the retained deployment.
Modified binaries or units are not deleted blindly. A stopped partial removal
is resumable by repeating removal.

Purge is a separate command, requires the non-secret installation ID returned by
install/status and a completed removal, validates the original root inode/device
identities, refuses symlinks, mounts, unexpected types and excessive walks, and
deletes only that installation's owned roots. Interrupted purge is resumable with
the same ID. The dedicated account and installer lock directory are retained to
avoid UID reuse and lock-inode races. Purge is irreversible without a backup.
The non-secret `installed.json` becomes a `purged` tombstone before the purge
journal is removed. This makes interruption during finalization safely resumable;
it contains no retained credentials or catalog contents. A fresh installation
after completed purge gets a new installation ID and fresh credentials.
For catalog hard links, purge first counts the complete inode reference set inside
each selected root and compares it with the actual link count. Any outside
reference refuses the entire root before deletion. Only fully contained sets are
unlinked; protected configuration, trust and executable reads still require
single-link files.
