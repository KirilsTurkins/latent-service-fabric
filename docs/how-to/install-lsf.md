# Install the LSF command

Install the launcher once. It downloads tools for the role you choose.
The [first application guide](../start/application-development.md) walks
through the host requirements, download decisions and first reply.
For an earlier release use its versioned documentation.

## Pick the host and role

| Goal | Use | Requirements beyond the launcher |
| --- | --- | --- |
| Run a capsule locally on Windows x86-64 | `lsf new hello --lang c` followed by `lsf run` inside `hello` | WSL2 available for a managed Linux distribution |
| Run directly on Linux x86-64 | The same commands | An ordinary account, supported kernel, private storage and the Linux helper interpreter at `/usr/local/bin/python3.13` |
| Use a provisioned Linux host | `lsf restore --backend ssh --ssh-backend PATH` | [Pinned SSH connection](#configure-an-ssh-backend) and provisioned helper. Keep selecting the same backend. |
| Use a development container | Inside the [Linux container](../component-development/devcontainer.md), use `lsf restore --backend devcontainer --ssh-backend PATH` | Explicit container provisioning and SSH host identity |
| Call an installed service from Linux | `lsf client new orders --lang go` | An operator profile, an application credential and the native tools for the chosen SDK |
| Try a standalone Linux server | `lsf server evaluate` | A released native archive and a free loopback port |
| Run a persistent service | Review `lsf server plan --system` first | Linux with systemd, a separate administrator installation and operator-owned admission policy |

## Install once

Use an independently installed Python 3.13 with pip, a user-owned virtual
environment on PATH and GitHub CLI 2.96 or later. Check your GitHub login
before downloading. Use `Get-Command lsf -All` in PowerShell or `type -a lsf`
in Bash to spot a conflicting command. Choose a new environment if another
product owns that name.

For [0.1.0-beta.1](https://github.com/KirilsTurkins/latent-service-fabric/releases/tag/0.1.0-beta.1),
review [the pinned requirements](https://github.com/KirilsTurkins/latent-service-fabric/blob/0.1.0-beta.1/packaging/dev/lsf-requirements.txt)
before installing.

```sh
python -I -m pip install --no-deps -r https://raw.githubusercontent.com/KirilsTurkins/latent-service-fabric/0.1.0-beta.1/packaging/dev/lsf-requirements.txt
```

The trust anchor for this action is the protected repository and its TLS
origin, independent of the release asset host. The reviewed file selects
one exact binary wheel, disables indexes and uses
[pip hash checking](https://pip.pypa.io/en/stable/topics/secure-installs/).
An organization can distribute that file separately under its own trust
policy. A mirror must supply the same bytes. Never accept a replacement
checksum from the mirror.

Open a fresh terminal in the same environment. Run `lsf version` and
`lsf doctor`. If the shell still finds another command, use the absolute
Python executable from this environment with
`-I -m latent_service_fabric version`. No shell profile edits are needed.
Keep the previous environment for cold restores of earlier releases.
Installing another reviewed requirements file in the same environment
replaces the launcher. It can select an earlier installed compact release
from an exact local receipt. See [Update a project](toolkit-maintenance.md). `python -I -m pip uninstall latent-service-fabric`
removes the command. It leaves local projects, state and servers alone.

For a separate Development trial, use the [verified candidate installer](../start/developer-setup.md#download-development-candidates)
with an explicitly approved pair of runs and a fresh Python environment.

## Prepare only what you use

Run `lsf restore --lang c --plan` to see the selected packages without a
download. In a checkout, omit `--lang` and use the committed lock.
`lsf new` and `lsf restore` ask before contacting GitHub. The installed
launcher checks the release tag commit, release workflow attestation,
selected development commit, original workflow runs, per-role manifests,
sizes, hashes, executable inventory and host targets. The installed command
carries its own verification roots. A development candidate needs a
separately approved candidate launcher and exact run identities. It cannot
install a released server.

### First project downloads

These are the approximate package downloads for `lsf new hello` with an
empty cache on **0.1.0-beta.1**, after installing the launcher. Each column
includes the selected compiler, host tools and disposable test node.
The Windows column includes the managed WSL2 image. Windows also downloads
a pinned Linux copy of GitHub CLI so the guest can check signatures. Allow
another 14 MiB for that archive and 39 MiB for the extracted verifier.

| `--lang` | Linux | Windows with WSL2 |
| --- | ---: | ---: |
| `rust` | 685 MiB | 735 MiB |
| `c` | 160 MiB | 211 MiB |
| `typescript` | 297 MiB | 348 MiB |
| `go` | 172 MiB | 223 MiB |
| `java` | 639 MiB | 690 MiB |
| `dotnet` | 912 MiB | 962 MiB |

Allow extra space for verification, unpacking and the build. A compatible
second project reuses the installed SDK. For a stateful service, a site or
a remote host, run the matching command with `--plan`. Each can select
different packages.

### Windows reports that a filename is too long

Use the default local application data directory when possible. A deeply
nested tools directory can prevent Windows from loading the packaged
frontend. For a new installation with a long profile path, choose a short
private directory outside the project. Pass the same `--state-root PATH`
to `lsf new`, `lsf run` and subsequent project and cache commands. A
different directory selects separate installed tools and workspace state.

### Resume a download or move to another machine

Retry a failed download to reuse verified complete files. Run
`lsf cache list` to see local shared storage and project pins. Review
`lsf cache prune` first. `lsf cache prune --apply` discards interrupted
transfers and unused, locally recoverable SDK expansions. See
[Toolkit maintenance](toolkit-maintenance.md) for offline pins and repair.
No routine operation replaces a project lock. If the
publisher withdraws a version, stop using it and install a newly reviewed
one. Offline mode cannot learn of new revocations.

For a disconnected machine of the same host class, install the same
verified wheel. From the donor checkout run `lsf offline pack --output PATH`
with a new destination outside the checkout. Transfer that folder and the
tracked checkout separately. From the new checkout run these commands.

```sh
lsf offline inspect --from PATH
lsf offline verify --from PATH
lsf restore --from PATH --offline
lsf run --offline
```

Inspection checks shape. Verification authenticates all selected files
against the recipient's trust roots. Restoration makes a private copy.
No copied registry login, node account, connection profile or execution
permission is accepted. For the Linux client distribution, use
`--backend client` on both sides. A native package manager may still need
its own approved offline dependencies.

### Reopen after restarting WSL

Open the same checkout and run `lsf status` and `lsf run`. On filesystems
with persistent directory handles, LSF can recognize the original storage
when Linux assigns a different device number. It checks the filesystem,
directory generation, inode and owner before reuse or removal. Older
installations and filesystems without those handles require an exact
device match. If LSF reports a changed installation root, keep the data
and check the original distribution and storage mount. Never edit the
installation receipt to bypass the check.

### When a loopback port is busy

If `lsf run` reports `loopback-port-in-use`, check `lsf status` in the
original checkout. Wait for the port to become free and repeat the command.
If you own the other workspace, you can run `lsf stop` there. Keep the
original workspace and its data. A new node must report its identity and
bound address before LSF sends a readiness request. The same check applies
to `lsf server evaluate` and `lsf server serve` on Linux.

## Connect a standalone application

Choose `rust`, `c`, `typescript` (Node), `go`, `java` or `dotnet`. The sample
uses Order Draft and its query, create and lookup operations. Windows users
need a separate Linux environment for these clients. The application owns
the example and `lsf-client.lock`. Native SDK sources, libraries, build
metadata and compiler output stay outside the checkout.

In an existing Go repository, preview `lsf client add --lang go`, then
repeat with `--apply` to add a separate `lsf-client` directory. Your existing
build files stay intact. For a new standalone project, run the following.

```sh
lsf client new orders --lang go
cd orders
lsf client inspect
lsf client build
```

Ask the Order Draft operator for a connection file, a verified native
release manifest and a private application credential. Keep all three
outside the checkout. For this example they are in `$HOME/orders-access`.
Use a separately authenticated tunnel for a remote service. The application
connects to IPv4 loopback. Verify the tunnel independently of the manifest.

```sh
lsf client connect --connection-file "$HOME/orders-access/service.toml" --runtime-manifest "$HOME/orders-access/release.json"
lsf client connect --connection-file "$HOME/orders-access/service.toml" --runtime-manifest "$HOME/orders-access/release.json" --apply
TOKEN_FILE="$HOME/orders-access/application.token"
lsf client check --credential "$TOKEN_FILE"
```

The operator supplies `format = 1`, the fully qualified `service`,
`contract`, `endpoint`, decimal string `incarnation`, `publication` and
the `runtime` digest of the manifest in that file. Credentials and management
settings are refused there. Individual connection arguments remain available
through `lsf client connect --help`. Use a separate `--connection NAME`
for another service.

Use a private token file outside the repository. The check makes one
read-only query. It reports transport, authorization, compatibility, target
and application failures separately. A missing draft can produce an
application error. On a disposable empty namespace, a deliberate creation
uses `lsf client run --key example-one --units 3 --credential "$TOKEN_FILE"`.
After a lost reply run
`lsf client lookup --key example-one --credential "$TOKEN_FILE"` in a new
process. Do not send a second edit. Use `lsf client check` again with the
credential for a fresh view. `lsf client disconnect --apply` removes the
local connection and keeps original command identities available for
recovery. Use `lsf client remove` in the generated directory to preview
removal. Adding `--apply` removes only unchanged files created by this
installation. Other project files and recovery records remain.

Use `lsf client build --offline` once the chosen native compiler and its
locked dependencies are available. An offline client bundle transfers the
verified SDKs. Native toolchains and their language-specific caches are
separate.

### Update a client

Keep the previous launcher environment until the new SDK works with your
service. From the client directory, use the new launcher to compare the
SDK pins. The preview leaves the application and its lock untouched.

```sh
lsf client update --json
```

If the change is expected, run `lsf client update --apply`. Review the
`lsf-client.lock` diff and rebuild with `lsf client build`. This changes
the SDK selection and preserves your source. Check the operator's current
runtime profile and repeat the read-only connectivity check before
submitting any edits. See [transaction clients](../development/transaction-clients.md)
for additional operations.

## Try a native server

`lsf server plan` is read only. Use `lsf server verify` to authenticate the
archive before installing or to check an existing installation. This can
download release files. `lsf server evaluate` verifies the archive,
installs into the user's private evaluation directory, starts a
foreground node, checks authenticated readiness, publishes a local example,
invokes it and stops. Repeat to use retained data. `lsf server serve`
runs the installed example in the foreground. Stop it with Ctrl+C in
the same terminal. Sending a signal to the launcher PID alone can leave
the node running. For unattended operation use the system service below.
In another terminal, use
`lsf server status` to inspect the installation and `lsf server readiness`
to check authenticated admission while the foreground node is running.
Stop it before reviewing `lsf server remove`. Add `--apply` to uninstall
and keep the data. To preview permanent removal of that retained data,
run `lsf server purge` without `--apply`. Check the installation identity
and your backup first. Deleting the data requires both `--apply` and
`--confirm-installation` with the retained identity.

For a persistent installation, use a separately trusted administrative
environment. Review `lsf server plan --system --trust-policy PATH`, the
backup plan and `lsf server install --system --trust-policy PATH` before
authorizing `--apply`. Starting and enabling the service are separate
choices. Follow the [native installer reference](../../packaging/linux/INSTALL.md)
for transition prechecks, recovery, storage, policy and the lower-level
commands. The launcher never runs sudo or changes a firewall.

## Configure an SSH backend

For a compact project, specify the same backend when you create, restore,
run or update the project. Get `PATH` from the administrator. Replace it
with the absolute path to the connection document outside the project.
The doctor and plan inspect local inputs. They do not authenticate the
remote host. Check the planned destination, provisioning and download
before proceeding.

```bash
lsf doctor --lang rust --backend ssh --ssh-backend PATH
lsf new remote --lang rust --backend ssh --ssh-backend PATH --plan
lsf new remote --lang rust --backend ssh --ssh-backend PATH
cd remote
lsf run --backend ssh --ssh-backend PATH
lsf stop --backend ssh --ssh-backend PATH
```

An explicit [container frontend](../component-development/devcontainer.md)
uses `--backend devcontainer` inside Linux, with SSH paths in the container.
For direct Linux and managed WSL2, omit both options.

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
