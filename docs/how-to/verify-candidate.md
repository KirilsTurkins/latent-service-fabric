# Recheck a transferred candidate

Do this **before launching the copied frontend** after moving the inputs
or recovering them from storage. Use the same frontend platform as the
original download. Keep a private local directory, preserve executable
permissions and stop writes to the copy during verification.

Use the verified starter from the [release](../start/developer-setup.md#download-your-toolkit)
or [Development run](../start/developer-setup.md#download-development-candidates)
that supplied the inputs. Keep the approved `Policies` file and the
`SelectionSha256` you saved separately. Run it outside the copied directory
with a separately installed GitHub CLI. You can disconnect from the network.

In Bash, set `LSF_INPUTS` to the new location and run

```bash
Verifier=$(type -P gh) || exit 1
python3.13 -I -B starter/get-lsf-candidate.pyz verify \
  --policies "$Policies" --inputs "$LSF_INPUTS" \
  --selection-sha256 "$SelectionSha256" --verifier "$Verifier" || exit 1
```

In PowerShell, set `Inputs` to the new location and run

```powershell
$Verifier = (Get-Command gh.exe -CommandType Application -ErrorAction Stop).Source
py -3.13 -I -B starter/get-lsf-candidate.pyz verify `
    --policies "$Policies" --inputs "$Inputs" `
    --selection-sha256 $SelectionSha256 --verifier $Verifier
if ($LASTEXITCODE -ne 0) { throw 'Copied candidate failed verification.' }
```

Expect `verifiedOffline` to be true and the original selection digest.
The check authenticates the signed inventories using the downloader's
trusted roots. It checks every selected archive, the extracted frontend
and helper, the Linux verifier, and any selected setup script or broker.
It rejects extra files under `frontend`. Keep your project outside it.
No node or compiler is installed. The initial download checks availability
online and authenticates either the original runs or the release selection.

If verification fails, stop. Check that the selected platform and
policies match. Copy the original inputs again into a fresh private
directory, preserving permissions, or obtain a new approved download.
Never replace the pin with a digest calculated from the failed copy.

Continue with [workspace setup](../start/development-workspace.md) or
[install a transaction client](../learn/install-a-transaction-client.mdx).

## Download a release with a signed toolkit

Use this route only when a release includes the verified starter and all
18 development bundles. **Alpha.5 does not include that selection.** For
current development builds, use [workflow artifacts](../start/developer-setup.md#download-development-candidates).

If you ran the [release starter check](../start/developer-setup.md#download-your-toolkit),
keep the same `ReleaseCommit` and set `Policies` to the absolute path of
`starter/approved-policies.json`. Skip to [select the products](#select-the-products).

### Verify the starter manually

Obtain the release tag `Version`, its exact commit `ReleaseCommit`, the
qualified developer commit `Source` and the matching [approved policies](#candidate-selection)
independently. The release commit authenticates the selection. The developer
commit authenticates the original candidate tools. They can differ.

Use GitHub CLI 2.96 or newer and Python 3.13 on x86-64 Linux or Windows.
Set `Policies` to the absolute policy file path. In a new private directory,
create an empty `starter` subdirectory. Run these commands in Bash or
PowerShell. Stop on any failure, especially a failed signature check.

```shell
gh release download "$Version" --repo KirilsTurkins/latent-service-fabric --pattern dev-setup-get-lsf-candidate.pyz --output starter/get-lsf-candidate.pyz
gh release download "$Version" --repo KirilsTurkins/latent-service-fabric --pattern dev-setup-attestation.json --output starter/attestation.json
gh attestation verify starter/get-lsf-candidate.pyz --bundle starter/attestation.json --repo KirilsTurkins/latent-service-fabric --cert-identity https://github.com/KirilsTurkins/latent-service-fabric/.github/workflows/developer-tools.yml@refs/heads/development --source-ref refs/heads/development --source-digest "$Source" --signer-digest "$Source" --deny-self-hosted-runners
```

### Select the products

Choose the guest language and backend for a transaction workspace.
The examples include a disposable broker for effect delivery. Choose
a new input directory outside the project.

With the **Linux frontend**, run

```bash lsf-command=guest
export LSF_INPUTS="$HOME/LSF-transaction"
python3.13 -I -B starter/get-lsf-candidate.pyz \
  --release-commit "$ReleaseCommit" --policies "$Policies" \
  --backend linux --language rust --profile transaction \
  --aggregate-peer --output "$LSF_INPUTS" || exit 1
```

With the **Windows frontend**, run

```powershell lsf-command=guest
$Inputs = "$HOME/LSF-transaction"
py -3.13 -I -B starter/get-lsf-candidate.pyz `
    --release-commit "$ReleaseCommit" --policies "$Policies" `
    --backend wsl2 --language rust --profile transaction `
    --aggregate-peer --output "$Inputs"
if ($LASTEXITCODE -ne 0) { throw 'Toolkit preparation failed.' }
```

To inspect the size first, replace `--output` and the directory with
`--plan` in the matching command. The starter retrieves the signed selection
and its signature, checks the release identity and lists the selected
asset sizes. `bundleBytes` excludes the selection, its signature and the
separate downloads in `extraDownloads`. The bundles themselves remain
unverified until you run the download with `--output`.

Use the same language, backend and client options as the
[development download](../start/developer-setup.md#download-transaction-candidates).
Omit both run flags. For Linux clients alone, use `--backend client` without
a language, profile or peer. From the directory containing `starter` run

```bash
export LSF_INPUTS="$HOME/LSF-callers"
python3.13 -I -B starter/get-lsf-candidate.pyz \
  --release-commit "$ReleaseCommit" --policies "$Policies" \
  --backend client --output "$LSF_INPUTS" || exit 1
```

The downloader authenticates the tagged
selection and checks the starter before fetching the selected bundles.
It verifies the original candidate signatures and prints the release
commit and original run IDs. Save the following values outside the input
directory before closing the terminal.

| Printed value | What to keep it for |
| --- | --- |
| `developerSelectionSha256` | Compare the full publisher selection with the release notes |
| `selectionSha256` | Set `SelectionSha256` for offline checks and installation of your selected products |
| `workspaceScriptSha256` | For Linux, WSL2 or SSH guest setup, set `WorkspaceScriptSha256` and [verify the script](../start/developer-setup.md#verify-the-workspace-script) |
| `helperSha256` | For a remote workspace, pin the [SSH helper](install-lsf.md#configure-an-ssh-backend) |

The test node is for disposable development. Continue with the
[stateful workspace](../learn/create-a-stateful-capsule.mdx#2-prepare-a-workspace-outside-the-repository)
or [install a client](../learn/install-a-transaction-client.mdx#get-the-client-bundle).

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
for `dev setup-transaction`. Use a fresh `test-` name. Recheck copied
inputs and [verify the setup script](../start/developer-setup.md#verify-the-workspace-script).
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
