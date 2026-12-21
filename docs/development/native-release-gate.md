# Native release gate

This is the maintainer gate for [native standalone installation](../installation.md)
and [#308](https://github.com/KirilsTurkins/latent-service-fabric/issues/308).

## Choose the installation source

For an ordinary installation use the [release assets](https://github.com/KirilsTurkins/latent-service-fabric/releases)
and the attached `native-release-acceptance.json` for the chosen version.
Beta.1 selects the published beta.0 archive. Both use installer and node
configuration format 1. The [upgrade procedure](../../packaging/linux/INSTALL.md#upgrade-from-beta0-to-beta1)
requires a reviewed transition digest. Check readiness, the retained
publication and the original transaction outcomes before resuming work.

Development candidates can share the version text with a release. Check the
source, archive digest and signer independently. Use the
[development upgrade procedure](#test-an-upgrade-between-development-snapshots)
for a specific pair. Preserve the original storage, credentials, authority,
snapshots and pending work. The [promotion runbook](../operations/native-release-promotion.md)
covers the separate release tag, exact publication review and signer.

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
includes observed build provenance and license texts. It excludes private
test keys and expiring admission policy. No reproducible-build or SLSA level
is claimed.

The native Linux builder needs `llvm-tools-preview` from the pinned Rust
toolchain. It compiles an instrumented node, runs 64 checked requests to the
maintained Echo capsule on a private loopback endpoint, then merges only the
node's sample. The final executables use that profile with the original
x86-64 CPU baseline. The profile, training credentials and sample state are
temporary. The provenance records the source, compiler, recipe, input hashes,
merged profile digest and flags. No externally supplied profile is accepted.
A plain locked Cargo release build remains available for an unprofiled
comparison. Timing and execution order can affect profile counts, so compare
artifact digests from the actual build used for each run.

Before publication the gate checks the authenticated archive's `LICENSE`
and `NOTICE` digests against the reviewed checkout. Generated release notes
link to that exact source and identify Elastic License 2.0 (`Elastic-2.0`)
for original LSF code. Third-party terms and prior releases remain separate.
The [promotion procedure](../operations/native-release-promotion.md) checks
the same files in the toolkit and installers.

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

## Review a running or retained installation

Use the authenticated target installer with the approved candidate policy.
For a rootless evaluation, run as its owner from the download directory.

```bash
python3 -I ./lsf-install.pyz verify --directory "$LSF_DIRECTORY" \
  --version "$VERSION" --release-directory "$PWD" --allow-candidate \
  --publisher-policy "$PUBLISHER_POLICY" --trusted-root "$TRUSTED_ROOT" \
  --verifier "$VERIFIER"
```

For systemd run as root with `--system` in place of the directory option.
For a tagged release omit `--allow-candidate` and use the exact release
policy. The standard verification command without a location still works
on a machine with no installation.

The `transition` result identifies both releases, their license and notice
digests, any required compiler approval and the stopped-store check that
remains. Keep the reviewed `transition.sha256` and pass it to
`install --expect-transition-sha256` along with the normal install arguments.
The comparison never opens storage, changes the selected release or grants
approval. Follow the [upgrade and recovery instructions](../../packaging/linux/INSTALL.md#reinstall-upgrade-and-recovery)
for backup, explicit approval, refused upgrades and exact resume.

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

For a beta.0 rehearsal use the exact [release branch push candidate](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/50210176960)
at the approved source. Verify the archive identity against
`PROJECT_REHEARSAL` in [the transition rules](../../tools/native_runtime/transition.py).
Publication requires the separate release workflow and tag identity.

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

Check the retained transaction engine, dependency and host ABI identities.
A patched Wasmtime version can change the ABI metadata file while
preserving the actual interface digest. Only the exact reviewed pair is
eligible for this transition.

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
   and the explicit engine transition. For beta.1 use the signed
   beta.0 archive from [the release workflow](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/50212966435).
   Qualify that exact pair on both VM profiles.
3. An existing exact release tag and the publisher identity described here.
   Neither workflow creates or moves tags. GitHub must have registered this
   workflow for dispatch. Default-branch workflow activation is a separate
   reviewed repository change.
4. The `native-runtime-publish` GitHub environment with required reviewers.
   The gate refuses publication if that protection is missing. The workflow
   does not silently create an unprotected environment or new signing policy.
5. The [approved toolkit selection](../operations/native-release-promotion.md#1-prepare-and-review-development)
   in the same commit. For publication, set `APPROVED_TOOLKIT_SHA256` to
   the complete `sha256:` digest from the independent review. This authorizes
   inclusion of those exact developer files. A runtime-only approval is
   insufficient.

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
  -f predecessor_run="$APPROVED_PREDECESSOR_RUN" \
  -f toolkit_sha256="$APPROVED_TOOLKIT_SHA256" -F publish=true
```

Only `workflow_dispatch` at the exact tag, commit and version can publish.
The build job can attest the runtime. In parallel a read-only job verifies
the original toolkit signatures and installed schedules. It must reproduce
the approved selection byte for byte before passing its files to the publisher.

After both VM jobs, toolkit verification and environment approval, the
publisher rechecks CI, tag resolution, publisher identity and VM receipts.
Its attested acceptance record includes the toolkit source, selected runs,
license digests, file count and total size. It checks the transferred files
against the authenticated selection and includes all of them, `LICENSE` and
`NOTICE` in one `--verify-tag` prerelease. It verifies the complete public
file list, sizes and digests. The fixture helper stays private. The runtime
archive contains the SBOM and provenance. The receipts and their Sigstore
bundle are also release assets.

Publication is a single bounded mutating operation. If it fails after starting,
inspect the selected remote release and `native-publication-result.json` before
any retry. An uncertain or partially uploaded release is not success and is not
automatically overwritten, deleted or retried. Maintainer review, merges and issue closure
remain separate from this workflow.
