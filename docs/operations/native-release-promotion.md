# Review and promote a native runtime release

This maintainer runbook connects reviewed development source to authenticated
developer bundles, a native runtime release and versioned documentation. A previous publication approval
applies only to its named version. Obtain authorization for the selected release
and keep CI, artifact authentication, VM acceptance and environment reviews in place.

See the [native release gate](../development/native-release-gate.md) for the
published release identities. The development runtime has a different engine and
host ABI from the published alpha.5 archive. Matching source version text alone
cannot authorize a replacement.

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

Run `Packaged developer qualification` against those exact successful run IDs
and policies for Linux, Windows and WSL2. Select only the newly authenticated
artifacts in `packaging/dev/release-selection.json`, recording their real sizes
and hashes. Merge that selection through a reviewed PR. Keep the original artifact names,
source identities and attestations.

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

For the packaged state profile, use a predecessor that includes the counter
and a compatible transaction format. The VM runs the original signed application
even if the target ships different example bytes. Check the original component,
command identities and results in both transitions.

- On a stateless systemd installation, verify the existing echo publication after
  upgrade, then explicitly enable state and commit a change.
- With state already enabled, commit and reject an update before replacement.
  Recover both original results and the minimum-view read after upgrading and
  after refusing the reverse transition. Run this on systemd and rootless hosts.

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
| `publish` | `true`, under the maintainer's publication authorization |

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

Upload the exact qualified developer assets named by the authenticated selection
and their verification material. Describe additions, installation paths, the
upgrade pair and remaining limitations in the release notes. Independently
verify public asset inventory, sizes, hashes and publisher identities.

## 5. Publish the matching website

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
