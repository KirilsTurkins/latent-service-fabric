# Test and transfer an application

Use the [installed command](install-lsf.md) on an unprivileged Linux
runner. A source project needs its normal files and lock. The package,
receipt, signatures, environment configuration and deployment journals
live outside the checkout.

## Local build

```sh
lsf restore --frozen
lsf test
lsf package --out ../delivery
lsf delivery inspect ../delivery/artifact --receipt ../delivery/receipt.json
```

`lsf test` builds and exercises the selected revision. The packaging step
reads that exact build without running the compiler again. A changed input
needs another test. A named subset of tests cannot qualify a release.

To inspect a build before running its tests, use a separate output directory.
The resulting package is for inspection only.

```sh
lsf build
lsf package --unchecked --out ../inspection
```

The artifact contains the observed build, the assembled package, WIT lock,
component, embedded CycloneDX inventory and toolkit SPDX and notices.
Inventory scope is declared inputs and may be incomplete for transitive
dependencies. Keep application notices and third-party rights under review.
For a website, `site/` holds the separate static package. A site with an
API has both a static package and `application/`. Plan the site's routes
separately using the [static workflow](../operations/static-release-workflow.md).

## From a fresh clone in CI

Prepare the selected tools from authenticated inputs, or restore a
[trusted offline transfer](install-lsf.md) first. On an equivalent Linux
builder, run `lsf ci review --out ../policy.json`. Review the project,
lock, toolchain, limits, local fixtures and permissions. Keep the approved
file in a protected runner path. It contains no signing key. Changing the
policy in an untrusted pull request cannot grant build permissions.

For a standard, standalone application use the following build job. The
[portable shell example](../../examples/compact-ci/build.sh) has the same
steps. A fresh runner needs the installed command, approved toolkit and
reviewed application library bytes. It does not need the LSF repository.

```sh
export LSF_BUILD_POLICY=/opt/build-config/app-policy.json
export LSF_OUTPUT="$RUNNER_TEMP/lsf-transfer"
lsf restore --frozen --offline --no-prompt
lsf ci build --frozen --offline --policy "$LSF_BUILD_POLICY" --out "$LSF_OUTPUT" --json
lsf delivery inspect "$LSF_OUTPUT/artifact" --receipt "$LSF_OUTPUT/receipt.json"
```

This job builds once, tests on an isolated local node and transfers verified
outputs. It never approves new executable dependencies. Keep the runner
disposable. Do not mount publisher credentials, an operator configuration
or a production network in a pull request job. Keep untrusted caches
separate. Cache only verified tools and dependency content by exact lock
and supported target. Never restore another run's approvals or live state.

## Verify and sign independently

Upload `artifact/` as the build product. Send `receipt.json` separately
through a trusted CI output or an authenticated review channel. A receipt
copied from an unknown artifact offers no authentication. In the next
job, `Product` points to the extracted artifact and `Approved` to the
trusted receipt. Use `--compare OTHER_RECEIPT` to compare input identities.
Check the intent, lock, SDK, WIT, compiler and actual package independently.
Two checkouts can agree on input content while observation times differ.

```sh
lsf delivery inspect "$Product" --receipt "$Approved" --json
lsf delivery verify "$Product" --receipt "$Approved" \
  --cli "$Cli" --policy "$Policy" --evidence "$Evidence"
```

Between those two commands the authorized publisher and builder issue
[detached evidence](../reference/publisher-trust.md) for the exact
`application/package` and observed build. Use the organization's
independently verified `latent` binary, approved verification policy
including revocations and evidence directory containing `index.json`.
Keep signing material out of all outputs. Verification checks the issuer,
policy, provenance, SBOM, component and package. A verified signature
itself has no deployment authority.

## Review a deployment

Select a protected operator client configuration. Its default profile
must be for the artifact's tenant. Keep this file and the independently
reviewed deployment outside the product. Omit `--deployment` to use the
grant-free generated suggestion. To bind existing grants, supply the
environment-specific deployment without a publication ID. The node
assigns that ID at publication.

```sh
lsf delivery plan candidate "$Product" --receipt "$Approved" \
  --cli "$Cli" --policy "$Policy" --evidence "$Evidence" \
  --config "$OperatorConfig" --deployment "$Deployment"
lsf delivery apply candidate
lsf delivery apply candidate --apply
```

Only the final command can publish and switch routes. Compare the service,
component, prior publication, route, resources, access, signature and
expected generations. Apply rechecks the files, evidence and target.
A transaction update also requires `--incarnation NUMBER` at plan time,
a current namespace-inspect grant and the existing compatible schema.
Use the [state operator](../operations/transaction-recovery.md) for initial
provisioning or a migration. A data restore is a separate operation.

Production plans reject disposable identities. The explicit `--test-node`
option is restricted to that owned test node, matching loopback operator,
test policy and expiring evidence. It cannot authorize another target.

## Recover and roll back

On a missing reply, keep the same operator storage and run
`lsf delivery recover candidate`. Recovery looks up the original operation.
A published package may still be awaiting deployment. Check its publication
ID and review the plan before applying the remaining step. An unknown
operation is unresolved. Never issue another write to find its result.

Suppose `initial` was the verified deployment before `candidate`. Keep
both artifacts, receipts and proofs. Prepare a new rollback plan.

```sh
lsf delivery rollback candidate --to initial --as revert
lsf delivery apply revert --apply
lsf delivery recover revert
```

The operator checks the previous publication against current trust and
switches it at a new generation. It preserves current application state,
original command results and effect history. Inspect the active revision
and make a fresh application query after the switch.
