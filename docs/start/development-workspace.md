# Set up your development workspace

For a small `lsf.toml` project, [start with the launcher](application-development.md).
`lsf run` provisions the workspace after your approval. The manual steps
below are for the explicit `latent-dev` workflow.

[Get the tools](developer-setup.md) and
[verify the setup script](developer-setup.md#verify-the-workspace-script)
included with your selection. Keep the same terminal open. Use the script
from that download. The copies below are available for inspection.

For the greeting, select `standard`. Use a new project directory, workspace
`test-my-greeting` and a free port, here `18080`. Replace `rust` with the
language you downloaded. For the `transaction` selection, use the commands in
[Create a stateful capsule](../learn/create-a-stateful-capsule.mdx#2-prepare-a-workspace-outside-the-repository).

## If you use Windows

Use PowerShell on Windows x86-64 with virtualization and WSL2. The compiler
and node run in the LSF distro.

<!-- lsf-download: setup-lsf-workspace.ps1 -->

```powershell
param(
    [ValidateSet('rust','c','typescript','go','java','dotnet')][string]$Language = 'rust',
    [ValidatePattern('^test-[a-z0-9][a-z0-9-]*$')][string]$Workspace = 'test-my-greeting',
    [string]$Project = (Join-Path $env:USERPROFILE 'Projects\My greeting'),
    [ValidateRange(1024,65535)][int]$Port = 18080,
    [string]$Inputs = (Join-Path $env:USERPROFILE 'LSF-standard'),
    [string]$State = (Join-Path $env:LOCALAPPDATA 'LatentDev-tutorial'),
    [switch]$Provision,
    [switch]$Resume,
    [switch]$Reopen,
    [switch]$Transaction,
    [ValidatePattern('^sha256:[0-9a-f]{64}$')][string]$SelectionSha256,
    [ValidateNotNullOrEmpty()][string]$SshBackend,
    [switch]$SessionOnly
)
$ErrorActionPreference = 'Stop'
$Frontend = Join-Path $Inputs 'frontend/bin/latent-dev.exe'
function dev {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$DevArguments)
    & $Frontend --state-root $State dev @DevArguments
    if ($LASTEXITCODE -ne 0) { throw 'The command failed. Inspect its output before continuing.' }
}

if ($Reopen -and ($Resume -or $Provision -or $SessionOnly)) { throw 'Reopen the original workspace without provisioning, resume or session-only.' }
if ($SessionOnly) { return }
if ($SshBackend -and (!$SelectionSha256 -or $Provision)) { throw 'SSH needs a selection and no provisioning.' }
$WindowsVerifier = (Get-Command gh.exe -CommandType Application).Source
$WindowsVerifierSha256 = 'sha256:' + (Get-FileHash -LiteralPath $WindowsVerifier -Algorithm SHA256).Hash.ToLowerInvariant()
if (!$SelectionSha256) { throw 'Supply the saved selectionSha256.' }
$Command = if ($Transaction) { 'setup-transaction' } else { 'setup-standard' }
$Setup = @($Command, '--workspace', $Workspace, '--inputs', $Inputs,
    '--language', $Language, '--port', $Port, '--selection-sha256', $SelectionSha256,
    '--windows-verifier', $WindowsVerifier, '--windows-verifier-sha256', $WindowsVerifierSha256)
if ($Reopen) { $Setup += '--reopen' } else { $Setup += '--consent-install' }
if ($SshBackend) { $Setup += @('--ssh-backend', $SshBackend) }
if ($Provision) { $Setup += '--consent-provision' }
if ($Resume) { $Setup += '--resume' }
$Installed = (dev @Setup | ConvertFrom-Json).result
$Bundle = $Installed.bundle
$RuntimeDigest = $Installed.releaseManifestSha256
$Admission = 'signed-fixture'
if ($Transaction) {
    $TransactionTools = $Installed.transactionTools
    $TransactionTemplate = $Installed.transactionTemplate
    $OrderDraftTemplate = $Installed.orderDraftTemplate
} else {
    $StandardTools = $Installed.standardTools
    $GreetingTemplate = $Installed.greetingTemplate
    $WordCountTemplate = $Installed.wordCountTemplate
    $ShippingTemplate = $Installed.shippingTemplate
    $TaskDelayTemplate = if ($Installed.PSObject.Properties['taskDelayTemplate']) { $Installed.taskDelayTemplate }
    if ($Language -in @('rust','c')) { $Admission = 'trusted-local' }
}
if (!$Reopen) { New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Project) | Out-Null }
Write-Host "Workspace ready on $($Installed.backend)."
```

To create the managed distribution for the first time, run the command
below. Omit `-Provision` to reuse it. Check an existing installation with
`. $WorkspaceScript -SessionOnly -Inputs $Inputs`, then `dev wsl-status`.

```powershell
. $WorkspaceScript -Language rust -Inputs $Inputs -SelectionSha256 $SelectionSha256 -Provision
```

The leading dot loads `dev` and project settings. Use `-Provision` once
to create the shared LSF distro.

## If you use Linux

Use Ubuntu 24.04 x86-64, Linux 6.8 or newer, and Python 3.13.17 at
`/usr/local/bin/python3.13`. Run as your ordinary account. Your host administrator
supplies this interpreter; the downloaded frontend contains the helper.

<!-- lsf-download: setup-lsf-workspace.sh -->

```bash
set -euo pipefail
umask 077
export Inputs="${LSF_INPUTS:-$HOME/LSF-standard}"
Frontend="$Inputs/frontend/bin/latent-dev"
State="${LSF_STATE:-$HOME/.latent-dev-tutorial}"
dev() { "$Frontend" --state-root "$State" dev "$@"; }
if [[ ${1:-} == --session-only ]]; then return; fi
SetupMode=
case "${1:-}" in --resume|--reopen) SetupMode=$1; shift;; esac
export Language="${1:-rust}"
export Workspace="${2:-test-my-greeting}"
Project="${3:-$HOME/Projects/My greeting}"
export Port="${4:-18080}"
export ToolProfile="${5:-standard}"
case "$Language" in rust|c|typescript|go|java|dotnet) ;; *) echo 'Choose a supported language.' >&2; return 2;; esac
[[ "$Workspace" =~ ^test-[a-z0-9][a-z0-9-]*$ ]] || { echo 'Use a test- workspace name.' >&2; return 2; }
[[ "$Port" =~ ^[0-9]+$ ]] && ((Port >= 1024 && Port <= 65535)) || { echo 'Choose a port from 1024 to 65535.' >&2; return 2; }
[[ $ToolProfile == standard || $ToolProfile == transaction ]] || { echo 'Unknown profile.' >&2; return 2; }
[[ $# -ge 6 && $# -le 7 && $6 =~ ^sha256:[0-9a-f]{64}$ ]] || { echo 'Supply the selectionSha256 and optional SSH file.' >&2; return 2; }
Setup=("setup-$ToolProfile" --workspace "$Workspace" --inputs "$Inputs" --language "$Language"
       --port "$Port" --selection-sha256 "$6")
if [[ $SetupMode != --reopen ]]; then Setup+=(--consent-install); fi
if [[ -n $SetupMode ]]; then Setup+=("$SetupMode"); fi
if [[ $# == 7 ]]; then
    [[ $7 == /* ]] || { echo 'Use an absolute SSH backend path.' >&2; return 2; }
    Setup+=(--ssh-backend "$7")
fi
Installed=$(dev "${Setup[@]}") || { echo "$Installed" >&2; return 1; }
setup_field() { python3 -Ic 'import json,sys; print(json.load(sys.stdin)["result"][sys.argv[1]])' "$1" <<<"$Installed"; }
Bundle=$(setup_field bundle)
RuntimeDigest=$(setup_field releaseManifestSha256)
Admission=signed-fixture
if [[ $ToolProfile == transaction ]]; then
    TransactionTools=$(setup_field transactionTools)
    TransactionTemplate=$(setup_field transactionTemplate)
    OrderDraftTemplate=$(setup_field orderDraftTemplate)
else
    StandardTools=$(setup_field standardTools)
    GreetingTemplate=$(setup_field greetingTemplate)
    WordCountTemplate=$(setup_field wordCountTemplate)
    ShippingTemplate=$(setup_field shippingTemplate)
    TaskDelayTemplate=$(python3 -Ic 'import json,sys; print(json.load(sys.stdin)["result"].get("taskDelayTemplate",""))' <<<"$Installed")
    if [[ $Language == rust || $Language == c ]]; then Admission=trusted-local; fi
fi
if [[ $SetupMode != --reopen ]]; then mkdir -p "$(dirname "$Project")"; fi
echo "Workspace ready on $(setup_field backend)."
```

In Bash, choose the downloaded language.

```bash
source "$WorkspaceScript" rust test-my-greeting "$HOME/Projects/My greeting" 18080 standard "$SelectionSha256"
```

`source` loads `dev` and your settings. Use separate accounts to isolate projects.

## Continue with your application

After **Workspace ready**, [create a capsule](../component-development/creating-a-capsule.md)
or continue the [counter](../learn/create-a-stateful-capsule.mdx).
For a standard project, you can [set up your editor](../development/editor-task-integration.md)
on the Linux build host. The [Rust](../component-development/rust-authoring.md#run-the-tutorial-unit-tests-offline)
and [Go](../component-development/go-authoring.md#test-the-greeting-before-building)
starters also include tests you can run before building the component.
If interrupted, [resume setup or reopen a completed workspace](../development/windows-developer-workflow.md#resume-candidate-setup).

If `dev up` exits, check `dev status --workspace NAME`. Inspect
`cleanShutdown`, `failure` and `startupFailure` (`terminalFailure` and
`observations`). Confirm the process stopped and was reaped before restarting.
For `admission-restart-clock-floor`, [wait for the lease](../operations/transaction-recovery.md#restart-with-retained-state).
For `stateClock` denials check signing policy validity.

Standard Rust and C use `trusted-local`. Other guests and all transactions
use `signed-fixture` for one build and 30 minutes. See the [edit guide](../learn/deliver-and-recover-a-capsule.md).

## Set up another project

To call an existing application on Linux x86-64, [install a client](../learn/install-a-transaction-client.mdx).

Use a new name, path and port.

```powershell
. $WorkspaceScript -Language rust -Inputs $Inputs -SelectionSha256 $SelectionSha256 `
    -Workspace test-my-words -Project "$HOME/Projects/My words" -Port 18081
```

```bash
source "$WorkspaceScript" rust test-my-words "$HOME/Projects/My words" 18081 standard "$SelectionSha256"
```

Set `-Inputs` or `LSF_INPUTS` for custom paths. Keep `-State` or `LSF_STATE`
outside the project. After a partial WSL import check `dev wsl-status` and
follow [recovery](../how-to/developer-commands.md).

## Use a remote Linux host instead

Choose [SSH](../how-to/developer-commands.md#configure-an-ssh-backend).
Use [remote setup](../learn/create-a-stateful-capsule.mdx#2-prepare-a-workspace-outside-the-repository)
for a transaction workspace. For standard templates select `--backend ssh`
at download time. Append the absolute backend file path on Linux or
`-SshBackend $BackendFile` on Windows. Omit `-Provision`.

The compiler, node and loopback listener stay remote. Reconnect and inspect
status before recovery. `dev down` retains data. Purge removes only this
workspace, leaving the account, SSH service and [container](../component-development/devcontainer.md).
