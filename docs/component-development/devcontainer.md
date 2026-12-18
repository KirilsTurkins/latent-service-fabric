# Optional terminal devcontainer

Use a container for the developer frontend while editing the project on Windows.
The node and guest compilers stay in the explicitly selected Linux workspace.
This path uses the same `latent-dev` commands as Windows/WSL2 and direct Linux;
Docker and an editor extension are not prerequisites for either of those paths.

The exercised environment is Windows x86-64, Docker Desktop 4.86.0 with its
Linux engine 29.7.2, and Dev Container CLI 0.89.0 invoked from a terminal.
The retained [source observation](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/development/devcontainer-source-observation.json)
covers packaged frontend startup and three real node starts over SSH, including
authenticated readiness, retained identity, interruption and confirmed shutdown.
Wrong host keys and helper digests were rejected before helper execution.
The later [authenticated packaged run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36182234076)
also passed on a clean hosted Ubuntu client with Dev Container CLI 0.89.0 and a
separate explicit SSH peer. It executed build, node tests, watch, lost-response
recovery, isolated workspaces, retained restart and owned cleanup. This optional
container path remains separate from the Windows newcomer walkthrough and final
aggregate qualification.

## Prepare reviewed inputs

Choose an already installed container toolchain. This command does not install
Docker, enable virtualization, build an image or start a container. Obtain and
authenticate the selected `linux-x86_64` frontend bundle through
[`dev acquire`](../development/windows-developer-workflow.md#implemented-controller-contracts)
using the independently approved publisher policy, trusted roots and pinned
verifier. Keep the bundle ID returned by that command. A Windows bundle cannot
substitute for a Linux bundle.

From PowerShell, set `$Frontend` to the installed Windows `latent-dev.exe`,
`$State` to its private state directory, `$Project` to the existing capsule
project, and `$Bundle` to that authenticated Linux bundle ID. Paths may contain
spaces or Unicode characters.

```powershell
& $Frontend --state-root $State dev devcontainer --project $Project `
  --bundle $Bundle --consent-files
```

Review the new `.devcontainer` directory. Existing container configuration is
preserved and requires a manual merge. The generator verifies the cache before
copying and hashes each copied file again. An interrupted or changed copy has
an incomplete ownership record and no runnable configuration. These local files
are Git-ignored: each developer generates their own bundle and volume identity.
They are excluded from guest source snapshots and build recipes.

The Dockerfile pins its Ubuntu base and certificate bootstrap images by digest,
uses the reviewed Ubuntu package snapshot, and pins Git, OpenSSH and certificate
package versions. It verifies every redistributed frontend, helper, inventory
and license file during the image build. The image contains the frontend's
embedded Python; it does not need a separately installed Python interpreter.

Building needs the selected OCI images and signed Ubuntu snapshot packages.
For offline use, build and retain the image in the controlled environment first;
an absent input fails instead of downloading a replacement version. Guest tool
bundles and runtime inputs remain separate authenticated selections. A later
SSH connection still requires connectivity to the chosen Linux host.

## Start deliberately from the terminal

Provision Node.js and the reviewed Dev Container CLI separately. The executed
CLI archive was `@devcontainers/cli` 0.89.0 from the
[official npm registry](https://registry.npmjs.org/@devcontainers/cli/-/cli-0.89.0.tgz),
with this SHA-512 value in Base64:

```text
LzaoOGKQ/Zql6PsiZ4hVIYVZagzWkD65aG/1ou5/Kly5Y1PtjLg1yn7qu+LZCzVoAl6DZZ/pbz8qOO4RLNlqMg==
```

Verify that archive against the reviewed value before extracting it. Set
`$DevContainerCli` to its extracted `package/devcontainer.js` and `$CliState` to
a dedicated CLI state directory outside the project. Then build and start:

```powershell
$Started = & node $DevContainerCli up --workspace-folder $Project `
  --mount-workspace-git-root false --skip-post-create `
  --user-data-folder $CliState | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $Started.outcome -ne 'success') {
  throw 'Devcontainer startup failed; inspect its retained output.'
}
$Container = $Started.containerId
& node $DevContainerCli exec --container-id $Container `
  --workspace-folder $Project --user-data-folder $CliState `
  /opt/latent-dev/bin/latent-dev dev doctor
```

The container runs as UID/GID 10001 with dropped Linux capabilities, no new
privileges and finite memory, CPU and process limits. Its only mounts are this
project at `/workspaces/project` and its generated private home volume at
`/home/latent-dev`. There is no host Docker socket, host home/root mount,
automatic task, environment probe or forwarded port. Keep the editor on the host
and run the printed CLI commands in its terminal.

This declared path does not attach VS Code's Dev Containers extension. That
extension has its own
[Git credential and SSH-agent sharing behavior](https://code.visualstudio.com/remote/advancedcontainers/sharing-git-credentials),
which is outside the terminal CLI observation. The generated environment disables
ambient SSH-agent and global Git configuration use; it contains no credentials.

## Connect to the chosen Linux node

`127.0.0.1` inside the devcontainer is the devcontainer itself. The Linux node's
management listener stays on that Linux host's loopback. The explicit SSH
backend runs the verified helper on that host; it does not expose or forward the
management listener. Select a hostname reachable from the container and verify
its SSH host key through a separate trusted channel.

Provision a dedicated SSH key and known-hosts file inside the private container
home. Install only its public key in the selected Linux user's authorized keys.
Keep that user's runtime, build tools, outputs, tokens and node state in the
private Linux workspace. Do not put these files in the project mount.

The backend document has the same
[explicit SSH fields](../development/windows-developer-workflow.md#project-transfer-and-test-boundaries)
as the ordinary frontend. Its `identityFile` and `knownHosts` paths are inside
the container; `ssh` is `/usr/bin/ssh`. Select the exact helper digest installed
on the Linux host. With that document at `/home/latent-dev/ssh-backend.json`:

```powershell
& node $DevContainerCli exec --container-id $Container `
  --workspace-folder $Project --user-data-folder $CliState `
  /opt/latent-dev/bin/latent-dev dev connect --workspace my-project `
  --backend-config /home/latent-dev/ssh-backend.json
& node $DevContainerCli exec --container-id $Container `
  --workspace-folder $Project --user-data-folder $CliState `
  /opt/latent-dev/bin/latent-dev dev up --workspace my-project
```

`up` stays in the foreground. In another terminal, use the same CLI prefix for
`dev status`, `dev logs`, `dev build`, `dev test --environment node` and
`dev down`, with the explicit workspace. Project arguments inside the container
use `/workspaces/project`. Recipe trust, six-language tool installation,
source synchronization, watch and uncertain-operation recovery use the existing
controller; the container introduces no second build or node lifecycle.

## Use a transaction candidate

This is the optional container frontend for the
[stateful walkthrough](../learn/create-a-stateful-capsule.mdx).
[Check the SSH account's storage](../development/installed-transaction-rpc.md#check-the-linux-workspace-filesystem)
before setup. The container's home volume holds the frontend. The remote
node needs a separate private home on local ext4.
Download the [Development candidate](../start/developer-setup.md#download-development-candidates)
on Windows with `--backend devcontainer`, `--aggregate-peer` and the selected
guest language. Keep `$SelectionSha256` from the verified downloader.
If you restored the Windows inputs, [verify the copy](../how-to/verify-candidate.md)
before launching the frontend. Use a new project parent.
Before following **Prepare reviewed inputs** above, select the Linux
frontend as follows. Keep this PowerShell terminal open.

```powershell
$Inputs = "$HOME/LSF-transaction"
$Receipt = Join-Path $Inputs 'candidate.json'
$Digest = (Get-FileHash -LiteralPath $Receipt -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
if ($SelectionSha256 -cne "sha256:$Digest") { throw 'Different candidate selection.' }
$Selected = Get-Content -Raw -LiteralPath $Receipt -ErrorAction Stop | ConvertFrom-Json
$Language = $Selected.language
if ($Selected.backend -cne 'devcontainer' -or $Language -cnotin @('c','go','java','dotnet','rust','typescript')) {
    throw 'Select the devcontainer and a guest compiler.'
}
$Frontend = "$Inputs/frontend/bin/latent-dev.exe"
$State = "$env:LOCALAPPDATA/LatentDev-container"
$Project = "$HOME/Projects/Container example"
$Verifier = (Get-Command gh.exe -CommandType Application).Source
$Pin = 'sha256:' + (Get-FileHash -LiteralPath $Verifier -Algorithm SHA256).Hash.ToLowerInvariant()
$Version = (Get-Content -Raw -LiteralPath "$Inputs/developer-policy.json" | ConvertFrom-Json).version
$Linux = & $Frontend --state-root $State dev acquire --bundle-directory "$Inputs/linux" `
    --publisher-policy "$Inputs/developer-policy.json" --trusted-root "$Inputs/trusted_root.jsonl" `
    --verifier $Verifier --verifier-sha256 $Pin --version $Version --target linux-x86_64 --allow-candidate
if ($LASTEXITCODE -ne 0) { throw 'Linux frontend verification failed.' }
$Bundle = ($Linux | ConvertFrom-Json).result.bundle
New-Item -ItemType Directory -Path $Project -ErrorAction Stop | Out-Null
```

Generate, review and start the container as described above. Prepare its
private SSH identity and `/home/latent-dev/ssh-backend.json`. Skip the
separate `dev connect` and `dev up` example. The node stays on the SSH
peer. Check the full ID of the new container before transferring inputs.
Use **PowerShell 7.4 or newer** for the binary pipe. Review the listed
files and the selected directories first. Keep signing keys, tokens and
SSH material out of this transfer.

```powershell
if ($Container -notmatch '^[0-9a-f]{64}$') { throw 'Select the new container by full ID.' }
docker exec $Container mkdir -m 700 /home/latent-dev/inputs
if ($LASTEXITCODE -ne 0) { throw 'Choose a new private input directory.' }
tar -C $Inputs -cf - native "$Language-transaction" candidate.json developer-policy.json native-policy.json `
    gh-linux trusted_root.jsonl nats-server-v2.14.6-linux-amd64.tar.gz | docker exec -i $Container `
    tar --no-same-owner --no-same-permissions -C /home/latent-dev/inputs -xf -
if ($LASTEXITCODE -ne 0) { throw 'Incomplete candidate transfer.' }
docker exec $Container chmod 700 /home/latent-dev/inputs/gh-linux
if ($LASTEXITCODE -ne 0) { throw 'Verifier unavailable.' }
```

Define this shortcut in both terminals with the same `$Container` ID.
It always selects the packaged frontend and the same private state root.
The container needs no GitHub login or host Python interpreter.

```powershell
function dev {
    docker exec $Container /opt/latent-dev/bin/latent-dev --state-root /home/latent-dev/state dev @args
    if ($LASTEXITCODE -ne 0) { throw 'Inspect the original workspace operation.' }
}
```

Run setup once in the first terminal. The project is a child of the
mounted directory. Its `app` folder will be visible in the host editor.

```powershell
$Inputs = '/home/latent-dev/inputs'
$Workspace = 'test-stateful'
$Project = '/workspaces/project/counter'
$Setup = (dev setup-transaction --inputs $Inputs --workspace $Workspace --language $Language `
    --port 18083 --ssh-backend /home/latent-dev/ssh-backend.json `
    --selection-sha256 $SelectionSha256 --consent-install | ConvertFrom-Json).result
$Bundle = $Setup.bundle
$TransactionTools = $Setup.transactionTools
$TransactionTemplate = $Setup.transactionTemplate
$OrderDraftTemplate = $Setup.orderDraftTemplate
```

If you close the terminal after installation, restore the shortcut, the
original `$Container` and `$SelectionSha256`. Read `$Language` from the checked
receipt again. Repeat only the setup block with `--reopen` in place of `--consent-install`.
This checks the same SSH workspace and returns its installed values.
For `setup-pending`, [resume the original installation](../development/windows-developer-workflow.md#resume-candidate-setup).

Continue with [prepare a private event stream](../learn/create-a-stateful-capsule.mdx#prepare-a-private-event-stream).
The operator configures the fixture on the Linux peer. Its public profile
is exported to the container inputs directory.
Keep using the container shortcut for startup, watch, status, recovery and
cleanup. The remote operator configures the disposable node.

## Stop and retain state

Run `dev down --workspace my-project` through the same CLI prefix and check its
`stopped`, `reaped` and `cleanShutdown` result. The foreground command should
also exit. Inspect `dev status` or recover the original operation if transport
was lost; closing a terminal or stopping the container does not establish that
the remote node stopped.

After confirmed node cleanup, `docker stop $Container` stops that exact
container. The generated home volume retains frontend state and explicit SSH
credentials across container restarts. Node data and compiler caches stay on
the Linux host. Removing a container or its home volume does not purge the
remote workspace. Follow the core workflow's separate, explicitly confirmed
purge operation before deliberately removing any retained state.
