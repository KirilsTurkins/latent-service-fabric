# Developer commands

Use `latent-dev` on a development node. For production, see the
[Operator CLI](../reference/operator-cli.md).

## Small application projects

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

## Explicit workflow

[Workspace setup](../start/development-workspace.md) defines `$Workspace`, `$Project`
and `dev` in Bash or PowerShell. Try `dev --help` or `dev build --help`.
The full command is `latent-dev --state-root PATH dev COMMAND` (`latent-dev.exe`
on Windows). Put `--editor-diagnostics` before `dev`.

## The everyday loop

After [creating a capsule](../component-development/creating-a-capsule.md),
keep `up` running in another terminal. In the first terminal, run

```bash
dev build --workspace "$Workspace" --project "$Project"
dev deploy --workspace "$Workspace"
dev test --workspace "$Workspace" --environment node
dev logs --workspace "$Workspace"
```

A failed build leaves the last deployment intact. `test` checks
`tests/scenarios.json`. Expected application errors can pass.
A signed fixture approves one build for 30 minutes. For changes, expiry or
watch mode, see [editing and recovery](../learn/deliver-and-recover-a-capsule.md).

## Create and prepare

| Command | Use it to | Main arguments |
| --- | --- | --- |
| `doctor` | Inspect host prerequisites and optionally a workspace node | `--workspace NAME` is optional |
| `init` | Create a project from an authenticated language template | Destination, `--bundle`, `--template`, `--template-sha256` |
| `dependencies` | Verify a captured project offline or copy its build inputs | `--project`, optional `--expect-lock`, `--expect-snapshot` and `--copy-to` |
| `trust` | Approve the project's current build recipe | `--workspace`, `--project`, optional `--expect-snapshot` |
| `build` | Compile the reviewed project using installed tools | `--workspace`, `--project` |
| `executable-approval-request` | Inspect the last failed Rust build's private request after reaping | `--workspace`; no path selector |
| `prepare-test` | Prepare a stopped disposable node to accept the selected build | `--workspace`, `--consent-test-fixtures`, `--admission trusted-local` or `signed-fixture`; optional `--fixtures FILE` |
| `editor` | Write optional VS Code process tasks without running them | `--workspace`, `--project`, `--frontend` |

Use `prepare-test` in a `test-` workspace with the tutorial's admission
profile. Keep that profile if a build fails. For recipe or tool changes,
review and renew `trust`. Source edits alone never approve a recipe.

After reviewing the exact Rust request, pass `--executable-approval sha256:...`
to `build` or `up --watch` with a matching frontend and helper. The project descriptor
and SDK locks stay intact. Changes to source, recipe or compiler inputs invalidate
approval. Watch cannot renew it. See [captured Cargo dependencies](../component-development/rust-dependencies.md)
for review, cache binding and compiler containment.

For C, TypeScript, Java and C#, the matching installed SDK can
[generate editor files and check types offline](../development/editor-task-integration.md).
Generate editor tasks after creating and trusting the project:

```bash
dev editor --workspace "$Workspace" --project "$Project" --frontend "$Frontend"
```

In VS Code, choose **Tasks: Run Task** for build, watch, logs, status, recovery or
down. Existing task files are preserved. Opening the folder starts no task.

## Move a reviewed project offline

After [capturing the dependencies](add-application-libraries.md), review the selected inputs.
Run `dev dependencies --project "$Project"` without starting a node.
Review `result.capture.lockDigest` and `result.snapshot` independently.
The lock describes the dependency selection. The snapshot also covers the
selected sources and project descriptor, so editing a source can change just
the snapshot.

Set `ReviewedLock` and `ReviewedSnapshot` to those reviewed SHA-256 values.
Choose a new directory for the copy. In Bash, run

```bash
dev dependencies --project "$Project" --expect-lock "$ReviewedLock" --expect-snapshot "$ReviewedSnapshot" --copy-to ./offline-app
dev dependencies --project ./offline-app --expect-lock "$ReviewedLock" --expect-snapshot "$ReviewedSnapshot"
dev trust --workspace "$Workspace" --project ./offline-app --expect-snapshot "$ReviewedSnapshot"
dev build --workspace "$Workspace" --project ./offline-app --expect-snapshot "$ReviewedSnapshot"
```

The copy contains selected build inputs. Install the matching tools in the
destination workspace separately. If a digest differs, inspect the changes
before trusting the new recipe. See [offline builds](../development/packaged-developer-qualification.md)
for the language-specific inputs.

## Run and test

| Command | Use it to | Main arguments |
| --- | --- | --- |
| `up` | Start and own the foreground node session | `--workspace`; optional `--watch --project PATH` |
| `deploy` | Publish and select the last accepted build | `--workspace` |
| `test` | Run the selected scenario suite | `--workspace`, `--environment node` or `portable`; optional repeated `--select CASE_ID` |
| `invoke` | Call one deployed function | `--workspace`, `--service`, `--contract`, `--function`, `--input` |

Check the greeting in your working tree against the deployed build.

```bash
dev test --workspace "$Workspace" --environment node --project "$Project" --select greeting-0
```

All wrappers pass `--project`. The recipe and source, including test
expectations, must match the accepted build before any fixture or call.
On `test-project-mismatch-rebuild-and-deploy`, review the edits, rebuild
and explicitly deploy. Omit `--project` to test the workspace deployment.
Check the publication, release digest and route generation in the report.

In a `test-` workspace, [watch](../learn/deliver-and-recover-a-capsule.md)
with `up --watch --project PATH --test-select greeting-0`. Use exact case
IDs. Missing IDs list available cases and leave the deployment intact.
A failed assertion after deployment leaves the new revision active.

Portable tests additionally need `--project`, `--artifacts`, `--portable-bundle`
and `--controlled-development`. They run already compiled components and cover
a smaller set of behavior. See [portable tests](../component-development/portable-tests.md)
before selecting this environment.

## Measure runtime use

Add `--measure-runtime` to a signed node
`test` or to `up --watch` with focused post-deployment cases. Select one
to sixteen cases. With the node running, inspect the last confirmed deployment.

```bash
dev status --workspace "$Workspace" --runtime
dev status --workspace "$Workspace" --runtime --wait-idle
```

The second command waits for a sample with no retained tenant sessions.
Missing observations cannot establish zero usage. Compare [tenant accounting](../runtime/activation-runtime.md)
with process memory separately.

## Test a stateful command

[Check the Linux helper's storage](../development/installed-transaction-rpc.md#check-the-linux-workspace-filesystem)
before setup. On a stopped, configured test node, run
`dev prepare-state-roots --workspace "$Workspace"` for state and checkpoint
directories. [Set up the namespace](../development/installed-transaction-rpc.md)
for your aggregate template. Commands can change durable state. Use a disposable
workspace and select one case with `--allow-transaction-commands --select CASE_ID`. Add
`--with-aggregate-peer` only for the first update with the private fixture.
Check the returned acknowledgement separately. After a lost reply,
[inspect the original command](../operations/transaction-recovery.md)
before attempting another change.

## Inspect and recover

For a current source frontend, use `dev doctor --workspace "$Workspace"` to
observe prerequisites and `dev preflight --input "$Composition" --workspace
"$Workspace"` to check a selected composition without deploying or invoking it.
[Inspect a composition](inspect-a-composition.md) distinguishes structural
support, actual preparation, current live observations and execution.

```bash
dev status --workspace "$Workspace"
dev build-status --workspace "$Workspace"
dev logs --workspace "$Workspace"
dev recover --workspace "$Workspace"
```

`status` reports the selected workspace and node state. `build-status` observes
ongoing compiler work. `logs` shows bounded node output. `recover` queries the
original pending operation after a lost response; it does not run the operation
again. `no-pending-operation` means there is nothing pending to recover.

An unknown or expired result remains uncertain. Keep the workspace and original
operation, restore connectivity, and inspect it before more work. Do not repeat
an uncertain invocation or force a conflicting deployment. An unreachable node
is not proof that it stopped.

`dev recover` recovers the frontend's pending operation. Business transaction
recovery has its own original command/attempt identity and namespace authority;
follow [transaction recovery](../operations/transaction-recovery.md) for that path.

## Stop and remove workspaces

```bash
dev down --workspace "$Workspace"
dev status --workspace "$Workspace"
```

Expect `state: stopped`. `down` retains the deployment, project and node data.
Start `up` again to use the retained deployment; no new `deploy` is needed.

To remove an owned workspace and its node data deliberately:

```bash
dev purge --workspace "$Workspace" --confirm-workspace "$Workspace"
```

If a purge is interrupted, inspect `dev status --workspace NAME`. A
`workflow.purgePending` result blocks new builds and starts.
[Finish the confirmed removal](../development/windows-developer-workflow.md)
before reusing the workspace slot.

The authored project folder remains. On Windows, the shared LSF WSL distro also
remains until every owned workspace has been purged. Inspect it with
`dev wsl-status`, then use `dev wsl-purge --confirm-distribution NAME` with the
exact returned distribution name if you want to remove it. Do not substitute a
different distro or shut down all WSL instances as application cleanup.

## Setup commands

See [workspace setup](../start/development-workspace.md) for the installation steps.

| Command | What it does |
| --- | --- |
| `acquire` | Verifies a local bundle and caches it privately |
| `client` | Installs one [external SDK](../learn/install-a-transaction-client.mdx) from `--inputs` or a verified `--bundle` |
| `provision` | Imports a verified LSF-owned WSL image with explicit `--consent-provision` |
| `wsl-workspace` | Creates a private Linux user for one workspace in that distro |
| `wsl-status` | Observes the owned distro and workspace registrations |
| `wsl-recover` | Reconciles an interrupted WSL registration change using its exact `--confirm-distribution` |
| `wsl-purge` | Removes the exact named owned distro after its workspaces are purged |
| `setup-standard` | Installs the [standard greeting, word count and shipping templates](../component-development/creating-a-capsule.md#use-a-standard-development-candidate) with their compiler and node |
| `setup-transaction` | Installs a [verified transaction workspace](#candidate-selection) |
| `prepare-aggregate` | Lets the operator configure a [private stream and reviewed namespace](../development/installed-transaction-rpc.md#private-aggregate-stream) on a disposable test node |
| `connect` | Selects an explicitly configured Linux or SSH backend |
| `install` | Installs the verified development node described by `--runtime-inputs` |
| `install-tools` | Installs the language compiler described by `--tool-inputs` |
| `devcontainer` | Writes opt-in container files from a verified Linux bundle; it does not build or start a container |

## Separate operator commands

The development TCP provider uses `latent-dev stream-operator` directly,
outside the `dev` shortcut. Follow the [stream operator guide](../runtime/outbound-stream-operator.md)
to prepare configuration, review grants, audit usage and recover a rotation.
For a refused upgrade, use `up --original-after-refused-upgrade` only with
the [original runtime recovery procedure](../operations/transaction-recovery.md).

## Read a result

Successful commands end with a JSON result containing `code: success`. Tests also
report `passed` and individual scenario results. Foreground commands print events
such as `ready`, `deployed`, `post-deploy-tests` and `edit-failed` as work progresses.

| Exit status | Meaning |
| --- | --- |
| `0` | The command completed successfully |
| `2` | Rejected or unavailable input; inspect the reported code |
| `3` | Required tests failed |
| `5` | An operation's outcome is uncertain; recover the original operation |
| `130` | Interrupted; inspect status before assuming cleanup |

For a signature or tool mismatch, obtain the matching verified packages.
Choose a free port for a new workspace. For a denied capability, review
the scoped grant with the operator.

## Candidate selection

The [Development downloader](../start/developer-setup.md#download-development-candidates)
requires the maintainer's approved selection. This example shows the file
shape. Replace both placeholders in each object with the approved values.

```json
{
  "developer": {
    "schemaVersion": "latent.native-publisher-policy.v1",
    "repository": "KirilsTurkins/latent-service-fabric",
    "workflow": ".github/workflows/developer-tools.yml",
    "sourceRef": "refs/heads/development",
    "sourceCommit": "APPROVED_COMMIT",
    "version": "APPROVED_VERSION",
    "purpose": "candidate"
  },
  "runtime": {
    "schemaVersion": "latent.native-publisher-policy.v1",
    "repository": "KirilsTurkins/latent-service-fabric",
    "workflow": ".github/workflows/native-runtime.yml",
    "sourceRef": "refs/heads/development",
    "sourceCommit": "APPROVED_COMMIT",
    "version": "APPROVED_VERSION",
    "purpose": "candidate"
  }
}
```

Download `--profile standard` for `dev setup-standard` or `--profile transaction`
for `dev setup-transaction`. Use a fresh `test-` name. [Recheck copied
inputs](verify-candidate.md) and [verify the setup script](../start/developer-setup.md#verify-the-workspace-script).
It passes `--inputs`, `--selection-sha256`, `--language`, `--port` and
`--consent-install`. Windows also needs `--windows-verifier` and
`--windows-verifier-sha256`. Use `--consent-provision` for a new WSL2 image
or `--ssh-backend` for an approved remote host.

Setup verifies the selection and returns tool, template and runtime IDs.
Trust the project and start the node separately. Check `dev status --workspace NAME`
after interruption. For `setup-pending`, [resume](../development/windows-developer-workflow.md#resume-candidate-setup)
with `--resume` and omit `--consent-provision`. For `setup-conflict`, choose
a fresh name. For a completed setup with a lost reply,
[reopen the workspace](../development/windows-developer-workflow.md#reopen-a-completed-candidate)
using `--reopen` without consent flags. Use `dev recover` for unresolved application commands.

## Configure an SSH backend

The administrator supplies a dedicated account, private identity file,
known-hosts file checked through another trusted channel, and matching helper
at `/opt/latent-dev/helper.pyz` with `/usr/local/bin/python3.13` (3.13.17).
Use the selected `helperSha256`. Keep these inputs outside the project.

```json
{
  "kind": "ssh",
  "helperSha256": "sha256:REPLACE_WITH_SELECTED_HELPER_DIGEST",
  "host": "dev.example.test",
  "port": 22,
  "user": "lsfdev",
  "identityFile": "C:\\LSF Private\\id_ed25519",
  "knownHosts": "C:\\LSF Private\\known_hosts",
  "ssh": "C:\\Windows\\System32\\OpenSSH\\ssh.exe"
}
```

Use absolute Linux paths and `/usr/bin/ssh` on Linux. Use literal paths without
OpenSSH substitutions. The frontend disables agents, forwarding and proxies.
A missing identity, untrusted host key or different helper stops setup.
`dev connect --workspace NAME --backend-config FILE --require-backend ssh`
selects SSH alone on a current frontend. Skip that command when using
`setup-standard` or `setup-transaction`. Both connect as part of installation.
