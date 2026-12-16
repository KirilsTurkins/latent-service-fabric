# Recheck a transferred candidate

Do this **before launching the copied frontend** after moving the inputs
or recovering them from storage. Use the same frontend platform as the
original download. Keep a private local directory, preserve executable
permissions and stop writes to the copy during verification.

Use the [independently verified downloader](../start/developer-setup.md#download-development-candidates)
from the same commit, the original approved `Policies` file and the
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
No node or compiler is installed. Run status and artifact availability
are checked online at download time.

If verification fails, stop. Check that the selected platform and
policies match. Copy the original inputs again into a fresh private
directory, preserving permissions, or obtain a new approved download.
Never replace the pin with a digest calculated from the failed copy.

Continue with [workspace setup](../start/development-workspace.md) or
[install a transaction client](../learn/install-a-transaction-client.mdx).
