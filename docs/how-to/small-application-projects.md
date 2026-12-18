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

| Task | Command |
| --- | --- |
| Check the host without installing | `lsf doctor` |
| Inspect the selected tools, cases and runtime imports | `lsf inspect --wit` |
| List exact scoped decisions | `lsf review --json` |
| Build without invoking | `lsf build --frozen` |
| See the current owned workspace | `lsf status` |
| Run one case | `lsf test greeting-0` |
| Check the lock without changing it | `lsf lock --check` |
| Preview a toolkit change or undo it | `lsf update` or `lsf rollback` |
| Preview adding files to an existing directory | `lsf init hello --lang java` |
| Inspect a beta project for conversion into a separate directory | `lsf migrate` |
| Stop the node or remove its disposable workspace | `lsf stop` or `lsf clean` |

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
