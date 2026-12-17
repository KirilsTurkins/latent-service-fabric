# Get the developer tools

Download the `0.1.0-alpha.5` toolkit once, then create applications without an
LSF source checkout or a host language compiler. Choose Rust, C, TypeScript,
Go, Java or C#. The toolkit contains the frontend, selected compiler and templates,
and a development-test node. Windows also uses a managed WSL2 image.

These are the exact packages used in the completed Windows/WSL, native Windows,
Linux and SSH qualification. Their original development-test signatures remain
intact. The release signs the selection that identifies those packages. Use
[native installation](../installation.md) for a persistent server; the toolkit's
test node enables explicit disposable test fixtures.

For transaction development, [download a Development candidate](#download-development-candidates).
For the current greeting tools, [select a standard candidate](../component-development/creating-a-capsule.md#use-a-standard-development-candidate).
The released greeting tools below do not contain the transaction templates.

You need an independently installed **GitHub CLI 2.96.0 or newer** and network
access for the download. Windows needs PowerShell, its `tar` command, x86-64
hardware and working WSL2. Linux needs the supported Ubuntu 24.04 x86-64 host,
Python 3.12 or newer and the helper prerequisites described in the
[workspace setup](development-workspace.md#if-you-use-linux).
If GitHub CLI asks you to sign in, finish its normal sign-in flow first.

The commands authenticate the release selection before trusting its package
names, then check each original signature and file digest. They do not start a
node, install a system service, import a WSL distro or generate credentials.
Keep the resulting directory for offline setup and future projects.

## Download your toolkit

Save the setup file for your OS to **Downloads**, then run the short command
below it. Choose `rust`, `c`, `typescript`, `go`, `java` or `dotnet` (C#). You can expand **View the setup
script** to read exactly what it does; you do not need to copy or edit the script.
It keeps the publisher and package checks in place and stops if any check fails.

The download can be several hundred megabytes. The default destination is
`LSF-inputs-alpha5` in your home folder and must not already exist. If Downloads
is elsewhere on your machine, substitute that folder in the command.

### If you use Windows

<!-- lsf-download: get-lsf-tools.ps1 -->

```powershell
param(
    [ValidateSet('rust','c','typescript','go','java','dotnet')][string]$Language = 'rust',
    [string]$Inputs = (Join-Path $env:USERPROFILE 'LSF-inputs-alpha5')
)
$ErrorActionPreference = 'Stop'
$Version = '0.1.0-alpha.5'
$Repo = 'KirilsTurkins/latent-service-fabric'
if (Test-Path -LiteralPath $Inputs) { throw 'Choose a new input directory.' }
if ($Language -notin @('rust','c','typescript','go','java','dotnet')) { throw 'Choose a supported language.' }
New-Item -ItemType Directory -Path $Inputs | Out-Null
$Utf8 = [Text.UTF8Encoding]::new($false)
function Invoke-Gh {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$GhArguments)
    & gh @GhArguments
    if ($LASTEXITCODE -ne 0) { throw 'GitHub download or verification failed; stop here.' }
}
$Source = (Invoke-Gh api "repos/$Repo/commits/$Version" --jq .sha).Trim()
Invoke-Gh release download $Version --repo $Repo --dir $Inputs `
    --pattern developer-selection.json --pattern SHA256SUMS.sigstore.json
$Roots = @(Invoke-Gh attestation trusted-root)
[IO.File]::WriteAllLines((Join-Path $Inputs 'trusted_root.jsonl'), $Roots, $Utf8)
Invoke-Gh attestation verify (Join-Path $Inputs 'developer-selection.json') `
    --bundle (Join-Path $Inputs 'SHA256SUMS.sigstore.json') `
    --custom-trusted-root (Join-Path $Inputs 'trusted_root.jsonl') --repo $Repo `
    --cert-identity "https://github.com/$Repo/.github/workflows/native-runtime-release.yml@refs/tags/$Version" `
    --source-ref "refs/tags/$Version" --source-digest $Source --signer-digest $Source `
    --deny-self-hosted-runners
$Selection = Get-Content -LiteralPath (Join-Path $Inputs 'developer-selection.json') -Raw | ConvertFrom-Json
if ($Selection.version -ne $Version -or $Selection.purpose -ne 'controlled-development-toolkit') { throw 'Wrong toolkit selection.' }
foreach ($Name in @('windows','wsl','native',$Language)) {
    $Bundle = $Selection.bundles.PSObject.Properties[$Name].Value
    $Directory = Join-Path $Inputs $Name
    New-Item -ItemType Directory -Path $Directory | Out-Null
    foreach ($File in $Bundle.files) {
        Invoke-Gh release download $Version --repo $Repo --dir $Directory --pattern $File.asset
        $Downloaded = Join-Path $Directory $File.asset
        if ((Get-FileHash -LiteralPath $Downloaded -Algorithm SHA256).Hash.ToLowerInvariant() -ne $File.sha256) { throw 'Package digest mismatch.' }
        Move-Item -LiteralPath $Downloaded -Destination (Join-Path $Directory $File.name)
    }
    $Policy = $Selection.policies.PSObject.Properties[$Bundle.policy].Value
    $Attestation = if ($Name -eq 'native') { 'SHA256SUMS.sigstore.json' } else { 'attestation.json' }
    Invoke-Gh attestation verify (Join-Path $Directory 'SHA256SUMS') `
        --bundle (Join-Path $Directory $Attestation) --custom-trusted-root (Join-Path $Inputs 'trusted_root.jsonl') `
        --repo $Repo --cert-identity "https://github.com/$Repo/$($Policy.workflow)@$($Policy.sourceRef)" `
        --source-ref $Policy.sourceRef --source-digest $Policy.sourceCommit --signer-digest $Policy.sourceCommit `
        --deny-self-hosted-runners
}
foreach ($Pair in @(@('developer','developer-policy.json'),@('runtime','native-policy.json'))) {
    $Policy = $Selection.policies.PSObject.Properties[$Pair[0]].Value
    [IO.File]::WriteAllText((Join-Path $Inputs $Pair[1]), ($Policy | ConvertTo-Json), $Utf8)
}
$Verifier = $Selection.linuxVerifier
$VerifierArchive = Join-Path $Inputs 'gh-linux.tar.gz'
Invoke-WebRequest -Uri $Verifier.url -OutFile $VerifierArchive
if ((Get-FileHash -LiteralPath $VerifierArchive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Verifier.sha256) { throw 'Linux verifier digest mismatch.' }
tar -xzf $VerifierArchive -C $Inputs $Verifier.member
if ($LASTEXITCODE -ne 0) { throw 'Linux verifier extraction failed.' }
Copy-Item -LiteralPath (Join-Path $Inputs $Verifier.member) -Destination (Join-Path $Inputs 'gh-linux')
Expand-Archive -LiteralPath (Join-Path $Inputs 'windows/latent-dev-windows-x86_64.zip') `
    -DestinationPath (Join-Path $Inputs 'frontend')
$Frontend = Join-Path $Inputs 'frontend/bin/latent-dev.exe'
& $Frontend dev doctor
if ($LASTEXITCODE -ne 0) { throw 'Satisfy the reported host prerequisites before continuing.' }
```

Open PowerShell and run:

```powershell
& "$HOME/Downloads/get-lsf-tools.ps1" -Language rust
```

### If you use Linux

<!-- lsf-download: get-lsf-tools.sh -->

```bash
set -euo pipefail
umask 077
export LSF_LANGUAGE="${1:-rust}"
export LSF_INPUTS="${2:-$HOME/LSF-inputs-alpha5}"
case "$LSF_LANGUAGE" in rust|c|typescript|go|java|dotnet) ;; *) echo 'Choose a supported language.' >&2; exit 2;; esac
mkdir "$LSF_INPUTS"
cd "$LSF_INPUTS"
python3 - <<'PY'
import hashlib, json, os, pathlib, subprocess, zipfile

root = pathlib.Path.cwd()
repository = 'KirilsTurkins/latent-service-fabric'
version, language = '0.1.0-alpha.5', os.environ['LSF_LANGUAGE']
assert language in ('rust', 'c', 'typescript', 'go', 'java', 'dotnet')
def gh(*args):
    return subprocess.check_output(['gh', *args], timeout=900).decode('utf-8')
source = gh('api', f'repos/{repository}/commits/{version}', '--jq', '.sha').strip()
gh('release', 'download', version, '--repo', repository, '--dir', str(root),
   '--pattern', 'developer-selection.json', '--pattern', 'SHA256SUMS.sigstore.json')
roots = root/'trusted_root.jsonl'
roots.write_text(gh('attestation', 'trusted-root'))
def verify(file, attestation, workflow, ref, commit):
    gh('attestation', 'verify', str(file), '--bundle', str(attestation),
       '--custom-trusted-root', str(roots), '--repo', repository,
       '--cert-identity', f'https://github.com/{repository}/{workflow}@{ref}',
       '--source-ref', ref, '--source-digest', commit, '--signer-digest', commit,
       '--deny-self-hosted-runners')
verify(root/'developer-selection.json', root/'SHA256SUMS.sigstore.json',
       '.github/workflows/native-runtime-release.yml', f'refs/tags/{version}', source)
selection = json.loads((root/'developer-selection.json').read_text())
assert selection['version'] == version and selection['purpose'] == 'controlled-development-toolkit'
for name in ('linux', 'native', language):
    directory = root/name
    directory.mkdir()
    bundle = selection['bundles'][name]
    for file in bundle['files']:
        gh('release', 'download', version, '--repo', repository, '--dir', str(directory), '--pattern', file['asset'])
        downloaded = directory/file['asset']
        with downloaded.open('rb') as stream:
            assert hashlib.file_digest(stream, 'sha256').hexdigest() == file['sha256'], 'Package digest mismatch'
        downloaded.rename(directory/file['name'])
    policy = selection['policies'][bundle['policy']]
    attestation = 'SHA256SUMS.sigstore.json' if name == 'native' else 'attestation.json'
    verify(directory/'SHA256SUMS', directory/attestation, policy['workflow'], policy['sourceRef'], policy['sourceCommit'])
for kind, name in [('developer', 'developer-policy.json'), ('runtime', 'native-policy.json')]:
    (root/name).write_text(json.dumps(selection['policies'][kind])+'\n')
frontend = root/'frontend'
manifest = json.loads((root/'linux/developer-bundle.json').read_text())
with zipfile.ZipFile(root/'linux'/manifest['archive']['name']) as archive:
    archive.extractall(frontend)
for file in manifest['files']:
    path = frontend/file['path']
    path.chmod(0o700 if file['executable'] else 0o600)
print('Verified toolkit:', root)
print('Frontend:', frontend/'bin/latent-dev')
PY
"$PWD/frontend/bin/latent-dev" dev doctor
```

Open Bash and run:

```bash
bash "$HOME/Downloads/get-lsf-tools.sh" rust
```

## Check the result

After verification the frontend reports prerequisites. Continue with
[workspace setup](development-workspace.md) to start your first node.
If setup fails, keep the directory for diagnosis. Retry a download in a
new directory using `-Inputs PATH` on Windows or the second argument on
Linux. Follow your organization's PowerShell policy for downloaded scripts.

## Keep or remove the inputs

Keep the packages and public verification files for offline reuse. When
finished, remove only the download directory. Use the [workspace commands](../how-to/developer-commands.md#stop-and-remove-workspaces)
to stop nodes, purge workspaces or remove WSL.

## Download development candidates

Keep approved **Development** inputs separate from release downloads.
Use Python 3.13 and an independent GitHub CLI 2.96.0 or newer with Actions
read access on x86-64 Windows or Linux. Downloading never imports a distro
or starts a node.

Obtain the following from the maintainer over a trusted channel.

- Set `Source` to the reviewed 40-character `development` commit.
- Set `ToolsRun` to the successful Developer tools run number for that commit.
- For guest development set `RuntimeRun` to the successful Native runtime
  run number with `development_test_node=true` for the same commit.
- Set `Policies` to the absolute path of the approved JSON file. Use the same
  two policy objects as packaged qualification. The client-only option needs
  just `developer`. Never derive approval from downloaded artifacts.

Check the approved [policy file](../how-to/developer-commands.md#candidate-selection)
against the reviewed commit and version. In an empty directory outside your
project, run both commands in Bash or PowerShell. Stop if either fails.

```shell
gh run download "$ToolsRun" --repo KirilsTurkins/latent-service-fabric --name "developer-setup-candidate-$Source" --dir starter
gh attestation verify starter/get-lsf-candidate.pyz --bundle starter/attestation.json --repo KirilsTurkins/latent-service-fabric --cert-identity https://github.com/KirilsTurkins/latent-service-fabric/.github/workflows/developer-tools.yml@refs/heads/development --source-ref refs/heads/development --source-digest "$Source" --signer-digest "$Source" --deny-self-hosted-runners
```

### Download transaction candidates

For greeting, word count and shipping, [select `--profile standard`](../component-development/creating-a-capsule.md#use-a-standard-development-candidate).
The default guest profile is `transaction`. A broker archive requires this
profile. For a client-only download omit both profile and language.

For the [counter](../learn/create-a-stateful-capsule.mdx), select your
guest and backend. C# uses `dotnet`. For remote builds choose `ssh`.
On Windows, `devcontainer` includes the Linux frontend for the
[terminal container](../component-development/devcontainer.md#use-a-transaction-candidate).

For the private counter exercise, include `--aggregate-peer` as shown
below. This downloads a pinned Linux broker archive. The
[disposable operator steps](../development/installed-transaction-rpc.md#private-aggregate-stream)
configure the stream later. Omit the option for an operator-managed
stream or Order Draft. A client-only selection cannot include it.

To see the transfer size first, replace `--output` **and its directory**
in any example below with `--plan`. Keep your language, profile and backend.
The starter checks the selected workflow runs and lists the required archives
with their sizes and expiry dates. `bundleBytes` counts those downloads.
Allow extra space for unpacking and the separate files in `extraDownloads`,
such as the broker or the Linux verifier on Windows.

A plan only reads metadata. It creates no input directory and supplies no
installation pin. For the actual download, restore `--output` and the new
directory. The starter rechecks availability before fetching the first
bundle. If a compiler has expired, ask for a new approved selection.

For a Linux frontend, `--include-clients` is optional.

```bash lsf-command=guest
export LSF_INPUTS="$HOME/LSF-transaction"
python3.13 -I starter/get-lsf-candidate.pyz --policies "$Policies" \
  --developer-run "$ToolsRun" --runtime-run "$RuntimeRun" \
  --backend linux --language rust --aggregate-peer --include-clients --output "$LSF_INPUTS"
```

For a Windows frontend, run

```powershell lsf-command=guest
$Inputs = "$HOME/LSF-transaction"
py -3.13 -I starter/get-lsf-candidate.pyz --policies "$Policies" `
    --developer-run "$ToolsRun" --runtime-run "$RuntimeRun" `
    --backend wsl2 --language rust --aggregate-peer --output "$Inputs"
if ($LASTEXITCODE -ne 0) { throw 'Candidate preparation failed.' }
```

For a **Linux client only**, skip the compiler, node, WSL and workspace.

```bash
export LSF_INPUTS="$HOME/LSF-callers"
python3.13 -I starter/get-lsf-candidate.pyz --policies "$Policies" \
  --developer-run "$ToolsRun" --backend client --output "$LSF_INPUTS"
```

The destination must be new. The downloader checks the runs, publisher
identities, signatures, manifests, targets and selected archive digests.
It extracts the frontend and stages the other packages for offline use.
Save the printed `selectionSha256` as `SelectionSha256` separately. Keep the
`helperSha256` for remote setup. Do not recalculate these pins from a changed
input directory. If an artifact expired, obtain a new approved selection.

[Recheck transferred inputs offline](../how-to/verify-candidate.md) before use.
For [releases with a signed starter](../how-to/verify-candidate.md#download-a-release-with-a-signed-toolkit),
use the tag commit.

### Verify the workspace script

For Linux, WSL2 and SSH, the downloader stages the reviewed
[setup script](development-workspace.md) alongside the packages.
Save its printed `workspaceScriptSha256` separately as `WorkspaceScriptSha256`.
In each terminal set the input directory and verify the script before use.
Client-only installs skip this step. [Devcontainers](../component-development/devcontainer.md#use-a-transaction-candidate)
use their own command.

```bash
WorkspaceScript="${LSF_INPUTS:?Set the verified input directory}/setup-lsf-workspace.sh"
[[ $WorkspaceScriptSha256 =~ ^sha256:[0-9a-f]{64}$ ]] &&
  printf '%s  %s\n' "${WorkspaceScriptSha256#sha256:}" "$WorkspaceScript" | sha256sum --check --strict ||
  { echo 'Workspace script verification failed.' >&2; exit 1; }
```

```powershell
$WorkspaceScript = Join-Path $Inputs 'setup-lsf-workspace.ps1'
$ScriptHash = (Get-FileHash -LiteralPath $WorkspaceScript -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
if ($WorkspaceScriptSha256 -cne "sha256:$ScriptHash") { throw 'Workspace script verification failed.' }
```

If your policy requires a signed PowerShell script, follow your organization's
approval process. Leave the execution policy in place.

Continue with [create a stateful capsule](../learn/create-a-stateful-capsule.mdx)
or [install a transaction client](../learn/install-a-transaction-client.mdx).
