# Wasmtime security baseline and upgrade records

## Current Development selection

The workspace and `tools/toolchain.toml` pin Wasmtime **48.0.12** and Cranelift **0.135.12**.
The [upstream patch](https://github.com/bytecodealliance/wasmtime/releases/tag/v48.0.12)
covers [nested entry on async fibers](https://rustsec.org/advisories/RUSTSEC-2026-0691.html),
[Winch table operations](https://rustsec.org/advisories/RUSTSEC-2026-0692.html)
and [cross-thread GC roots](https://rustsec.org/advisories/RUSTSEC-2026-0693.html).
LSF builds the Cranelift backend. The upstream changes also apply to the
standalone Rust SDK locks and TLS fixtures.
The main package is now the [maintained source cohort](../runtime/wasmtime.md#selected-continuation-and-memory-profiles)
with selected allocation hooks; its upstream version alone is not its complete
compatibility or security-review identity.
Use [the toolchain table](toolchain.md#selected-versions) and committed Cargo locks
for the complete compiler/runtime selection. Run the advisory scan against the lockfiles used by the build.

The current patch selection comes from the maintained
[source manifest](../../crates/vendor/wasmtime/UPSTREAM.latent.json) and
[LSF patch description](../../crates/vendor/wasmtime/README.latent.md).
Native reuse follows the source-bound [product reader](../../tools/sdk_native_products_reader.py).
Each product retains its producer source and byte identities; a matching engine
version does not make an older product current-checkout qualification.

Rebuild the node and isolated compiler from the same lock, approve the actual
new compiler digest, and regenerate native/renderer artifacts whose compatibility
identity changed. Preserve failed attempts and original receipts. Exact current
source, advisory scans and the affected runtime/containment checks determine
acceptance; neither this page nor a passing historical scan grants it.

### Keep transaction client descriptors synchronized

An engine upgrade changes the transaction preparation digest. Regenerate both
native admission metadata and every external SDK's protocol descriptor with the
repository's pinned Buf, Rust and Go tools:

```sh
python3 tools/generate_transaction_contracts.py
python3 tools/transaction_client_models.py --write
python3 tools/generate_transaction_contracts.py --check
python3 tools/transaction_client_models.py --check
python3 -m unittest tools.tests.test_transaction_client_models
```

Commit the client contract index and all six generated SDK model files together
with the preparation requirements and native profile. A self-consistent client
index and its renderings can still be stale against native admission. The
cross-profile regression checks these independent inputs, and the native Rust
client test checks the actual descriptor conversion and rejects a mismatched
preparation digest. Retain strict profile validation: accepting an old digest or
retrying a rejected call would conceal the incompatibility rather than fix it.
Fresh native transport and signed guest qualification remain separate gates.
