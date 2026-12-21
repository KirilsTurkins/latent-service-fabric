# Run portable capsule tests on Windows

In a compact project `lsf test` runs on the selected development node.
`lsf test --native` runs supported language tests. The portable Windows
host described here is a separate way to inspect an already built component.

The native Windows test host executes already compiled WebAssembly components
without WSL, a Linux node or a VM. It is a controlled development test process,
with a closed set of imports and execution controls. It is not a Windows
production node and does not certify Linux isolation, admission or performance.

[Get the developer tools](../start/developer-setup.md#if-you-use-windows).
The authenticated Windows developer bundle contains
`latent-portable-test-host.exe`, and its support files. Separately obtain your application project and its compiled
component, capsule manifest and contracts. Use the exact three files produced
by that application's build, preserving the paths listed under `artifacts` in
`latent.project.json`. A build may run on a separately selected Linux/WSL/CI host;
the portable invocation itself does not contact that host or start a VM.

The compiler's package assembly and admission evidence are separate from these
test inputs. A successful portable test does not authorize publishing or
deploying a package. Source inspection, a checksum and execution authority are
different observations.

## Select the native host and application

Open PowerShell with the verified Windows inputs from the setup guide. Use the
same private input directory, trusted root and reviewed GitHub CLI. Set
`$Project` to the folder containing `latent.project.json` and choose a separate
private state directory for the cache and reports.

```powershell
$ErrorActionPreference = 'Stop'
$Inputs = Join-Path $HOME 'LSF-standard'
$State = Join-Path $env:LOCALAPPDATA 'LatentDev-portable'
$Project = 'C:\Projects\My greeting'
$Frontend = Join-Path $Inputs 'frontend/bin/latent-dev.exe'
$DeveloperPolicy = Join-Path $Inputs 'developer-policy.json'
$TrustedRoot = Join-Path $Inputs 'trusted_root.jsonl'
$Version = (Get-Content -LiteralPath $DeveloperPolicy -Raw | ConvertFrom-Json).version
$WindowsVerifier = (Get-Command gh.exe -CommandType Application).Source
$WindowsVerifierSha256 = 'sha256:' + (Get-FileHash -LiteralPath $WindowsVerifier -Algorithm SHA256).Hash.ToLowerInvariant()
```

Acquire the Windows bundle into the private host cache. Set `$Artifacts` to
the root of the exported public build. For example, if the descriptor lists
`output/component.wasm`, choose the parent of `output`.

```powershell
$PortableBundle = (& $Frontend --state-root $State dev acquire --bundle-directory (Join-Path $Inputs 'windows') `
    --publisher-policy $DeveloperPolicy --trusted-root $TrustedRoot `
    --verifier $WindowsVerifier --verifier-sha256 $WindowsVerifierSha256 `
    --version $Version --target windows-x86_64 --allow-candidate | ConvertFrom-Json).result
if ($LASTEXITCODE -ne 0 -or !$PortableBundle.bundle) { throw 'Windows bundle verification failed.' }
$Artifacts = 'C:\My application build'
$Tests = (& $Frontend --state-root $State dev test --workspace test-native-greeting --environment portable `
    --project $Project --artifacts $Artifacts --portable-bundle $PortableBundle.bundle `
    --controlled-development | ConvertFrom-Json).result
if ($LASTEXITCODE -ne 0) { throw 'Inspect the portable test result before continuing.' }
$Tests.passed
$Tests.results | Select-Object id, status, category
```

This workspace is a private **test-report** location, not a Linux node
connection. Portable test processes are bounded and reaped when the command
finishes; there is no foreground `up` process to keep running. The report
identifies `portable`, the native host and selected profile. Unsupported required
scenarios make coverage fail; they do not count as successful skipped tests.

For a greeting, success and the declared empty-name error should agree with the
same component on the Linux node. Select a focused case with `--select CASE_ID`.
The selected language's bounded engine profile still applies on Windows.

## Run the same case through a language wrapper

From the repository root, use the wrapper matching your project and the
frontend digest in the verified bundle. This example runs one C greeting.
The other wrappers are `dotnet_capsule.py`, `go_capsule.py`, `java_capsule.py`,
`rust_capsule.py` and `typescript_capsule.py` under `tools/`.

```powershell
$Inventory = Join-Path $State "bundles\$($PortableBundle.bundle)\verified-bundle.json"
$Files = (Get-Content -LiteralPath $Inventory -Raw | ConvertFrom-Json).files
$FrontendSha256 = ($Files | Where-Object path -eq 'bin/latent-dev.exe').sha256
python -I -B tools/c_capsule.py test "$Project" --workspace test-c-wrapper `
    --state-root "$State" --environment portable --artifacts "$Artifacts" `
    --portable-bundle $PortableBundle.bundle --controlled-development --select greeting-0 `
    --frontend "$Frontend" --frontend-sha256 $FrontendSha256
if ($LASTEXITCODE -ne 0) { throw 'Inspect the wrapper diagnostic before continuing.' }
```

Check for one passing result with `environment` set to `portable`. Supply all
three portable inputs on every run. Omitting consent, selecting a modified
bundle or requesting node-only `--measure-runtime` stops the test.
For a node test, omit the portable options and use the Linux workspace
[testing commands](../how-to/developer-commands.md#run-and-test).

## Read support and differences

| Scenario | Portable scope |
| --- | --- |
| Typed success, declared error and trap | Actual component execution with fresh activation state |
| Fuel, memory and deadline failures | Bounded native test execution; no production performance claim |
| Cancellation before execution | Supported closed prestart control |
| Cancel an observed running node activation | Requires the real node's Invoke/Cancel receipt workflow |
| Clock, random, logging and context | Only the declared native imports and explicit test provider configuration |
| Metrics and buffered HTTP | Explicit bounded providers/controlled peer; record the fixture substitution |
| Node-local services, immutable blobs, secrets and immediate events | Use their real Linux-node fixtures |
| Linux PSI, cgroups, sandbox and external-capsule admission | Not established by the portable host |

A capability denied by the native host may have a different platform error code
from the public Linux node's outer CLI. Shared comparisons retain both actual
codes and allow only the documented distinction; unrelated errors do not pass.
No requested node test silently runs here, and no unsupported portable import
silently gains a production provider.

Return to the [application development choices](../start/application-development.md)
or the [edit/watch walkthrough](../learn/deliver-and-recover-a-capsule.md) when a test needs
the actual node lifecycle or recovery protocol.
