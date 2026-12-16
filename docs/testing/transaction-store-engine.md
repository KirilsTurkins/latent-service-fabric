# Transaction store engine qualification

The [engine decision](../../adr/0063-select-redb-for-transactional-host-state.md)
selects redb. The current [store owner](../development/shared-state-store-owner.md)
uses an immediate commit on a supported local filesystem. redb 5.0.1 keeps
the 5.0.0 storage profile. Compare the configured engine digest and retained
record formats independently before changing releases.

Run the integrated boundary and, in a privileged disposable Linux container,
its existing ownership case:

```sh
cargo test -p latent-state -p latent-protected-files --lib --locked -- --nocapture
cargo clippy -p latent-state -p latent-protected-files --all-targets --locked -- -D warnings
cargo test -p latent-protected-files --lib --locked tests::unexpected_file_and_directory_owners_are_rejected -- --ignored --exact --nocapture
```

The shared store owner provides
the protected root, physical file ceiling, fixed read/write workers, bounded
queue and retained bytes, startup record validation, affine native views and
physical retirement after cancellation. This storage-boundary evidence does not
qualify the later complete node, guest transactions, linked retention/restore,
engine-bearing packages or power loss.

Run the existing Rust owner, on the supported Linux local-volume profile:

```sh
cargo test -p latent-state --lib embedded::tests --locked -- --nocapture
cargo clippy -p latent-state --all-targets --locked -- -D warnings
```

The source-matched suite inventory includes every new case. The process-crash
test uses the existing `latent-test-process` owned process and output limits. It
terminates and reaps a child at the pre-commit and post-commit barriers, then
reopens the same database and checks state, command and outbox together. A
test-only barrier never enters a product build. Corrupt bytes and concurrent
file ownership are rejected without truncation/reset. A stale expected row or
one-over row quota changes no family. Old snapshots stay coherent; expired
views refuse further reads while their physical pin remains owned until drop.

These physical storage and owned-process tests run in the full Rust lane.
Their existing process and resource helpers now live in the neutral
`latent-test-process` crate. This removes the Wasmtime-bearing helper from the
fast package graph while retaining every physical storage case and its bounds
in the full and affected validation selections.

The finite workload performs 32 immediate commits, a writer while a snapshot
is retained, a conflicting batch, compaction after view retirement, a closed
backup plus file sync, and reopening. Two fixed concurrent workers separately
prove one winning commit/one conflict and preservation of independent rows.
The measurement's short view lifetime is a controlled test value, not the
default production handoff. The resource probe reports actual Linux `/proc`
observations; Windows probes leave unavailable fields absent.

Use a unique disposable private directory or owned Docker volume. Remove only
that fixture after every process/database owner retires; preserve failed logs
and the original database for diagnosis. Do not run against a deployment root,
reset corrupt bytes, copy a live database, share a writer over a network mount,
or infer production qualification from a portable Windows run. The process-loss tests exercise the selected database and filesystem.
Use the [installed recovery checks](installed-transaction-recovery.md#find-the-focused-native-cases)
for pressure and physical I/O errors. Process termination cannot establish
behavior after a physical power interruption.
