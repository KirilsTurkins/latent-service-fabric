# Developer commands

Use `latent-dev` for the application loop: create a project, build it, run tests,
deploy it, and inspect or stop its development node. Use the separate
[Operator CLI](../reference/operator-cli.md) when administering a persistent node,
managing its policies, or performing staged production rollouts.

Start with [workspace setup](../start/development-workspace.md) if you have not
installed the tools. It defines a `dev` function in PowerShell or Bash that runs
your selected frontend with its private state directory. All examples below use
that function and the `$Workspace` and `$Project` variables from setup.

For help, run `dev --help` or `dev build --help`. Without the shortcut, the syntax
is `latent-dev --state-root PATH dev COMMAND`; on Windows the binary is
`latent-dev.exe`. Global options such as `--editor-diagnostics` go before `dev`.

## The everyday loop

After [creating a capsule](../component-development/creating-a-capsule.md), keep
the node's foreground `up` command running in a second terminal. In your working
terminal, the following commands work on Windows and Linux:

```bash
dev build --workspace "$Workspace" --project "$Project"
dev deploy --workspace "$Workspace"
dev test --workspace "$Workspace" --environment node
dev logs --workspace "$Workspace"
```

`build` compiles the reviewed source; `deploy` selects the accepted build to answer
requests. A failed build leaves the previous deployment unchanged. `test` checks
the required cases in `tests/scenarios.json`; an expected application error can
be a passing case. A failed test does not automatically undo a deployment.

The signed development fixture used by some languages approves a single build
for 30 minutes. A changed build or expired fixture needs a fresh disposable
workspace and a newly prepared fixture. See [editing and recovery](../learn/deliver-and-recover-a-capsule.md)
for this path and the supported automatic watch loop.

## Create and prepare

| Command | Use it to | Main arguments |
| --- | --- | --- |
| `doctor` | Inspect host prerequisites; add a workspace to inspect its node | `--workspace NAME` is optional |
| `init` | Create a project from an authenticated language template | Destination, `--bundle`, `--template`, `--template-sha256` |
| `dependencies` | Verify a captured project offline or copy its build inputs | `--project`, optional `--expect-lock`, `--expect-snapshot` and `--copy-to` |
| `trust` | Approve the project's current build recipe | `--workspace`, `--project`, optional `--expect-snapshot` |
| `build` | Compile the reviewed project using installed tools | `--workspace`, `--project` |
| `executable-approval-request` | Explicitly inspect the last owned failed/reaped Rust build's private executable-input request | `--workspace`; no path selector |
| `prepare-test` | Prepare a stopped disposable node to accept the selected build | `--workspace`, `--consent-test-fixtures`, `--admission trusted-local` or `signed-fixture`; optional `--fixtures FILE` |
| `editor` | Write optional VS Code process tasks without running them | `--workspace`, `--project`, `--frontend` |

`prepare-test` requires a workspace name starting with `test-`. Select the
admission profile from the tutorial; do not change it to bypass a rejected build.
When the recipe or selected tools change, review the change and run `trust` again.
Changing ordinary application source does not itself approve a new recipe.

The maintained Rust adapter accepts an explicit `--executable-approval
sha256:...` on `build` or `up --watch`, after review of that exact private request.
It changes neither the project descriptor nor SDK locks. Changed source, recipe
or compiler inputs invalidate the selection; watch never reapproves it. See
[captured Cargo dependencies](../component-development/rust-dependencies.md)
for request review, cache binding and supported compiler containment. These
commands need the matching current frontend/helper protocol.

Generate editor tasks after creating and trusting the project:

```bash
dev editor --workspace "$Workspace" --project "$Project" --frontend "$Frontend"
```

In VS Code, choose **Tasks: Run Task** for build, watch, logs, status, recovery or
down. Existing task files are preserved. Opening the folder starts no task.

## Move a reviewed project offline

Use the Development frontend after [capturing the dependencies](add-application-libraries.md).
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

To check the greeting in your working tree against the deployed build, run

```bash
dev test --workspace "$Workspace" --environment node --project "$Project" --select greeting-0
```

The six language wrappers supply `--project` for you. The helper compares
the project recipe and current source snapshot, including test inputs and
expectations, with the accepted build before preparing fixtures or invoking
the node. On `test-project-mismatch-rebuild-and-deploy`, review the edits,
build that project, check the result, then explicitly deploy it to this
workspace before retrying. Testing never deploys the project.

To test the workspace's accepted deployment independently of local edits, omit
`--project`. Check the publication, release digest and route generation in the
report to see which revision served the test.

Use `up --watch --project PATH --test-select greeting-0` to build and deploy edits,
then run a focused test in a supported `test-` workspace. Choose the exact case
ID from a scenario file listed in `latent.project.json`. If an ID disappears,
watch lists the available IDs and keeps the previous deployment. A failing
assertion after deployment reports the failure and leaves that deployment in
place. The [edit guide](../learn/deliver-and-recover-a-capsule.md)
shows the full foreground command for each OS. Keep that terminal open.

Portable tests additionally need `--project`, `--artifacts`, `--portable-bundle`
and `--controlled-development`. They run already compiled components and cover
a smaller set of behavior. See [portable tests](../component-development/portable-tests.md)
before selecting this environment.

## Measure runtime use

On the Development frontend, add `--measure-runtime` to a signed node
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

In a stopped, configured development workspace, use
`dev prepare-state-roots --workspace "$Workspace"` to prepare managed
state and checkpoint directories. A command test can change durable state.
Use a disposable node workspace and explicitly select the scenario with
`--allow-transaction-commands --select CASE_ID`. Follow the
[installed transaction guide](../development/installed-transaction-rpc.md)
for namespace setup and the six aggregate templates. Add
`--with-aggregate-peer` only for the first update with the private fixture.
Check the returned acknowledgement separately. After a lost reply,
[inspect the original command](../operations/transaction-recovery.md)
before attempting another change.

## Inspect and recover

For a current source frontend, use `dev doctor --workspace "$Workspace"` to
observe prerequisites and `dev preflight --input "$Composition" --workspace
"$Workspace"` to check a selected composition without deploying or invoking it.
[Inspect a composition](inspect-a-composition.md) distinguishes structural
support, actual preparation, current live observations and execution. These
newer checks require the matching Development frontend.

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

The authored project folder remains. On Windows, the shared LSF WSL distro also
remains until every owned workspace has been purged. Inspect it with
`dev wsl-status`, then use `dev wsl-purge --confirm-distribution NAME` with the
exact returned distribution name if you want to remove it. Do not substitute a
different distro or shut down all WSL instances as application cleanup.

## Setup commands

These are normally used by the [workspace setup guide](../start/development-workspace.md):

| Command | What it does |
| --- | --- |
| `acquire` | Authenticates a downloaded bundle and puts it in the private cache; it does not download it |
| `provision` | Imports a verified LSF-owned WSL image with explicit `--consent-provision` |
| `wsl-workspace` | Creates a private Linux user for one workspace in that distro |
| `wsl-status` | Observes the owned distro and workspace registrations |
| `wsl-recover` | Reconciles an interrupted WSL registration change using its exact `--confirm-distribution` |
| `wsl-purge` | Removes the exact named owned distro after its workspaces are purged |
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

Fix compiler errors in your source. For a signature or tool mismatch, obtain the
matching verified packages. For an occupied port, choose an unused port for a
new workspace. A denied capability needs the intended scoped policy, not a less
restrictive profile.

## Candidate selection

The [Development downloader](../start/developer-setup.md#download-transaction-candidates)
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

`dev setup-transaction` accepts one new `test-` workspace. The
[workspace scripts](../start/development-workspace.md) pass the saved
`--selection-sha256`, `--inputs`, `--language`, `--port` and `--consent-install`.
For direct Linux, WSL2 and SSH, the downloader supplies the script for the
selected frontend. [Check its digest](../start/developer-setup.md#verify-the-workspace-script)
before running it. Setup checks the script again against the selection.
The Windows frontend also needs the independently installed `--windows-verifier`
and `--windows-verifier-sha256`. Use `--consent-provision` only for a new
WSL2 image. For remote use supply the approved `--ssh-backend` instead.

Before workspace creation the frontend checks the selection, helper, Linux
verifier, trusted root, native development profile, compiler, both templates
and approved policies. Installation goes through the normal `install` and
`install-tools` transfers. A successful response supplies the bundle, template
identities, tool directory and runtime manifest digest. No project is trusted
and no node is started. On interruption inspect `dev status` and `dev recover`
before acting. A partially installed workspace is never adopted by setup.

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
`setup-transaction`, which connects as part of the installation.
