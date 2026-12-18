# Verify local-service child retirement

Run two sequential calls with a one-live-child limit in the
[installed Rust developer workflow](../../.github/workflows/developer-tools.yml).
Both delegations should succeed. The local-service fixture expects `4242`.
A result of `4214` means the second delegation failed and requires inspection,
even if the first child returned successfully.

## Check physical ownership

After the first Store closes, check the original session's calls, waiters,
handles, results, buffers and strong references. Only a fully retired session
can leave the broker registry. Its statistics identity prevents the observer
from clearing a replacement session using the same slot. Dropping the
removed entry outside the registry mutex releases weak references and header
storage before refunding the original charge.

If a task remains detached, the core is live or the retirement fence is
unavailable, preserve the original result and keep the owner quarantined.
Do not increase the child limit to make the second call pass. Recheck the
second delegation after physical retirement. Check the final shutdown
counters and use the installed workflow's normal cleanup.

The [original regression](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40164771308/job/121083465485)
isolates the registry failure. For the wider lifecycle, use the
[activation guide](../activation-lifecycle.md) and [packaged host tests](../development/packaged-developer-qualification.md).
