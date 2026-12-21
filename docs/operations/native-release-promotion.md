# Review and promote a native runtime release

This maintainer runbook connects reviewed development source to authenticated
developer bundles, a native runtime release and versioned documentation. A previous publication approval
applies only to its named version. Obtain authorization for the selected release
and keep CI, artifact authentication, VM acceptance and environment reviews in place.

See the [native release gate](../development/native-release-gate.md) for the
published release identities. The [beta.0 upgrade](../../packaging/linux/INSTALL.md#upgrade-from-beta0-to-beta1)
retains compatible transaction state and requires an independently
reviewed patch transition.

## 1. Prepare and review development

Complete release changes through dedicated PRs into `development`, with
successful CI and squash/admin merges. Synchronize workspace and SDK versions,
lockfiles, the reviewed security inventory and current setup guides. C and Go
source SDKs use the repository release tag. Preserve historical documentation
snapshots, receipts and published tags.

Build new developer tools and a disposable native test node from the same exact
versioned source using `Developer tools` and `Native runtime candidate`.
Select `development_test_node: true` for the latter. Independently select the
repository, workflow, source ref, commit, version and candidate purpose before
consuming their attestations.

Run `Packaged developer qualification` with the approved policies and run IDs.
Select `all` for the complete installation matrix and `applications` for
the installed launcher, small repositories and offline checks. Wait for
both Linux and Windows/WSL2. Use the successful `all` run to prepare the
selection. Keep the application reports for the release review.

Use Python 3.13 and an independently installed GitHub CLI 2.96 or later
with read access. Set `Source` to the approved development commit, `ToolsRun`
to its developer run, `QualificationRun` to that packaged run, `Policies` to
the [approved policy file](../how-to/verify-candidate.md#candidate-selection)
and `Review` to a new directory outside the checkout. Allow enough space
for all compilers, the root image and the test node.

```bash
python3.13 -B -m tools.prepare_dev_release \
  --source-commit "$Source" --policies "$Policies" \
  --developer-run "$ToolsRun" --qualification-run "$QualificationRun" \
  --output "$Review" || exit 1
```

The command reads the test-node run from the approved installation records.
It checks the installed runtime, six transaction compiler identities and
six client selections against the signed candidates. Inspect
`$Review/developer-selection.json` and the printed selection digest.
The 19 groups include the starter and wheel, two frontends, WSL image, six
standard and six transaction toolchains, the static-site tools, client
bundle and disposable node. Review all 76 files under `$Review/assets`.
The wheel keeps its Python package filename. Other public names start
with `dev-<role>-`.

Review the version, original source, run IDs and license hashes. Put the
exact selection in `packaging/dev/release-selection.json` and commit its
matching `packaging/dev/lsf-requirements.txt` in the same reviewed PR.
Generate the latter with `tools.lsf_wheel.requirements` from that exact
selection. The release gate checks both inputs before publication. Keep
the assets outside Git for comparison in step 4. Save the independently
reviewed `selectionSha256` separately from the checkout.

Preparation creates no tag or release. The original signed inputs and host
receipts must still be available at dispatch. If any have expired, rebuild
and qualify a fresh selection before promotion.

### Check a transferred review directory offline

Copy the complete directory, including `developer-selection.json` and
`assets`. On Linux or Windows, use the reviewed checkout and obtain the
expected version and full selection digest through a separate trusted
channel. Set `Review` to the received directory, `Version` to that version
and `Selection` to that digest. In Bash run

```bash
python3.13 -B -m tools.prepare_dev_release --inspect "$Review" \
  --version "$Version" --reviewed-sha256 "$Selection"
```

In PowerShell run

```powershell
py -3.13 -B -m tools.prepare_dev_release --inspect "$Review" --version "$Version" --reviewed-sha256 "$Selection"
if ($LASTEXITCODE -ne 0) { throw 'Toolkit review failed.' }
```

Compare the returned source, run IDs and file counts with your review.
The command checks the exact ELv2 text and the checkout's NOTICE against
the selection, then hashes each of the 76 named files. Missing, extra,
renamed or changed material fails the check. It requires no GitHub credentials
and leaves the directory untouched. This verifies the transferred bytes.
The initial verification of the signed inputs and the protected publisher's
independent staging are still required.

## 2. Authenticate the actual predecessor

Select an immutable native release tag, exact commit and successful native
release workflow run. Record the archive SHA-256 from its authenticated manifest.
Check the engine, host ABI, loader dependencies and retained transaction format.
A candidate workflow identity cannot supply a release predecessor.

Inspect the immutable tag and completed run. Download its native artifact to a
new private directory, then follow the
[independent bootstrap verification sequence](../../packaging/linux/INSTALL.md#prerequisites-and-independent-bootstrap-trust).
Require the release workflow's tag/source/signer identities and check every
listed digest before running downloaded code. The predecessor entry in
`packaging/linux/compatibility.json` must match the authenticated manifest.

For a stateless predecessor, retain the authenticated echo deployment
across upgrade, enable state explicitly and exercise a new counter.
Also exercise an existing compatible transaction store.

Commit and reject updates with the original signed application before replacing
the runtime. Check its original component and command identities, both outcomes
and the minimum-view read after upgrading and after a refused downgrade. Run
both paths on systemd and rootless hosts.

Keep the upgrade unqualified if the authenticated predecessor is unavailable or
incompatible. A same-version reinstall exercises a different path.

## 3. Promote the complete source

Open the development-to-release promotion PR. Confirm its final tree contains
all reviewed runtime, SDK, helper, dependency and documentation changes. After
successful CI, squash merge with `--admin`, then require successful CI at the
actual resulting release commit. A pre-merge PR commit is a different identity.

Inspect the registered native release workflow and its protected
`native-runtime-publish` environment. Its deployment allowlist must include the
exact approved tag, while retaining the required reviewer and existing protection
rules. Do not substitute a wildcard or disable the review. Create the approved immutable tag
once at that exact release commit. Do not move an existing tag to a rebuild.

## 4. Qualify and publish the runtime

Dispatch `.github/workflows/native-runtime-release.yml` **at the tag**, supplying:

| Input | Value |
| --- | --- |
| `version` | The approved tag and matching workspace version |
| `commit` | The exact tagged release commit |
| `ci_run` | Successful CI for that exact commit |
| `predecessor_run` | Successful release run verified in step 2 |
| `toolkit_sha256` | Full `selectionSha256` from the independent review in step 1 |
| `publish` | `true` only with authorization for the runtime and all selected developer files |

The workflow builds and attests the actual archive, authenticates the committed
developer selection, and boots real Ubuntu VMs for `local-experimental-v1` and
`external-capsule-v1`. Both must pass installation, retained state, reboot, the
declared upgrade and unsupported downgrade rejection. Require
`acceptanceComplete: true`, empty gaps and the exact artifact/source identities.
An ordinary candidate run or same-version reinstall cannot satisfy this gate.

Review the protected publication job only after those checks succeed. Do not
disable protection or manufacture successful receipts. If publication reports
an uncertain result, inspect the remote release and the gate's retained journal
before any retry; published assets must not be silently overwritten.

A read-only job repeats step 1 from the approved original runs. A changed
selection, missing proof or expired input stops the release. The publisher
validates each file, then includes the complete toolkit with the runtime,
`LICENSE` and `NOTICE` when it creates the prerelease. No manual upload follows.

Compare the published names, sizes and hashes with `$Review/assets` and the
publication journal. Verify the signed `developer-selection.json` and the
original publishers. Check the source links, upgrade pair and limitations
in the release notes. Test the
[release download and offline check](../how-to/verify-candidate.md#download-a-release-with-a-signed-toolkit)
before directing developers to the release.

## 5. Publish the matching website

Use the published `release.json` to update the container publisher policy
and the two delivery workflows. In the [frontend unpacker](../../tools/static-release/unpack.py),
pin the release commit, version, archive name, SHA-256 and exact byte count
together. Run the unpacker against the verified release directory and check
the two CI job contracts before opening the website PR.

Create a new documentation snapshot bound to the actual runtime release commit,
reviewed documentation commit and example source. Keep previous snapshots
immutable and follow [versioned documentation](../development/website-versions.md).
Merge the snapshot through `development` and require its successful push CI and
website artifact.

Use the single `.github/workflows/docs-pages.yml` publisher on `release`, with
that exact development source, CI run and attempt. Complete its configured
environment review and live browser checks. A source merge does not deploy Pages.
Verify live source identity, the new release selector, setup downloads, language tabs
and new web/container guide navigation before reporting completion.
