# Update a project and manage installed tools

## Before downloading

Run `lsf doctor --lang java` and `lsf new hello --lang java --plan` from
a fresh terminal. In an existing checkout, run `lsf doctor` and
`lsf restore --plan`. Use the same backend options throughout. The plan
shows the selected roles, download and disk estimates, private installation
and account changes, credential requirements and the loopback binding.
A receipt indicates available local inputs. The command verifies the
actual inputs before using them.

The desktop Python runs the command. Direct Linux and a remote Linux host
also need the supported isolated helper interpreter. On Windows the managed
WSL2 image supplies it. With `--backend ssh --ssh-backend PATH` or
`--backend devcontainer --ssh-backend PATH`, the check inspects local files
without contacting the other host. It cannot certify remote storage,
installed tools or a free remote port. A build asks separately before
provisioning or connecting.

### If setup stops while verifying files

If you see `source-changed-during-read`, LSF could not confirm a stable
copy of a file. Let other downloads or edits finish, then retry the same
command. For a transfer, finish copying the entire directory before running
`lsf offline verify --from PATH` again.

A `developer-bundle-identity` error means the bundle format, version or
source commit differs from the expected selection. Check `lsf version` and
the installation or transfer you chose. If the published files disagree,
keep the working installation and report the release and failing command.
Editing the lock or accepting a different checksum would invalidate the
verification.

## Review a release change

Install the [new launcher](install-lsf.md) alongside the old one. A new
launcher can open an installed earlier compact release starting with
beta.1. Both the verified installation and the project pin must agree.
Use the earlier launcher to restore a missing older selection or transfer
it offline. A beta.0 project uses the [migration workflow](small-application-projects.md).

From the existing checkout run the following with the new launcher.

```sh
lsf update --plan
lsf update --stage
lsf update --json
lsf update --apply
```

The first command estimates the download. Staging installs the new tools
separately. For one SDK, `lsf update --stage --from PATH --offline` can
use a matching transfer. For several SDKs, import each into the new
installation before staging the workspace. For example, to import C from
a transfer at `../c-tools`, use `lsf restore --lang c --from ../c-tools --offline`. Registry access for native library resolution
needs `--online` and a separate decision. A changed native manifest, ABI,
state binding, active counter, outstanding operation or remote target needs
separate review. Keep using the previous release in that case.

The review compares all affected members, WIT, generated inputs, native
files, dependency and executable inputs, licenses, compiler, runtime,
permissions and limits. It shows changed identities in JSON. Approval
covers those changes and the exact source. Workspace creation, compilation,
access and signing still have their own decisions. Non-interactive clients
can repeat the command with `--approve SCOPE=IDENTITY` for each returned
request. Opening the folder never grants that authority.

The final step uses separate temporary revisions, checks each member on
a test node and exercises web ingress for sites. A transaction project gets
a build check only. No state is moved and no effect is dispatched.
Review access bindings anew after changing toolkits. Failed or declined
checks leave the old lock in place. A successful check replaces one file,
`lsf.lock`. Review and commit it yourself.

Run `lsf rollback` to preview the previous saved lock in this checkout and
`lsf rollback --apply` to test it before restoring it. The current lock must
still match the accepted update. This changes neither the running service
nor a deployed revision. Use the [operator workflow](application-delivery.md)
for delivery rollback.

## Free a workspace slot

`lsf doctor` shows the local host and revision reservations in an existing
installation. Each registry accepts eight at a time. A stopped node still
has a workspace. A pending operation keeps its slot until the helper confirms
what happened. An SSH account can have a different set of reservations.
The check does not contact the remote host.

Before you move a directory, initialize Git in an existing project or change
its local Git configuration, finish pending operations in the original
checkout. Use `lsf status` and `lsf recover` there. If you have retained
state, keep the original checkout and toolkit available. A new workspace
does not inherit access to that state.

If a build reports `workspace-count-limit` or `wsl-workspace-count-limit`,
choose a disposable project you no longer need. In **that** project,
check `lsf status`, run `lsf stop`, then review `lsf clean`. Retry the
original build. A refused reservation leaves the previous deployment
available. If the connection dropped and the outcome is uncertain, use
`lsf recover` and the original project and backend before retrying setup.

`lsf clean` protects retained application state. Do not delete the storage
directory or unregister the distribution to free a slot. Pruning SDK files
also leaves the workspace reservations in place.

## Inspect and recover storage

Two projects can restore the same SDK at once. The second installer waits
for the first to publish a complete copy, then verifies it before reuse.
If you see `toolkit-busy`, let the other install or restore finish before
retrying. An interrupted expansion leaves the previous selection available.

Run `lsf cache list --json`. Shared bytes count local installation files
once per stored copy. Logical bytes count the expanded SDK per project.
Linux also reports allocated blocks. Library packs, private runtime state,
remote storage and the managed distribution are separate. The bundle quota
counts local expansions. Untrusted or incomplete records prevent cleanup.

- Review `lsf cache prune` first. Add `--apply` to remove interrupted
  downloads and eligible unused expansions. Only the interrupted downloads
  need network access again. Repeat after interruption to finish cleanup.
- A default SDK stays available. To remove an unused expansion explicitly,
  append `--bundle SHA256` using the full value from the inventory. This
  still requires a recoverable verified archive and no active readers,
  pending approvals, workspaces or project pins.
- Keep an additional offline pin with `lsf cache pin --bundle SHA256 --apply`.
  Use `lsf cache unpin --bundle SHA256 --apply` to release just that pin.
  Neither command removes the archive.
- Review `lsf cache repair --bundle SHA256` and add `--apply` to reconstruct
  an SDK from a verified local archive. A damaged copy stays under the
  reported private name. If the archive or launcher's selected frontend is
  damaged too, run `lsf restore --repair --plan` in the pinned project.
  Then run `lsf restore --repair` to fetch missing or damaged assets and
  authenticate the entire selection. For a disconnected machine use
  `lsf restore --repair --offline --from PATH` with a verified transfer.
  Use the original release launcher for an older pin. This keeps the lock
  and existing workspace data. A failed authentication leaves the prior
  selection in place. The cache list reports retained distribution copies
  separately. Review them before disposal. Library packs may contain your
  only local copy. Keep a [reviewed backup](application-libraries.md).
- To stop using a withdrawn toolkit, run `lsf cache block --source COMMIT --apply`
  with the full developer source from the local inventory. The decision is
  local to this user. Offline inspection cannot establish current publisher
  revocation status. Only after independent review, use
  `lsf cache unblock --source COMMIT --apply` to allow that source again.
