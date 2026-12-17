# Creating a capsule

Create a small program and run it on your development node. Start with a greeting,
then try a word counter or shipping calculator. Each accepts typed input and
returns either an answer or a helpful application error.

Choose the [released toolkit](../start/developer-setup.md) and
[set up your workspace](../start/development-workspace.md), or use a
[standard Development candidate](#use-a-standard-development-candidate).
Keep the setup terminal open. It defines `dev`, `$Language`, `$Workspace`,
`$Project` and the template identities on both operating systems.

Select **Rust**, **C**, **TypeScript**, **Go**, **Java** or **C# / .NET** above a code
example. Your selection is shared across the examples. The build, deploy and test
commands work the same way for every language; use the language you installed
during setup.

To use a third-party library or a local dependency with the development
authoring tools, follow [Add a library to your capsule](application-dependencies.md#add-a-library-to-your-capsule).

## Use a standard Development candidate

For the latest templates and project checks, select an approved **standard**
guest from the [Development downloader](../start/developer-setup.md#download-development-candidates).
Use this path for the updated C greeting and installed Go resolver. Skip this
section if you already set up the released toolkit.

Follow the downloader's approval and signature steps first. Use a new directory,
a free port, and a new `test-` workspace for this selection. The examples use
Go. You can substitute `rust`, `c`, `java`, `typescript` or `dotnet` in both steps.

**Linux x86-64**

```bash
export LSF_INPUTS="$HOME/LSF-standard"
python3.13 -I starter/get-lsf-candidate.pyz --policies "$Policies" \
  --developer-run "$ToolsRun" --runtime-run "$RuntimeRun" \
  --backend linux --profile standard --language go --output "$LSF_INPUTS"
```

**Windows x86-64 with WSL2**

```powershell
$Inputs = "$HOME/LSF-standard"
py -3.13 -I starter/get-lsf-candidate.pyz --policies "$Policies" `
    --developer-run "$ToolsRun" --runtime-run "$RuntimeRun" `
    --backend wsl2 --profile standard --language go --output "$Inputs"
if ($LASTEXITCODE -ne 0) { throw 'Candidate preparation failed.' }
```

Save the printed digests separately. If the inputs have moved, [recheck
the copy](../how-to/verify-candidate.md).
[Verify the workspace script](../start/developer-setup.md#verify-the-workspace-script)
in this terminal. Setup installs the test node and compiler. On Windows,
add `-Provision` only for an approved new WSL image. To check an existing image first, run
`. $WorkspaceScript -SessionOnly -Inputs $Inputs`, then `dev wsl-status`.

```bash
source "$WorkspaceScript" go test-my-greeting "$HOME/Projects/My greeting" 18080 standard "$SelectionSha256"
```

```powershell
. $WorkspaceScript -Language go -Inputs $Inputs -SelectionSha256 $SelectionSha256
```

For [SSH](../how-to/developer-commands.md#configure-an-ssh-backend), select
`--backend ssh` instead. Append the absolute backend file path on Linux or
`-SshBackend $BackendFile` on Windows. Do not request WSL provisioning.
The script sets `$StandardTools` to the Linux compiler directory and exposes
the template digests below. Current .NET development bundles also provide
[Task.Delay without TCP](dotnet-authoring.md#wait-for-a-timer-without-a-tcp-grant).
Transaction templates require a
[separate workspace](../learn/create-a-stateful-capsule.mdx).

## 1. A greeting capsule

The first program accepts a name and returns a greeting. An empty name produces
a helpful error instead. This is the complete implementation in your selected language:

<!-- lsf-example: guest/tutorial-greeting capsule -->

The WIT contract describes the input and the two possible kinds of answer:

```wit
greet: func(name: string) -> result<string, string>;
```

You will find this contract under `app/wit` in your project. Generated bindings
connect it to your language's function. For now, keep the contract unchanged.

## 2. Create the project

Choose the `greeting` template. Setup has already selected its verified bundle
and template settings. Run this same command on Windows or Linux:

```bash
dev init "$Project" --bundle "$Bundle" --template "$Language/greeting" --template-sha256 "$GreetingTemplate"
```

Open the project in your editor:

| File or folder | What you do with it |
| --- | --- |
| `app` | Edit the source and its WIT contract |
| `latent.project.json` | Review the compiler, build recipe and source files it can use |
| `tests/scenarios.json` | Read the named test cases |
| `tests/*-input.json`, `tests/*-expected.json` | See each input and its expected answer |

If the handler calls a library of your own, add its declaration and review the
captured inputs now. The [dependency walkthrough](application-dependencies.md#add-a-library-to-your-capsule)
includes a private library with a resource, an ordinary HTTP call and a
deployment check. Continue below for the standalone greeting.

For C, TypeScript, Java and C#, [generate editor files offline](../development/editor-task-integration.md#generate-types-offline)
to resolve WIT imports and SDK helpers against this project. Refresh them after
changing the contract or reviewing new packages.
You can run the [Go greeting tests](go-authoring.md#test-the-greeting-before-building)
or [Rust tutorial tests](rust-authoring.md#run-the-tutorial-unit-tests-offline)
before building. Only run host tests on code you trust.

## 3. Build and prepare the node

After reviewing the project, run these commands in the same terminal on either OS:

```bash
dev trust --workspace "$Workspace" --project "$Project"
dev build --workspace "$Workspace" --project "$Project"
dev prepare-test --workspace "$Workspace" --consent-test-fixtures --admission "$Admission"
```

Expect `code: success` from each command. The compiler comes from the selected
tool bundle. `prepare-test` prepares the stopped disposable node to accept this
application. Setup selected `trusted-local` for Rust/C or `signed-fixture` for the
other languages, including their required runtime permissions.

A signed fixture lasts 30 minutes and binds one build. If you edit that build or
the fixture expires, create a fresh disposable workspace before testing it. Use
the [edit guide](../learn/deliver-and-recover-a-capsule.md) for the supported watch loop.

If you closed the setup terminal, [reopen the completed candidate](../development/windows-developer-workflow.md#reopen-a-completed-candidate)
to recover the bundle and template settings. Keep the same language,
workspace, port and project. Skip the steps you already completed.

## 4. Start, deploy and test

Open a **second terminal** and start the node. Keep this command running.
For a **Development candidate**, set the same inputs and saved script digest,
[verify the script in this terminal](../start/developer-setup.md#verify-the-workspace-script),
then run the matching command below. Supply the original state path and workspace
if you customized them.

```bash
source "$WorkspaceScript" --session-only
dev up --workspace test-my-greeting
```

```powershell
. $WorkspaceScript -SessionOnly -Inputs $Inputs
dev up --workspace test-my-greeting
```

For the **released toolkit** use its original paths. Substitute your workspace
name if you chose another one.

**Windows (PowerShell):**

```powershell
& (Join-Path $env:USERPROFILE 'LSF-inputs-alpha5/frontend/bin/latent-dev.exe') `
    --state-root (Join-Path $env:LOCALAPPDATA 'LatentDev-tutorial') dev up --workspace test-my-greeting
```

**Linux (Bash):**

```bash
"$HOME/LSF-inputs-alpha5/frontend/bin/latent-dev" --state-root "$HOME/.latent-dev-tutorial" \
    dev up --workspace test-my-greeting
```

Wait for the `ready` event. In your **first terminal**, publish the accepted build
and run its tests with the same commands on either OS:

```bash
dev deploy --workspace "$Workspace"
dev test --workspace "$Workspace" --environment node
```

Expect `passed: true` and every required case to report `status: passed`.
`Ada` returns `Hello, Ada!`; an empty name produces the expected application error.
Some language profiles include additional runtime cases, so their case counts differ.

## 5. Send a request yourself

The greeting's first input file contains `["Ada"]`. Call it directly:

```bash
dev invoke --workspace "$Workspace" --service examples/my-greeting --contract examples:greeting/api@1.0.0 --function greet --input "$Project/tests/0-input.json"
```

The response includes `category: success`, the selected deployment and an encoded
payload. To display the typed answer, **on Windows**:

```powershell
$Reply = (dev invoke --workspace $Workspace --service examples/my-greeting `
    --contract examples:greeting/api@1.0.0 --function greet `
    --input (Join-Path $Project 'tests/0-input.json') | ConvertFrom-Json).result
[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Reply.data.payload.data))
```

Or **on Linux**:

```bash
dev invoke --workspace "$Workspace" --service examples/my-greeting --contract examples:greeting/api@1.0.0 --function greet --input "$Project/tests/0-input.json" \
    | python3 -c 'import base64,json,sys; print(base64.b64decode(json.load(sys.stdin)["result"]["data"]["payload"]["data"]).decode())'
```

Expected: `[{"ok":"Hello, Ada!"}]`. These are independent example calls. If a
response is lost, use `dev recover --workspace "$Workspace"` to inspect that
original call before making another one.

## 6. Try a word counter

This program counts groups separated by spaces, tabs or newlines. An empty
document has zero words. Very long input produces a readable error.

<!-- lsf-example: guest/tutorial-word-count capsule -->

```wit
count: func(text: string) -> result<u32, string>;
```

Stop the greeting with `dev down --workspace "$Workspace"`. Create another
workspace and project using the [workspace setup](../start/development-workspace.md),
for example `test-my-words` and `My words`. Reuse your downloads and existing WSL
distro. Create the project with this command, then follow the same build, start,
deploy and test steps with that workspace name:

```bash
dev init "$Project" --bundle "$Bundle" --template "$Language/word-count" --template-sha256 "$WordCountTemplate"
```

The tests send `LSF runs small programs` and expect `4`. Look in
`tests/scenarios.json` for the service, contract and function to use in a direct call.

## 7. Try a shipping calculator

This program accepts an item count and whether delivery is express. It returns
a price in cents: 500 for standard delivery or 1200 for express, plus 75 per item.

<!-- lsf-example: guest/tutorial-shipping capsule -->

```wit
quote: func(items: u32, express: bool) -> result<u32, string>;
```

Use another project and workspace, then select the shipping template:

```bash
dev init "$Project" --bundle "$Bundle" --template "$Language/shipping" --template-sha256 "$ShippingTemplate"
```

Run the same build, start, deploy and test commands. Two items with standard delivery produce
`650`; express delivery produces `1350`. Zero items produce
`Choose between 1 and 100 items.` as a declared application error.

The three programs need no network, files or secrets. Their compilers can still
require explicitly granted runtime clocks or entropy. To add application access
to an outside service, continue with [capabilities](../learn/use-capabilities.md).

## 8. Clean up

Stop the selected node and inspect its state:

```bash
dev down --workspace "$Workspace"
dev status --workspace "$Workspace"
```

Expect `state: stopped`. Starting `up` again retains the deployment without another
deploy command. Keep this workspace if you are continuing with [editing and recovery](../learn/deliver-and-recover-a-capsule.md).
When you no longer need its node data, remove that workspace explicitly:

```bash
dev purge --workspace "$Workspace" --confirm-workspace "$Workspace"
```

Your project source remains. Repeat cleanup for each workspace you created.
The [developer command guide](../how-to/developer-commands.md#stop-and-remove-workspaces)
also explains when to remove the shared LSF-owned WSL distro.
