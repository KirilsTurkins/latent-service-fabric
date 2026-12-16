# Set up your development workspace

[Get the developer tools](developer-setup.md), then save the setup file for
your OS to **Downloads**. It installs the compiler and node outside your
project. Keep the terminal open for the tutorial. The greeting defaults are
`Projects/My greeting`, workspace `test-my-greeting` and port `18080`.

For a [stateful capsule](../learn/create-a-stateful-capsule.mdx), use
the [script in the verified candidate](developer-setup.md#verify-the-workspace-script).
The commands below use the greeting project. Both setup scripts are shown
in full so you can review them before running them.

## If you use Windows

Use PowerShell on Windows x86-64 with working WSL2 and virtualization. Your editor
and commands stay on Windows; the compiler and node run in the LSF-owned distro.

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

if ($SessionOnly) { return }
if ($SshBackend -and (!$Transaction -or $Provision)) { throw 'SSH requires transaction setup without WSL provisioning.' }
if ($SelectionSha256 -and !$Transaction) { throw 'Select the transaction profile for this candidate.' }
$WindowsVerifier = (Get-Command gh.exe -CommandType Application).Source
$WindowsVerifierSha256 = 'sha256:' + (Get-FileHash -LiteralPath $WindowsVerifier -Algorithm SHA256).Hash.ToLowerInvariant()
if ($Transaction) {
    if (!$SelectionSha256) { throw 'Use the selectionSha256 printed by the verified downloader.' }
    $Setup = @('setup-transaction', '--workspace', $Workspace, '--inputs', $Inputs,
        '--language', $Language, '--port', $Port, '--selection-sha256', $SelectionSha256,
        '--windows-verifier', $WindowsVerifier, '--windows-verifier-sha256', $WindowsVerifierSha256,
        '--consent-install')
    if ($SshBackend) { $Setup += @('--ssh-backend', $SshBackend) }
    if ($Provision) { $Setup += '--consent-provision' }
    $Installed = (dev @Setup | ConvertFrom-Json).result
    $Bundle = $Installed.bundle
    $TransactionTools = $Installed.transactionTools
    $TransactionTemplate = $Installed.transactionTemplate
    $OrderDraftTemplate = $Installed.orderDraftTemplate
    $RuntimeDigest = $Installed.releaseManifestSha256
    $Admission = 'signed-fixture'
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Project) | Out-Null
    Write-Host "Transaction workspace ready on $($Installed.backend)."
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

For your **first workspace**, run this in PowerShell, choosing your downloaded language:

```powershell
. "$HOME/Downloads/setup-lsf-workspace.ps1" -Language rust -Provision
```

The leading dot loads the `dev` shortcut and project settings into this terminal.
`-Provision` creates the shared LSF distro and leaves other distros alone. For later
workspaces, omit `-Provision` to reuse it.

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
export Language="${1:-rust}"
export Workspace="${2:-test-my-greeting}"
Project="${3:-$HOME/Projects/My greeting}"
export Port="${4:-18080}"
export ToolProfile="${5:-standard}"
case "$Language" in rust|c|typescript|go|java|dotnet) ;; *) echo 'Choose a supported language.' >&2; return 2;; esac
[[ "$Workspace" =~ ^test-[a-z0-9][a-z0-9-]*$ ]] || { echo 'Use a test- workspace name.' >&2; return 2; }
[[ "$Port" =~ ^[0-9]+$ ]] && ((Port >= 1024 && Port <= 65535)) || { echo 'Choose a port from 1024 to 65535.' >&2; return 2; }
if [[ $ToolProfile == transaction ]]; then
    [[ $# -ge 6 && $# -le 7 && $6 =~ ^sha256:[0-9a-f]{64}$ ]] || { echo 'Supply the selectionSha256 and optional SSH file.' >&2; return 2; }
    Setup=(setup-transaction --workspace "$Workspace" --inputs "$Inputs" --language "$Language"
           --port "$Port" --selection-sha256 "$6" --consent-install)
    if [[ $# == 7 ]]; then
        [[ $7 == /* ]] || { echo 'Use an absolute SSH backend path.' >&2; return 2; }
        Setup+=(--ssh-backend "$7")
    fi
    Installed=$(dev "${Setup[@]}") || { echo "$Installed" >&2; return 1; }
    setup_field() { python3 -Ic 'import json,sys; print(json.load(sys.stdin)["result"][sys.argv[1]])' "$1" <<<"$Installed"; }
    Bundle=$(setup_field bundle)
    TransactionTools=$(setup_field transactionTools)
    TransactionTemplate=$(setup_field transactionTemplate)
    OrderDraftTemplate=$(setup_field orderDraftTemplate)
    RuntimeDigest=$(setup_field releaseManifestSha256)
    Admission=signed-fixture
    mkdir -p "$(dirname "$Project")"
    echo "Transaction workspace ready on $(setup_field backend)."
    return
fi
[[ $ToolProfile == standard && $# -le 5 ]] || { echo 'Unexpected profile or backend.' >&2; return 2; }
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

Run this in Bash, choosing your downloaded language:

```bash
source "$HOME/Downloads/setup-lsf-workspace.sh" rust
```

`source` loads the `dev` shortcut and project settings into this terminal.
Two workspaces under the same Linux account do not protect data from that
account; use separate accounts when that matters.

## Continue with your application

For transactions follow the [stateful setup](../learn/create-a-stateful-capsule.mdx).

Expect successful installation results followed by **Workspace ready**. The node
has not started yet. Open [Creating a capsule](../component-development/creating-a-capsule.md)
to create the project, build it, start the node and send your first request.
The remaining development commands are shared across Windows and Linux.

If `dev up` exits early, run `dev status --workspace` with the same name.
Check `cleanShutdown`, `failure` and any `startupFailure` report. Its
`terminalFailure` identifies the owner and reason. Its `observations`
identify the affected stages. Incomplete or ambiguous reports are omitted.
Confirm the process is stopped and reaped before restarting.

For `admission-restart-clock-floor`, [wait for the admission lease](../operations/transaction-recovery.md#restart-with-retained-state).
For `stateClock` permission failures, check signing policy validity.

Standard Rust and C use `trusted-local`. Other languages and all transaction
workspaces use `signed-fixture` with the compiler's runtime permissions. This approves
one build for 30 minutes. For changed builds, expiry and automatic watch,
see the [edit guide](../learn/deliver-and-recover-a-capsule.md).

## Set up another project

If you only need an external caller on Linux x86-64, you can
[install a transaction client](../learn/install-a-transaction-client.mdx)
using the same frontend and a separate client bundle.

Reuse the same downloads. Choose a different workspace and project; use a different
port if both nodes will run together. For a word counter, **on Windows**:

```powershell
. "$HOME/Downloads/setup-lsf-workspace.ps1" -Language rust -Workspace test-my-words -Project "$HOME/Projects/My words" -Port 18081
```

Or **on Linux**, the arguments are language, workspace, project and port:

```bash
source "$HOME/Downloads/setup-lsf-workspace.sh" rust test-my-words "$HOME/Projects/My words" 18081
```

If you chose a custom download directory, supply `-Inputs PATH` on Windows or set
`LSF_INPUTS` before sourcing the Linux script. Custom private state uses `-State`
or `LSF_STATE`; keep it outside the project and let the frontend create it.

For an occupied port, choose another port for a new workspace. If setup fails,
inspect the reported error before running more commands. A partial WSL import
needs `dev wsl-status` and the documented recovery path; do not repeat an uncertain
operation. See [Developer commands](../how-to/developer-commands.md).

## Use a remote Linux host instead

Use an [explicit SSH selection](../how-to/developer-commands.md#configure-an-ssh-backend).
For a transaction candidate follow the [remote setup](../learn/create-a-stateful-capsule.mdx#2-prepare-a-workspace-outside-the-repository).
On the published toolkit select `dev connect --workspace NAME --backend-config FILE`
and use the [manual installation](../development/windows-developer-workflow.md#implemented-controller-contracts).

The compiler and node run remotely. The management listener stays on the
remote loopback interface. After a lost connection restore access and inspect
status before recovering the original operation. `dev down` retains data.
An explicit purge removes only that workspace. The remote account, SSH service
and [devcontainer](../component-development/devcontainer.md) remain separate.
