# Native products for SDK qualification

The [SDK native workflow](../../.github/workflows/sdk-native-products.yml)
builds five tools under the managed guest Cargo profile. It produces the
CLI, node, packager, contract exporter and demonstration signer. Keep this
selection separate from the three release binaries and their VM fixtures.

Use the pinned compiler and lock. The 25-minute job limits compilation to
two jobs, keeps debug assertions and overflow checks and verifies the
source identities before and after the build. Compare every copied binary
with its original product. Record the compiler, selected profile, exact
sources, auxiliary inputs, products and commands in the build receipt.

Each consumer authenticates the producer workflow, event, source, job and
artifact. Check all selected files against that receipt. If a reader
requires a particular build, preserve its exact selection. Failure to
recover it cannot be repaired by substituting a later successful build.
Compile the node from matching sources for new tenant bindings.

## Check the selected controls

- The HTTP refusal observer is disabled by default. Its bounded output uses
  fixed literals and at most sixteen records. The Java exercise enables
  it to distinguish active-dial refusal from a later typed conversion.
  Preserve the original error with no extra request, retry or grant.
- `demo-sign-neutral-resources` packages an observed component for two
  explicit test tenants. Verify the world, export identity, embedded
  observation, separate packaging derivation and tenant checks. It does
  not compile the guest or grant capabilities.
- Select the additional C thread-profile or compiler diagnostic controls
  in the workflow when that behavior is under test. Inspect their results
  independently of the default checks.

This workflow builds native tools. Each language job must still exercise
its signed guest against those tools. Use the
[installed command schedule](../development/packaged-developer-qualification.md)
for distribution, setup and application behavior.
