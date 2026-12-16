# Native release gate

This is the maintainer gate for [native standalone installation](../installation.md)
and [#308](https://github.com/KirilsTurkins/latent-service-fabric/issues/308).

## Published alpha.5 evidence

**The native `0.1.0-alpha.5` release is published and independently verified.**
[Promotion #721](https://github.com/KirilsTurkins/latent-service-fabric/pull/721) integrated the complete reviewed development
tree at `f6d8f32177208b60a68f14070f549f927052dd48`. [Exact-source CI 36462067906](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36462067906) and
[protected native release 36470347745](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36470347745) passed.
The maintainer's September 28 instruction authorized this publication and the
matching website deployment after the required checks.

The [public release](https://github.com/KirilsTurkins/latent-service-fabric/releases/tag/0.1.0-alpha.5) includes the authenticated
native archive, original acceptance evidence and the newly qualified developer
toolkit. [Independent public-download verification](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/native-release-alpha5.json)
checked all ten native assets, 469 archive files,
the exact hosted publisher/source/signer identities and the committed developer
selection. The native archive is `lsf-0.1.0-alpha.5-x86_64-unknown-linux-gnu.tar.gz`, 30,519,375 bytes,
SHA-256 `873e597e5b3f4694e2204bf58b05d1be41a624927f02ef25be5ab5899f071725`.

| Original public evidence | Qualified scope |
| --- | --- |
| [Native release acceptance](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.5/native-release-acceptance.json) | Actual release source, successful CI, archive identity, published alpha.4 predecessor and both complete VM profiles. |
| [Local experimental VM](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.5/local-experimental-v1.json) | Native installation, retained invocation, real reboot, stopped recovery and removal lifecycle, non-root foreground evaluation, alpha.4 upgrade and unsupported downgrade rejection. |
| [External capsule VM](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.5/external-capsule-v1.json) | Persistent lifecycle and alpha.4 upgrade with enforced admission, isolated compilation, protected key rejection and interrupted-install recovery. |
| [VM evidence attestation](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.5/VM-EVIDENCE.sigstore.json) | Publisher identity binding for the original acceptance and both VM receipts. |
| [Packaged developer review](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/developer-toolkit-36440862340/README.md) | Fresh alpha.5 bundles, six-language execution, Windows/WSL2 and native Windows, direct Linux, SSH, devcontainer and interrupted-operation recovery. |

Both native profiles report `acceptanceComplete:true`, empty `gaps`, changed
boot IDs and successful guest phases. The supported upgrade pair is published
alpha.4 source `2d6cc2eafc0a17dfe573be4252fa49835bebbbd6` to the exact alpha.5 source
above. Installer/configuration formats remain 1 with no migration selected;
this evidence does not extend compatibility to arbitrary alpha versions.

The developer bundles retain their original candidate workflow/source identities
and their separate disposable-test purpose. The standalone server archive has
its own release identity. Azure/ACA/ACR and network filesystems remain unqualified.
See the [promotion runbook](../operations/native-release-promotion.md) for future
releases; historical evidence below keeps its original identities.

## Published alpha.4 evidence

**The native `0.1.0-alpha.4` release is published and independently verified.**
[Promotion #606](https://github.com/KirilsTurkins/latent-service-fabric/pull/606)
integrated the runtime at `2d6cc2eafc0a17dfe573be4252fa49835bebbbd6`.
[Exact-source CI 36275367177](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36275367177)
and [protected native release 36278662081](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36278662081)
both passed. The maintainer's September 26 instruction authorized promotion,
publication and subsequent guide corrections without another approval.

The [public release](https://github.com/KirilsTurkins/latent-service-fabric/releases/tag/0.1.0-alpha.4)
contains the authenticated runtime bundle and original acceptance evidence.
Independent verification checked all ten native public assets, the 466 archive
entries, exact source and signer identities, the developer selection, and the
public acceptance and VM attestations. The archive is
`lsf-0.1.0-alpha.4-x86_64-unknown-linux-gnu.tar.gz`, 29,453,861 bytes, SHA-256
`a823a3c5b06ee81a09e39053451e768ee7b22199e37c3b524f89843db7b045b3`.

| Original public evidence | Qualified scope |
| --- | --- |
| [Native release acceptance](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.4/native-release-acceptance.json) | Actual release source, successful CI, archive identity, declared predecessor and both complete VM profiles. |
| [Local experimental VM](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.4/local-experimental-v1.json) | Native systemd installation, repeat installation, real reboot, retained invocation, consistent stopped backup/restore, removal/reinstallation, scoped purge, rc.2 upgrade and unsupported downgrade rejection. The separate rootless run executes as UID 1000 without systemd. |
| [External capsule VM](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.4/external-capsule-v1.json) | The same persistent lifecycle with enforced admission and isolated compilation, protected key rejection, and recovery of an interrupted unactivated installation without key replacement. |
| [VM evidence attestation](https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-alpha.4/VM-EVIDENCE.sigstore.json) | Publisher identity binding for the original acceptance and both VM receipts. |

Both profiles report `acceptanceComplete:true`, empty `gaps`, changed boot IDs
and successful guest phases. They authenticate the publisher before running
downloaded bootstrap code; tampered, unsigned and wrong-repository/source inputs
are rejected. The guests use only provisioned OS and verification prerequisites,
with no guest package installation or container runtime. The node runs as its
unprivileged service identity, and compiler children are reaped.

The actual supported native upgrade pair is rc.2 source
`a53b7b219a46f6ca91ae7bc7830669f8aa4bbe2e` to the final source above. Configuration,
credentials, host keys and retained publication/deployment state survive the
tested reinstalls and declared upgrade. This does not promise arbitrary alpha migrations or downgrade
compatibility. Keep the final runtime tag and historical alpha tags immutable;
later documentation publication has its own source identity.

## Current-format native foundation

The immutable `0.1.0-alpha.4-rc.2` foundation identifies source
`a53b7b219a46f6ca91ae7bc7830669f8aa4bbe2e`. Its exact-source
[CI run 35807320818](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35807320818)
and [nonpublishing release run 35811188306](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35811188306) passed. Both clean-VM profiles
used the release-workflow/tag identity and the same authenticated archive;
the [retained receipt](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/native-foundation-35811188306.json) records its SHA-256,
real boot IDs, receipt hashes and independent publisher verification.

The distinct `0.1.0-alpha.4` source declared only that observed foundation in its release-time compatibility file. Both versions
use current publication-aware catalog formats and HTTP table/receipt format 2.
Installer and node configuration format 1 remain current. No obsolete storage
reader or migration is restored for this compatible pair.

The earlier immutable `0.1.0-alpha.4-rc.1` tag identifies source
`010c1c0605533a9f8a51a36e8b45265baa6255bb`. Its maintained CI passed in
[run 35757424832](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35757424832),
and [nonpublishing release run 35763422270](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35763422270)
passed both clean-VM profiles. Its
[retained receipt](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/native-foundation-35763422270.json) keeps that
historical evidence and the unfulfilled compatible-pair criterion. This source
can write obsolete HTTP table format 1 and is no longer a declared predecessor.
Do not move its tag, rewrite its receipts or reinstate a legacy storage reader.

The foundation remains unpublished and honestly reports
`acceptanceComplete:false`: it has no selected predecessor of its own. Its
scoped success does not complete #308 or change the final bundle's independent
acceptance requirements.

## Historical compatible-upgrade rehearsal

The removed `0.1.0-alpha.4` tag formerly identified
`193d52c37635026de416feffd4a2dfd57d082451`, merged through
[PR #537](https://github.com/KirilsTurkins/latent-service-fabric/pull/537) after
[exact-source CI 35818046307](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35818046307) passed.
[Nonpublishing release run 35821200294](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35821200294)
then authenticated its rehearsal archive and passed both real VM profiles with
`acceptanceComplete:true` and empty `gaps`. The
[retained original receipts and independent verification](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/native-upgrade-35821200294/README.md)
bind the source, harness, release certificate, archive and exact rc.2 predecessor.

Both profiles exercised real reboot, retained invocation, recovery/removal and
the rc.2-to-alpha.4 upgrade with unsupported downgrade rejection. The local
profile also exercised non-root foreground evaluation. This proof uses current
storage formats; it introduces no obsolete reader or compatibility shim.

The cancelled publication run must not be resumed. The final release-branch
merge was qualified independently by run 36278662081, which rebuilt and
authenticated the new archive and reran both profiles before protected publication.
Do not use the rehearsal archive's digest as the digest of a later rebuild or
claim that a release exists from these nonpublishing receipts.

## Publisher identity and offline verification

The publisher is `KirilsTurkins/latent-service-fabric`, specifically
`.github/workflows/native-runtime-release.yml@refs/tags/<approved-version>`,
authenticated by GitHub's OIDC issuer `https://token.actions.githubusercontent.com`.
Both source and signer commit must equal the independently approved full commit.
Only GitHub-hosted runners are accepted. The checksum inventory authenticates the
archive, manifest and bootstrap; downloaded Python is never the first verifier.
An independently provisioned GitHub CLI 2.96.0+, Sigstore roots and exact identity
policy are prerequisites. The [operator verification commands](../../packaging/linux/INSTALL.md#prerequisites-and-independent-bootstrap-trust)
use local attestation material and roots without GitHub login or online refresh.

The dedicated candidate workflow has a **different** certificate identity:
`.github/workflows/native-runtime.yml@refs/heads/<candidate-branch>`. Its exact
source policy requires `--allow-candidate`; it cannot silently become release
authority. Neither a new project Ed25519 bootstrap key nor an artifact-supplied
root is an independent trust anchor. Capsule admission policy is separate.

## Exact source and prerequisites

The builder checks clean source before and after the build, exact commit and
workspace version, Cargo.lock, pinned Rust/wasm-tools and observed ELF identities.
It builds `latent`, `latentd`, `latent-aot-compiler`, the echo capsule and a
transactional Rust counter with the guest SDK. The counter includes its lock,
state schema, binding, WIT, source and separate guest SPDX inventory. The archive
includes observed
build provenance and license texts; no private test keys or expiring admission
policy are runtime assets. This is not a reproducible-build or SLSA-level claim.

Some locked upstream crates omit their monorepo root license. The reviewed
[license source inventory](../../packaging/linux/license-sources.json) maps only
those exact package versions to the upstream root license, exact VCS revision,
donor crate and license digest. The builder verifies both published crate VCS
records and locked checksums and records the donor in SPDX. It does not substitute
generic SPDX text for unknown licensing or fetch a moving upstream branch.

GitHub runner workspaces can have extended ACLs. Native jobs clone the same exact
checkout into a fresh private `/tmp/lsf-native-*/source` on the disposable host,
without hard links or changes to the original checkout, runner ACLs or installer
path policy. This is host build/test infrastructure, not a guest prerequisite.
The installer continues to reject extended ACLs and unsafe owners and ancestors.

## Check the local container candidate

The local experimental profile in the native candidate workflow runs
`--qualify-container` after closing the VM. It independently verifies the
archive against the candidate policy and uses the ordinary runtime Dockerfile.
A separate controller image holds the public counter fixture. Credentials
are generated on disposable private volumes. The VM report's
`containerCounter` field identifies the image, archive, source, volume checks
and [stopped replacement exercise](../operations/local-storage-recovery.md).
The production context builder continues to require release trust.
A candidate run publishes no image.

## Test an upgrade between development snapshots

Use a successful **Native runtime candidate** push run on `development` as the
predecessor. Check its head commit, ordinary package version and authenticated
archive SHA-256. Select a different reviewed target commit. Dispatch the same
workflow on that target branch with `development_test_node` off. Use the exact
predecessor values in `upgrade_from`.

```bash
gh workflow run native-runtime.yml --ref "$TARGET_BRANCH" \
  -f upgrade_from="$RUN_ID:$SOURCE_COMMIT:$VERSION:$ARCHIVE_SHA256"
```

The workspace version stays unchanged. The nonpublishing package adds a
`vm-pair` suffix derived from the target commit and predecessor archive. The
complete identities are in the signed manifest and build provenance. The
installer still checks the exact predecessor, compiler, host ABI, dependencies
and retained store format. A different archive under the same installed version
is refused. Release policies reject these test versions.

Inspect both VM reports. A stateless service must retain the original echo
publication through upgrade and explicit state enablement. A service that
already has state must recover the original committed value and rejection after
upgrade, including after a refused downgrade. The rootless run repeats the
retained-state checks without systemd. The old application keeps its original
publisher policy even when the new archive carries different example bytes.
For a VM-only retry, supply the target `artifact_run` and the same
`upgrade_from` value. An ordinary run without a predecessor leaves the
cross-version check open.

Verify the two packages again on Linux with the independently approved candidate
policies for each build. Place the original `local-experimental-v1.json` and
`external-capsule-v1.json` from the same successful run in a separate directory.
Use absolute paths and keep the policies, root and verifier outside both packages.
From the matching source checkout, run

```bash
python3 -m tools.check_native_upgrade \
  --prior "$PRIOR_PACKAGE" --prior-policy "$PRIOR_POLICY" \
  --target "$TARGET_PACKAGE" --target-policy "$TARGET_POLICY" \
  --receipts "$VM_REPORTS" --trusted-root "$TRUSTED_ROOT" --verifier "$VERIFIER"
```

This read-only comparison binds both signed checksum files and their attestations
to the recorded inputs. It checks the pinned VM image, both boot IDs per guest,
each stage's profile, account and authenticated archive, both upgrade paths and
the local non-root container recovery. A missing measurement or a mixed pair
fails the comparison. The VM reports themselves come from the selected trusted
workflow run. The command cannot authenticate arbitrary replacement reports or
authorize a release.

## Real VM evidence

The [candidate workflow](../../.github/workflows/native-runtime.yml) builds and
attests real native artifacts before starting two QEMU guests. The
[release workflow](../../.github/workflows/native-runtime-release.yml) performs
the same matrix with the release certificate identity and selected predecessor.
Both use the pinned Ubuntu image in [the VM profile](../../tools/native-vm-profile.json),
two CPUs, 3 GiB RAM and a bounded disk. Host QEMU/KVM tooling is allowed; there is
no Docker/Podman/orchestrator or guest Rust/C/C++/Wasm build toolchain. The guest
installs no packages. Its independently installed `gh`, roots and test inputs are
provisioned separately from the runtime archive. SSH host keys are pinned before
boot, passwords are locked, and QEMU networking permits only the controller's
SSH connection. Verification is also run in an isolated network namespace.

`tools/run_native_vm.py` owns/reaps QEMU and bounds downloads, SSH operations,
boot waits, guest commands and output. It retains only a compact JSON receipt:
source/archive identity, publisher/root/verifier hashes, image/kernel/acceleration,
actual boot IDs, phase results and bounded redacted failure diagnostics. It never
uploads VM disks, SSH private keys, AOT keys, credentials or state backups.

The guest exercises:

- Authentication before downloaded bootstrap execution; actual offline signature
  checks reject tampering, missing attestations and incorrect source/repository.
- A non-root systemd node, authenticated activation readiness, loopback binding,
  protected paths, unsupported host/profile, and actual permission rejection.
- Ordinary local Wasmtime and enforced isolated AOT without sandbox fallback.
  The latter uses fresh synthetic test trust through the public operator API.
  A separately attested test-only helper signs the exact bundled component; keys
  stay in helper memory, never become defaults, and are not installed in the guest.
- Actual publish/deploy/invoke and a retained invocation after `systemctl reboot`
  changes the boot ID; same-version installation preserves identity and settings.
- Invocation-scoped clean shutdown, a stopped consistent private backup,
  deliberately rejected corrupt configuration and restoration of the full set.
- Removal preserving operator state, reinstall and retained invocation, distinct
  installation-ID-confirmed purge and unsafe-path rejection.
- An actual non-root foreground evaluation with no system service or `/etc`
  changes, retained invocation and live-removal exclusion.
- When a predecessor is selected, a fresh old-version installation, real managed
  publication, explicit compatible upgrade retaining it, optional explicitly
  approved compiler digest change, and rejected unsupported binary downgrade.

`passed:true` means the declared single-profile scenario passed. It is **not**
complete release acceptance when `acceptanceComplete:false` or `gaps` is nonempty.
Publication requires both profile receipts, distinct real boot IDs, the exact
current artifact, the actual committed predecessor and all retention/upgrade
phases, plus rootless coverage in the local-profile receipt. Fast mocked artifact
tests and synthetic version-pair tests cannot replace these receipts.

For diagnosis, a manually dispatched candidate run can select `artifact_run`
from a prior own-repository native candidate run. This skips rebuilding and tests
that same authenticated archive in fresh VMs. GitHub run/source metadata selects
the exact original identity before verification; arbitrary PR or release-workflow
artifacts are refused. Receipts distinguish artifact `sourceCommit` from
`harnessSourceCommit`. Such cross-revision diagnostics are not exact-head release
acceptance: the publication gate requires both to equal the final reviewed source.

## Protected publication

Before dispatch, the release maintainer must select and review:

1. A new version, its exact clean source commit and a successful maintained
   `.github/workflows/ci.yml` run at that exact commit.
2. A genuine previous native version/artifact from this same release workflow.
   Commit its exact version/source/archive digest in
   [compatibility.json](../../packaging/linux/compatibility.json), with no migration
   and compatible runtime/storage/host ABI. The committed rc.2 predecessor
   identifies the selected pair; its final VM qualification is still required.
3. An existing exact release tag and the publisher identity described here.
   Neither workflow creates or moves tags. GitHub must have registered this
   workflow for dispatch. Default-branch workflow activation is a separate
   reviewed repository change.
4. The `native-runtime-publish` GitHub environment with required reviewers.
   The gate refuses publication if that protection is missing. The workflow
   does not silently create an unprotected environment or new signing policy.

A foundation run with `publish=false` may produce a real versioned predecessor
artifact without publishing it or claiming cross-version acceptance. Its
authenticated artifact is retained for 90 days. The next exact reviewed version
can select that run only when its predecessor identity is committed. This avoids
relabeling one binary as two versions or inventing upgrade evidence.

After those decisions, the maintainer can dispatch the reviewed workflow:

```bash
gh workflow run native-runtime-release.yml --repo KirilsTurkins/latent-service-fabric \
  --ref "$APPROVED_VERSION" -f version="$APPROVED_VERSION" \
  -f commit="$APPROVED_COMMIT" -f ci_run="$EXACT_HEAD_CI_RUN" \
  -f predecessor_run="$APPROVED_PREDECESSOR_RUN" -F publish=true
```

Only `workflow_dispatch` is accepted, at the exact tag/commit/version. No PR or
`pull_request_target` event publishes. The build job has attestation permission,
not release-write permission. The final publication job additionally waits for
the required-reviewer environment and both VM jobs, rechecks live exact-head CI,
tag resolution, publisher authentication and receipt identities, and attests the
acceptance documents. It creates one experimental prerelease with `--verify-tag`,
never overwrites an existing release and verifies the uploaded asset digests.
The fixture helper is not a release asset. SBOM and build provenance are inside
the authenticated archive; the complete acceptance receipts and their separate
Sigstore bundle are also release assets.

Publication is a single bounded mutating operation. If it fails after starting,
inspect the selected remote release and `native-publication-result.json` before
any retry. An uncertain or partially uploaded release is not success and is not
automatically overwritten, deleted or retried. Maintainer review, merges and issue closure
remain separate from this workflow.

## Historical candidate evidence

The following candidate runs predate the current rc.2 foundation described above.
Their original limitations apply to those exact runs. The release workflow is
now active on the default branch after [PR #460](https://github.com/KirilsTurkins/latent-service-fabric/pull/460),
and the publication environment requires maintainer review. Recheck those live
protections using the [promotion runbook](../operations/native-release-promotion.md).

The [successful diagnostic receipt summary](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/native-runtime-3925d416.json)
retains exact source/archive identities, original receipt hashes and real boot
IDs, not VM disks, keys or credentials. [Run 35451109956](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35451109956)
passed both fresh KVM Ubuntu guests, including the local profile's actual
unprivileged rootless foreground/removal/purge phase. Both server profiles passed
real reboot, retained invocation, stopped backup/recovery, removal/reinstall and
separately confirmed purge. The guest kernel was `6.8.0-139-generic`, Python
`3.12.3`, and the separately provisioned verifier was `gh 2.100.0`.

This diagnostic deliberately reuses the authenticated native archive from
[run 35450192265](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35450192265),
source `260c3e4ef14a8afe0818ce9a9ed56f05c3833b17`, SHA-256
`1f14b0cdd4669d062437959a404befe9e4383d24d70d25b9d5ae2f8bb9f2ed9e`.
Its harness is `3925d4163f0a7af12ce2541d23fa5c09d4fc2856`; the later change
keeps rootless operator inputs outside the managed prefix rather than weakening
the installer's untracked-file rejection. The complete maintained
[CI run 35450998693](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35450998693)
also passed at that harness commit. Neither cross-revision diagnostics nor an
earlier green CI result qualify a later release commit.

### Historical candidate acceptance

| Boundary | Observed result and remaining qualification |
| --- | --- |
| Real native bundle, SBOM, provenance and licenses | Built and GitHub-attested candidate, not a release-tagged published runtime. |
| Authentication before downloaded bootstrap | Real offline candidate identity verification and tamper/unsigned/wrong-repository/wrong-commit rejection in both guests; release-workflow/tag identity still requires its own run. |
| Explicit profiles and non-root systemd readiness | Both local Wasmtime and enforced isolated AOT pass without sandbox fallback, public bind or reusable fixture credentials. |
| Protected identities and repeat installation | Actual credential/key rejection, preserved configuration/credentials/AOT key/publication and same-version PID preservation pass. Missing external trust leaves installation unactivated and resumes with the same key. |
| Real reboot and retained deployment | Both guests change boot ID and invoke the same retained publication without republishing. |
| Backup, recovery, removal and purge | Both profiles pass stopped consistent backup/full-set restore, default retention/reinstall, exact-installation purge and unsafe-path refusal. |
| Rootless evaluation | UID 1000 foreground invocation, live-removal `installation-busy` refusal, clean shutdown, removal and purge pass without a user systemd service. |
| Cross-version compatibility | **Not exercised in a real VM:** no genuine declared predecessor is selected. Compatible upgrade and unsupported binary downgrade are implemented but remain release gates, not covered by same-version reinstall or mocked tests. |
| Final source, release identity and publication | **Not performed by these candidate runs.** The later rc.2 foundation and current release procedure above provide the subsequent source and workflow decisions. |

Both successful diagnostic receipts explicitly contain `acceptanceComplete:false`
and `declared-compatible-native-version-pair-not-yet-selected`. The publication
gate also refuses their artifact/harness mismatch. As inspected on 2026-09-19,
the release-workflow and `native-runtime-publish` environment API lookups returned
404; OAuth workflow scope is available and is **not** a remaining push blocker.
That September 19 checkpoint is historical; it does not describe the active
workflow and protected environment. Do not move historical tags or reinterpret
candidate receipts as complete #308 acceptance.

### Earlier failures and fixes

- [Run 35449471092](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/35449471092),
  source `dd08449fb2dfb3174bb5468cfd6e13253fe48a17`, produced a real attested
  444-file, 26,469,496-byte archive. Its
  [historical receipt summary](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/native-runtime-dd08449f.json) retains
  the archive identity, independent Windows verification and both failed VM
  receipts. Local reboot passed before legitimate CAS hard links broke backup;
  the external guest timed out at reboot. These failures are not rewritten.
- `260c3e4ef14a8afe0818ce9a9ed56f05c3833b17` preserves verified contained CAS
  hard-link sets through backup/purge and rejects outside references before any
  deletion. Protected config/trust/executable reads still require single links.
  It submits reboot once and uses bounded read-only observation after an
  uncertain SSH response. Both real server lifecycles then passed; the remaining
  rootless removal failure correctly rejected a harness-created untracked input
  inside the installation prefix. `3925d416` fixes that test input location.
- Earlier native build failures from missing upstream license texts and runner
  ACLs were corrected with the exact shared-license inventory and private host
  workspace, without relaxing installed-path protection. All 37 focused Linux
  tests passed in run `35450192265`. The fast suite at `3925d416` also runs
  37 cases; Windows passes 16 and explicitly skips 21 Linux-only cases. Windows
  tests never substitute for packaged-artifact Linux evidence.

Pass these scoped successes and remaining release gates to #237/#238/#240.
Operator documentation and protected Pages publication can proceed with the
recorded qualification boundary; #240's phase acceptance is not a circular
prerequisite for publishing documentation. Actual native release/tag publication
remains separate and requires the configured maintainer review.
