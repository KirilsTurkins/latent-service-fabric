# Protected mutable state files

The Phase 4 storage owner opens an explicitly configured absolute local root
through `latent_protected_files::ProtectedRoot`. Its mutable engine descriptor
comes from `open_mutable_file`, and the owner retains the returned
`ProtectedMutableFile` fence. Opening and checking files belongs on the bounded
storage worker, before engine work, rather than the shared asynchronous poller.

The supported implementation is Linux x86-64. Every retained ancestor must
still identify the original directory. The final root must be private to the
current effective user. The engine leaf is a single ASCII name of at most 255
bytes, a regular file with one hard link, mode `0600`, no ACL extension, and a
declared length ceiling between one byte and 1 GiB. Symlinks, path components,
owner changes, unsafe modes, inode replacement, ancestor substitution and files
beyond the configured ceiling fail closed. Errors do not expose configured
paths or file contents.

Creation uses exclusive create, syncs the new file and parent directory, and
never creates parent directories. Opening an existing file never truncates it.
`check_mutable_file` rechecks the named inode, permissions, size and ancestry
before each storage job. The engine consumes the descriptor and owns exclusive
database locking. Filesystem qualification, persisted formats, bounded workers,
startup readiness and uncertain-write recovery remain the storage owner's
responsibility; a valid descriptor alone is not state readiness.

`create_mutable_file` is the separate exclusive initialization operation. It
refuses every existing leaf, including empty or malformed checkpoint files, and
uses the same anchored descriptor, permission and named-inode checks. The new
file and its directory are synchronized before publication. If initialization
fails after creation, the leaf remains for explicit recovery; it is never
removed or overwritten by a subsequent initialization. The existing
`open_mutable_file` operation continues to open valid existing files without
truncation.

`is_separate_from` compares retained actual ancestry before opening a separate
recovery root. It refuses equal roots and either root containing the other,
while allowing siblings with a shared protected parent. Both chains are checked
before and after comparison. The [transaction checkpoint](transaction-checkpoint.md)
uses this metadata operation without exposing native descriptors.

The retained startup constructor
`ProtectedStoreOwner::start_bound_retained_validated_view_with_clock` receives
an affine `ProtectedStoreStartupMemory` from the node's original global Recovery
reservation. `ProtectedStoreConfig::startup_memory_bytes` checks the finite
configuration and footprint before that reservation or native allocation. The
initializer and resident permits are prepaid before worker creation; readiness
already contains the same sealed global owner. Short original admission checks
precede native open, identity acceptance and readiness, and never hold the
global capacity mutex across file I/O.

The initializer permit remains on its fixed worker through validator and
configuration destruction. The resident keeper is the last physical-store
field, after the engine, protected descriptors and root lock. Dropping a startup
or drain waiter cannot release that memory or prove physical retirement. The
configured Recovery partition must cover this retained original reservation
and still leave usable capacity for recovery requests.

`NamespaceCatalog::with_retained_capacity` constructs the protected namespace
metadata owner on that same original Recovery reservation. Lifecycle metadata
is prepaid before allocating its fixed entry
vector; the checked maximum footprint is below 16 MiB. The charge follows the
actual lifecycle owner through every retained handle and unresolved completion.
Registry entries and handle/completion stamps are destroyed before that owner,
so closing a catalog or losing a waiter cannot release capacity ahead of the
last metadata destructor. This resident charge supplies no namespace permission
and does not renew the original startup deadline. Later operations still require
their own current policy, request and lifecycle authority.

## Check protected roots

On Linux run the library suite with a private test directory. The ownership
case needs the separate privileged fixture described in the
[store tests](shared-state-store-owner.md#validation-and-node-handoff).

```sh
cargo test -p latent-protected-files --lib --locked
```

The tests cover creation and reopening without truncation, unsafe names,
links, types, permissions, lengths, replacement of a file or ancestor, and
two creators racing for the same inode. An existing empty or malformed
file must survive a failed exclusive create.

The [storage owner](shared-state-store-owner.md) accounts separately
for startup memory, real buffer permits and retained namespace metadata.
Cancelling startup cannot release a live owner or grant fresh authority.
For the installed workspace, [check the Linux filesystem](installed-transaction-rpc.md#check-the-linux-workspace-filesystem)
before preparing state directories.
