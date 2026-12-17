# Set up your development workspace

[Get the tools](developer-setup.md), save the matching greeting script in
**Downloads** and keep this terminal open. The greeting defaults to
`Projects/My greeting`, workspace `test-my-greeting` and port `18080`.
For [stateful capsules](../learn/create-a-stateful-capsule.mdx)
use the [verified candidate script](developer-setup.md#verify-the-workspace-script).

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
    [string]$Inputs = (Join-Path $env:USERPROFILE 'LSF-inputs-alpha5'),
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
if ($Transaction -or $Resume -or $Reopen -or $SelectionSha256 -or (Test-Path -LiteralPath (Join-Path $Inputs 'candidate.json'))) {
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
    return
}

$LinuxVerifierSha256 = 'sha256:' + (Get-FileHash -LiteralPath (Join-Path $Inputs 'gh-linux') -Algorithm SHA256).Hash.ToLowerInvariant()
$DeveloperPolicy = Join-Path $Inputs 'developer-policy.json'
$RuntimePolicy = Join-Path $Inputs 'native-policy.json'
$TrustedRoot = Join-Path $Inputs 'trusted_root.jsonl'
$Policy = Get-Content -LiteralPath $DeveloperPolicy -Encoding UTF8 | ConvertFrom-Json
$Version = $Policy.version

dev doctor
$Admission = if ($Language -in @('rust','c')) { 'trusted-local' } else { 'signed-fixture' }
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Project) | Out-Null

$WslBundle = (dev acquire --bundle-directory (Join-Path $Inputs 'wsl') `
    --publisher-policy $DeveloperPolicy --trusted-root $TrustedRoot `
    --verifier $WindowsVerifier --verifier-sha256 $WindowsVerifierSha256 `
    --version $Version --target linux-x86_64-wsl-rootfs --allow-candidate | ConvertFrom-Json).result
$WslInventory = Get-Content -LiteralPath (Join-Path $State "bundles\$($WslBundle.bundle)\rootfs-inventory.json") `
    -Encoding UTF8 | ConvertFrom-Json
if ($Provision) {
    dev provision --bundle $WslBundle.bundle --consent-provision
} else {
    dev wsl-status
}

dev wsl-workspace --workspace $Workspace --helper-sha256 $WslInventory.helperSha256
$Utf8 = [Text.UTF8Encoding]::new($false)
$RuntimeInputs = Join-Path $Inputs "$Workspace-runtime.json"
$ToolInputs = Join-Path $Inputs "$Workspace-$Language-tools.json"
$Common = @{
    version = $Version; trustedRoot = $TrustedRoot
    verifier = (Join-Path $Inputs 'gh-linux'); verifierSha256 = $LinuxVerifierSha256
    allowCandidate = $true; consent = $true
}
$Runtime = $Common.Clone()
$Runtime.schemaVersion = 'latent.dev.install-inputs.v1'
$Runtime.releaseDirectory = Join-Path $Inputs 'native'
$Runtime.publisherPolicy = $RuntimePolicy
$Runtime.profile = 'local-experimental-v1'
$Runtime.port = $Port
$Tools = $Common.Clone()
$Tools.schemaVersion = 'latent.dev.tool-inputs.v1'
$Tools.bundleDirectory = Join-Path $Inputs $Language
$Tools.publisherPolicy = $DeveloperPolicy
$Tools.language = $Language
[IO.File]::WriteAllText($RuntimeInputs, ($Runtime | ConvertTo-Json), $Utf8)
[IO.File]::WriteAllText($ToolInputs, ($Tools | ConvertTo-Json), $Utf8)
dev install --workspace $Workspace --runtime-inputs $RuntimeInputs
$InstalledTools = (dev install-tools --workspace $Workspace --tool-inputs $ToolInputs | ConvertFrom-Json).result

$Templates = (dev acquire --bundle-directory $Tools.bundleDirectory `
    --publisher-policy $DeveloperPolicy --trusted-root $TrustedRoot `
    --verifier $WindowsVerifier --verifier-sha256 $WindowsVerifierSha256 `
    --version $Version --target linux-x86_64 --allow-candidate | ConvertFrom-Json).result
$Bundle = $Templates.bundle
$Index = Get-Content -LiteralPath (Join-Path $State "bundles/$Bundle/templates.json") -Raw | ConvertFrom-Json
$GreetingTemplate = $Index.templates.greeting.identity
$WordCountTemplate = $Index.templates.'word-count'.identity
$ShippingTemplate = $Index.templates.shipping.identity
Write-Host 'Workspace ready. Continue with Creating a capsule in this terminal.'
```

For your **first workspace**, select the downloaded language.

```powershell
. "$HOME/Downloads/setup-lsf-workspace.ps1" -Language rust -Provision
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
export Inputs="${LSF_INPUTS:-$HOME/LSF-inputs-alpha5}"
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
if [[ $ToolProfile == transaction || -n $SetupMode || $# -ge 6 || -e $Inputs/candidate.json ]]; then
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
    return
fi
export BundlePath="$Inputs/$Language"
Admission=signed-fixture
if [[ $Language == rust || $Language == c ]]; then Admission=trusted-local; fi
mkdir -p "$(dirname "$Project")"
python3 - <<'PY'
import hashlib, json, os, pathlib, shutil
root = pathlib.Path(os.environ['Inputs'])
language = os.environ['Language']
workspace = os.environ['Workspace']
assert language in ('rust', 'c', 'typescript', 'go', 'java', 'dotnet')
manifest = json.loads((root/'linux/developer-bundle.json').read_text())
helper = next(file for file in manifest['files'] if file['path'] == 'helper.pyz')
verifier = root/'gh-linux'
host = pathlib.Path(shutil.which('gh'))
if verifier.is_symlink(): raise ValueError('Linux verifier must be a regular file')
if verifier.exists():
    if not verifier.is_file() or verifier.read_bytes() != host.read_bytes():
        raise ValueError('Choose a fresh inputs directory for the changed verifier')
else:
    with host.open('rb') as binary, verifier.open('xb') as copy: shutil.copyfileobj(binary, copy)
    verifier.chmod(0o700)
identity = 'sha256:'+hashlib.sha256(verifier.read_bytes()).hexdigest()
def save(name, value):
    (root/name).write_text(json.dumps(value)+'\n')
save('direct-backend.json', dict(kind='linux', helperSha256=helper['sha256'],
     python='/usr/local/bin/python3.13', helper=str(root/'frontend/helper.pyz')))
common = dict(version=manifest['version'], trustedRoot=str(root/'trusted_root.jsonl'),
              verifier=str(verifier), verifierSha256=identity, allowCandidate=True, consent=True)
save(workspace+'-runtime.json', dict(common, schemaVersion='latent.dev.install-inputs.v1',
     releaseDirectory=str(root/'native'), publisherPolicy=str(root/'native-policy.json'),
     profile='local-experimental-v1', port=int(os.environ['Port'])))
tools = dict(common, schemaVersion='latent.dev.tool-inputs.v1', bundleDirectory=os.environ['BundlePath'],
             publisherPolicy=str(root/'developer-policy.json'), language=language)
save(workspace+'-tools.json', tools)
PY
dev doctor
dev connect --workspace "$Workspace" --backend-config "$Inputs/direct-backend.json"
dev install --workspace "$Workspace" --runtime-inputs "$Inputs/$Workspace-runtime.json" > "$Inputs/$Workspace-install.json"
dev install-tools --workspace "$Workspace" --tool-inputs "$Inputs/$Workspace-tools.json" > "$Inputs/$Workspace-compiler.json"

Version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$Inputs/developer-policy.json")
VerifierIdentity="sha256:$(sha256sum "$Inputs/gh-linux" | cut -d' ' -f1)"
dev acquire --bundle-directory "$BundlePath" \
    --publisher-policy "$Inputs/developer-policy.json" --trusted-root "$Inputs/trusted_root.jsonl" \
    --verifier "$Inputs/gh-linux" --verifier-sha256 "$VerifierIdentity" \
    --version "$Version" --target linux-x86_64 --allow-candidate > "$Inputs/$Workspace-templates.json"
workspace_result() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["result"][sys.argv[2]])' "$Inputs/$Workspace-$1.json" "$2"; }
Bundle=$(workspace_result templates bundle)
template_identity() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["templates"][sys.argv[2]]["identity"])' "$State/bundles/$Bundle/templates.json" "$1"; }
GreetingTemplate=$(template_identity greeting)
WordCountTemplate=$(template_identity word-count)
ShippingTemplate=$(template_identity shipping)
echo 'Workspace ready. Continue with Creating a capsule in this terminal.'
```

In Bash, choose the downloaded language.

```bash
source "$HOME/Downloads/setup-lsf-workspace.sh" rust
```

`source` loads `dev` and your settings. Use separate accounts to isolate projects.

## Continue with your application

After **Workspace ready**, [create a capsule](../component-development/creating-a-capsule.md)
or continue the [counter](../learn/create-a-stateful-capsule.mdx).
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
. "$HOME/Downloads/setup-lsf-workspace.ps1" -Language rust -Workspace test-my-words -Project "$HOME/Projects/My words" -Port 18081
```

```bash
source "$HOME/Downloads/setup-lsf-workspace.sh" rust test-my-words "$HOME/Projects/My words" 18081
```

Set `-Inputs` or `LSF_INPUTS` for custom paths. Keep `-State` or `LSF_STATE`
outside the project. After a partial WSL import check `dev wsl-status` and
follow [recovery](../how-to/developer-commands.md).

## Use a remote Linux host instead

Choose [SSH](../how-to/developer-commands.md#configure-an-ssh-backend).
Use [remote setup](../learn/create-a-stateful-capsule.mdx#2-prepare-a-workspace-outside-the-repository)
for transaction candidates or [manual installation](../development/windows-developer-workflow.md#implemented-controller-contracts)
with `dev connect --workspace NAME --backend-config FILE` for the published toolkit.

The compiler, node and loopback listener stay remote. Reconnect and inspect
status before recovery. `dev down` retains data. Purge removes only this
workspace, leaving the account, SSH service and [container](../component-development/devcontainer.md).
