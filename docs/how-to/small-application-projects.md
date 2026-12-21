# Small application projects

[Install the LSF command](install-lsf.md) to use the compact workflow.
On the development branch, `latent-dev app` exposes the same project commands
as `lsf`. Contributors can also run `python tools/lsf.py`. These commands
need a verified installation with the matching language and profile.
For a release, follow that release's [setup guide](../start/developer-setup.md).

```sh
lsf new hello --lang java
cd hello
lsf run
lsf test --list
lsf invoke Mira
```

Open `src/app/Handler.java`. Change the greeting and the expectations in
`tests/cases.toml`, then run `lsf test`. A successful call prints its typed
result. A declared error has its own category. An ordinary run stops the
disposable node and retains the private workspace. A signed replacement
requires a new exact fixture. A failed operation may need `lsf recover`.
Never retry a mutation to find out what happened.

For a new standalone stateless project without extra providers, the
foreground node uses `fast-compile`. It compiles the component again in
each fresh process, even when the SDK reuses an unchanged build. A signed
foreground node uses a two-second clock lease. A restart can pause until
the preceding node's lease is covered. The runtime still checks the
persisted clock before it serves the next request.

| Task | Command |
| --- | --- |
| Build [a multi-capsule application](application-workspaces.md) | `lsf workspace new orders` |
| Try a [site with a local API](application-web.md) | `lsf web new status --api` |
| [Transfer a tested package](application-delivery.md) | `lsf package --out ../delivery` |
| Check the host without installing | `lsf doctor` |
| Inspect the selected tools, cases and runtime imports | `lsf inspect --wit` |
| List exact scoped decisions | `lsf review --json` |
| Build without invoking | `lsf build --frozen` |
| See the current owned workspace | `lsf status` |
| Run one case | `lsf test greeting-0` |
| Check the lock without changing it | `lsf lock --check` |
| [Review a toolkit change](toolkit-maintenance.md) or undo it | `lsf update` or `lsf rollback` |
| Preview adding files to an existing directory | `lsf init hello --lang java` |
| Inspect a beta project for conversion into a separate directory | `lsf migrate` |
| Stop the node or [free a workspace slot](toolkit-maintenance.md#free-a-workspace-slot) | `lsf stop` or `lsf clean` |

Preview commands need `--apply` to write. A migration compares the
original signed template with the actual working files. Changes it cannot
represent, including edits to the SDK, block the conversion. Keep the
original available for comparison. Migrating a checkout does not shrink
past Git history. Rebuild and review the new package before use.

Commit the source, small tests, `lsf.toml`, `lsf.lock`, dotfiles and native
inputs. The lock selects tools and does not authorize them. For a test policy,
review each decision returned by `lsf review --json` independently. Supply
`--approve SCOPE=IDENTITY` once for each authorized decision. Keep policies
out of the project. Non-interactive commands never prompt. Exit 2 indicates
a local or validation error, 3 a failed assertion or declared error, 4 a
missing approval and 5 an uncertain operation. An interruption returns 130.
Read the [project contract](../../rfcs/0010-small-application-projects.md)
for ownership and compatibility details.

## Existing code and editor support

Use `lsf init hello --lang java --adopt` to preview using an existing
handler and compatible tests. Select a dedicated source root with
`--source`. Existing package conflicts need a separate capsule directory.
See [application interfaces and editors](application-interfaces.md) for a
blank service, multiple methods, custom WIT and ordinary Rust and Go tests.

For beta.0, keep the original snapshot and source together. The
[migration guide](migrate-capsule.md) covers previewing changes, retaining
tests and assets, transferring captured libraries and reversing an in-place
conversion.

## Save and run

Use `lsf watch` or `lsf run --watch Mira` for the foreground edit loop.
Keep this terminal open. When you change the answer, update the matching
case in `tests/cases.toml` too. A new revision has a separate node,
signing material and operation history. The controller checks the result
before switching and draining the previous endpoint. A failed edit leaves
the previous working endpoint available. Check the reported address after
a successful change since the port can change. Ctrl+C or `lsf stop` in
the same checkout requests shutdown.

Use `lsf status` for the active and pending revisions. `lsf watch --json`
emits a line for each state change. It cannot grant a new permission.
After an approval expires, review the current scope before restarting.
If a reply is lost, run `lsf recover` from the original checkout before
editing or cleaning up. LSF checks the recorded operation ID. If the
node is stopped and a lookup is pending, it briefly starts that same node,
waits for authenticated readiness and stops it after the lookup. It never
resends the request. When nothing is pending, the last recorded operation
is history. Check its ID before drawing conclusions about the missing
reply. For a named counter change, use `lsf state recover NAME` instead.

Run `lsf watch --build-only` to skip deployment. Transaction projects
always watch in build-only mode. Use an explicit run to review the next
publication. An edit cannot reset a namespace or submit a command.

## Add a library or keep local state

[Select a library and restore it from a fresh clone](application-libraries.md)
when the language SDK alone no longer covers the application.
[Run a local counter](application-state.md) for a durable update, a rejected
update and recovery. Each workflow keeps downloaded files, generated
contracts and local authority outside the checkout.

[Add a file or request access](application-access.md) to use immutable
assets, test a loopback HTTP request, scope a disposable secret and
compare required access with the grants actually used by the node.
