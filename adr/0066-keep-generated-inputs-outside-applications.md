# ADR-0066 · Keep generated inputs outside application repositories

Accepted on 2026-12-18 for [RFC-0010](../rfcs/0010-small-application-projects.md).
Applies to the developer frontend. Existing wire, signing, policy and package
contracts remain in force.

## Decision

An author selects a versioned project profile in `lsf.toml`. Commit one
small `lsf.lock` with it. Resolve exact inputs in a protected per-user store.
Compile a private projection through the maintained guest recipe. Preserve
the full WIT and per-file identities in the signed distribution. A clone
transfers no approval or local workspace.

The selection is independently authenticated before registering it. Verify
membership, role, host ABI, version, byte length, digest and executable mode.
On remote builds the authenticated helper can fill immutable SDK paths from
the selected product. A separate account or backend must verify its own
installation. Mutable application data, credentials and compiler output
never share this pool.

A local recipe decision is scoped to the checkout, selected recipe, build
tools and requested authority. Only the exact artifact gets signed admission.
An earlier signed package cannot authorize a modified build. A local
approval has no effect on a production operator.

## Alternatives and costs

* Shipping every file makes the first build self-contained but multiplies
  update noise, package inventories and SDK copies. An explicit export is
  appropriate for disconnected work.
* Ignoring an SDK folder still leaves a populated working tree and gives
  the next clone no way to prove completeness.
* Resolving the latest toolkit makes an old change depend on the date of
  the build. Instead keep immutable release and development inputs distinct.
* A second lightweight compiler would create a second compatibility
  boundary. The projection preserves native tests and uses the existing
  compiler, deployment receipts and recovery path.

A first install pays for authenticated archives, extraction and an isolated
backend. Further projects can reuse verified files. Measure compressed
downloads, extracted tools, per-attempt storage and packed Git history
separately. A larger tool cache cannot be counted as a smaller project.

## Compatibility budget

Use [the executable counter](../tools/compact_budget.py). Against each
matching 0.1.0-beta.0 starter, require at least 70% fewer uncompressed
Git-visible bytes. Standard examples also need at least 90% fewer files
and may use at most 8 files and 64 KiB. Stateful examples may use at most
12 files and 96 KiB. Count dotfiles, native manifests, native locks and
tests. Independently scan the full working tree, including ignored entries.
Dropping required assertions, using a submodule or embedding the SDK in
an archive fails the budget.
