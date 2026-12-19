# Get the developer tools

For a small project, [install the launcher and run a capsule](application-development.md).
Use this guide when you need the underlying `latent-dev` controller,
explicit workspace setup or a separately authenticated offline selection.

For **0.1.0-beta.1**, use the [signed release](#download-your-toolkit) or
[approved Development candidates](#download-development-candidates).
Keep the toolkit, test node and compiler from the same selection.
Choose the versioned guide for a different release.

| Goal | Selection | Next step |
| --- | --- | --- |
| Greeting, word count or shipping | `standard` and one language | [Set up a workspace](development-workspace.md) |
| State, queries and durable effects | `transaction` and one language | [Create a stateful capsule](../learn/create-a-stateful-capsule.mdx) |
| Call an installed node from Linux | `client` backend, no compiler | [Install a transaction client](../learn/install-a-transaction-client.mdx) |
| Run a persistent server | Separate native archive | [Install the native runtime](../installation.md) |

Use Python 3.13 and an independently installed GitHub CLI 2.96.0 or newer.
Sign in if prompted. Both frontends require x86-64. Builds and node execution
take place on Linux. Downloading starts no service and imports no WSL image.

### If you use Windows

Use PowerShell with WSL2 for local work, or an approved
[SSH backend](../how-to/developer-commands.md#configure-an-ssh-backend).
[Portable Windows tests](../component-development/portable-tests.md) can run
a prebuilt stateless component. They cannot exercise transaction storage.

### If you use Linux

Use Ubuntu 24.04 with the [helper prerequisites](development-workspace.md#if-you-use-linux).
An [optional devcontainer](../component-development/devcontainer.md)
keeps its own project and setup instructions.

## Download your toolkit

For a release, obtain the full 40-character tag commit as `ReleaseCommit`
from a trusted maintainer. Check it against the release notes. The script
reads the approved selection at that commit and checks the starter against
both its recorded hash and the original developer workflow identity.
It never executes downloaded code. Use a new private working directory
outside your project. Save **get-lsf-tools.py** there and review it first.

<!-- lsf-download: get-lsf-tools.py -->

```python
import hashlib, json, os, re, subprocess, sys
from pathlib import Path

repo = 'KirilsTurkins/latent-service-fabric'
version = '0.1.0-beta.1'
if len(sys.argv) != 2 or not re.fullmatch('[a-f0-9]{40}', sys.argv[1]):
    raise SystemExit('Supply the approved release commit.')
commit = sys.argv[1]
os.umask(0o077)
root = Path('starter')
root.mkdir(mode=0o700)

def gh(*args):
    return subprocess.check_output(['gh', *args], timeout=300)

review = gh('api', '--hostname', 'github.com', '-H', 'Accept: application/vnd.github.raw+json',
            f'repos/{repo}/contents/packaging/dev/release-selection.json?ref={commit}')
selection = json.loads(review)
source = selection['sourceCommit']
if (selection['version'] != version or selection['purpose'] != 'controlled-development-toolkit'
        or not re.fullmatch('[a-f0-9]{40}', source)):
    raise SystemExit('Wrong toolkit selection.')
policies = selection['policies']
for key in ('developer', 'runtime'):
    policy = policies[key]
    if (policy['sourceCommit'] != source or policy['sourceRef'] != 'refs/heads/development'
            or policy['version'] != version):
        raise SystemExit('Mismatched policy.')
records = {item['name']: item for item in selection['bundles']['setup']['files']}
for name in ('get-lsf-candidate.pyz', 'attestation.json'):
    entry = records[name]
    dest = root/name
    gh('release', 'download', version, '--repo', repo,
       '--pattern', 'dev-setup-' + name, '--output', str(dest))
    if dest.stat().st_size != entry['size'] or hashlib.sha256(dest.read_bytes()).hexdigest() != entry['sha256']:
        raise SystemExit('Starter digest mismatch.')
gh('attestation', 'verify', str(root/'get-lsf-candidate.pyz'), '--repo', repo,
   '--bundle', str(root/'attestation.json'), '--deny-self-hosted-runners',
   '--cert-identity', f'https://github.com/{repo}/.github/workflows/developer-tools.yml@refs/heads/development',
   '--source-ref', 'refs/heads/development', '--source-digest', source, '--signer-digest', source)
with (root/'approved-policies.json').open('x', encoding='utf-8') as stream:
    json.dump(policies, stream)
print('Verified starter for', version, 'from', source)
print('Reviewed selection:', 'sha256:' + hashlib.sha256(review).hexdigest())
```

Choose `rust`, `c`, `typescript`, `go`, `java` or `dotnet` (C#).
Set `ReleaseCommit` first. Stop on any error. The second command uses the
verified starter to authenticate the release selection and original packages.
For the counter, use the [transaction download options](../how-to/verify-candidate.md#download-a-release-with-a-signed-toolkit)
after verifying the starter and setting `Policies`. Skip the standard download in that case.

**Windows with WSL2**

```powershell
py -3.13 -I -B get-lsf-tools.py $ReleaseCommit
if ($LASTEXITCODE -ne 0) { throw 'Starter verification failed.' }
$Policies = (Resolve-Path -LiteralPath 'starter/approved-policies.json').Path
$Inputs = "$HOME/LSF-standard"
py -3.13 -I -B starter/get-lsf-candidate.pyz --policies "$Policies" `
    --release-commit "$ReleaseCommit" --backend wsl2 --language rust `
    --profile standard --output "$Inputs"
if ($LASTEXITCODE -ne 0) { throw 'Toolkit preparation failed.' }
```

**Linux**

```bash
python3.13 -I -B get-lsf-tools.py "$ReleaseCommit" || exit 1
Policies="$PWD/starter/approved-policies.json"
export LSF_INPUTS="$HOME/LSF-standard"
python3.13 -I -B starter/get-lsf-candidate.pyz --policies "$Policies" \
  --release-commit "$ReleaseCommit" --backend linux --language rust \
  --profile standard --output "$LSF_INPUTS" || exit 1
```

## Check the result

Compare the printed `developerSelectionSha256` with the reviewed selection.
Keep the smaller install selection digest `selectionSha256` as
`SelectionSha256` and `workspaceScriptSha256` as `WorkspaceScriptSha256`
somewhere separate from the downloaded directory. You need them again.
[Verify the script](#verify-the-workspace-script), then
[set up your workspace](development-workspace.md). When a check fails, keep
the failed files for diagnosis and retry in an empty private directory.

## Keep or remove the inputs

Keep the packages and public verification files for [offline reuse](../how-to/verify-candidate.md).
Remove only the download directory when finished. Use the
[workspace commands](../how-to/developer-commands.md#stop-and-remove-workspaces)
to stop nodes, purge workspaces or remove WSL.

## Download development candidates

Keep Development inputs separate. On x86-64 Windows or Linux, use Python 3.13
and an independent GitHub CLI 2.96.0 or newer with Actions read access.

Obtain these values from a maintainer over a trusted channel.

- `Source` is the reviewed 40-character `development` commit.
- `ToolsRun` is its successful Developer tools run ID.
- Guests also need `RuntimeRun`, its successful Native runtime run ID
  with `development_test_node=true`.
- `Policies` is the absolute path to the approved
  [policy file](../how-to/developer-commands.md#candidate-selection).
  Check both policies against the reviewed commit and version.
  Client-only downloads need just `developer`. Never infer approval from artifacts.

In an empty directory outside your project, run both commands in Bash or
PowerShell. Stop if either fails.

```shell
gh run download "$ToolsRun" --repo KirilsTurkins/latent-service-fabric --name "developer-setup-candidate-$Source" --dir starter
gh attestation verify starter/get-lsf-candidate.pyz --bundle starter/attestation.json --repo KirilsTurkins/latent-service-fabric --cert-identity https://github.com/KirilsTurkins/latent-service-fabric/.github/workflows/developer-tools.yml@refs/heads/development --source-ref refs/heads/development --source-digest "$Source" --signer-digest "$Source" --deny-self-hosted-runners
```

### Install the candidate launcher

For the compact workflow, use both policies and both run IDs. Choose a fresh
user-owned Python 3.13 environment on PATH. The authenticated starter
checks the selected pair and the original signed setup artifact before
writing a local wheel and a hash-pinned requirement. No compiler or test
node is downloaded during this step.

```shell
python -I -B starter/get-lsf-candidate.pyz launcher --policies "$Policies" --developer-run "$ToolsRun" --runtime-run "$RuntimeRun" --output candidate
cd candidate
python -I -m pip install --no-deps --no-index --only-binary=:all: --require-hashes -r install.txt
lsf version
```

Check the candidate channel, source and run IDs. Open a new terminal with
the same environment on PATH and follow [Make your first call](application-development.md#make-your-first-call)
in a clean directory. Approval covers this candidate only. An expired
artifact requires another reviewed selection. Use the published launcher
in a separate environment for release projects.

### Download transaction candidates

Use [`--profile standard`](../component-development/creating-a-capsule.md#use-a-standard-development-candidate)
for greeting, word count and shipping. For the
[counter](../learn/create-a-stateful-capsule.mdx), keep the default
`transaction` profile and choose a guest and backend. Use `dotnet` for C#
and `ssh` for remote builds. On Windows, `devcontainer` includes the
[Linux frontend](../component-development/devcontainer.md#use-a-transaction-candidate).

Only the private counter exercise needs `--aggregate-peer`. It downloads the
pinned Linux broker for [stream setup](../development/installed-transaction-rpc.md#private-aggregate-stream).
Omit it for an operator-managed stream, Order Draft or a client-only download.
Clients alone need neither profile nor language.

**Preview the download** by replacing `--output` and its directory with
`--plan`. The starter checks run metadata and lists archive sizes and expiry
dates without creating files or installation pins. Allow space for
`bundleBytes`, `extraDownloads` and unpacking. Restore `--output` and its
directory to recheck availability and download.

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

Continue with [a standard workspace](development-workspace.md),
[create a stateful capsule](../learn/create-a-stateful-capsule.mdx)
or [install a transaction client](../learn/install-a-transaction-client.mdx).
