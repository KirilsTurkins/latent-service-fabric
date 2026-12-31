# TypeScript standard entropy boundary

The maintained compiler supplies ordinary `Math.random()` beneath unchanged application and captured dependency code. The exact declared `latent:random/random@0.1.0` graph selects `lsf-math-random-approved-v1`. No app callback, custom random wrapper, seed, ambient OS import or additional runtime is installed. An operator must separately bind and grant the existing approved random source. Otherwise `lsf-math-random-unsupported-v1` throws `unsupported:Math.random-without-approved-entropy` rather than returning the engine's deterministic fallback.

Each admitted call invokes `u64-value` exactly once and maps the high 53 bits to `[0, 1)` by dividing by `2^53`. The source must return an unsigned 64-bit BigInt. Existing host errors propagate unchanged. There is no retry, partial draw cache or error-derived value. `Math.random` is not a cryptographic API, and this profile supplies neither `crypto.getRandomValues` nor `randomUUID`. Each existing `u64-value` operation charges its original input/output bytes and random-provider/activation budgets. The example policy permits eight input/output bytes per scalar call; the random provider separately retains its original 65,536-byte per-activation aggregate allowance. A per-call policy ceiling is not an aggregate draw allowance.

The backend and guard run in the application realm after engine bootstrap. Compiler-host `Math`, stock Wizer/engine initialization, native engine-input envelopes, Fetch/Console profile selection and ABI grants remain independent. Before any nondeferred application initializer runs, the guard rejects a captured or direct snapshot-time call before requesting host entropy. Existing Console-selected activation initialization remains deferred to the first supported export; it may consume admitted entropy at that point. Entropy alone does not generalize this deferral or promise that every top-level random-using package can initialize. A snapshot-time unsupported error is a concrete compatibility boundary, not a frozen random value or successful initializer.

The captured SDK recipe includes `entropy.mjs` and `entropy_profile.py`.
The build and immutable package both bind `typescript-entropy-selection.json`
to the selected profile, interface and backend digests, snapshot guard and
engine identity. Changing the backend invalidates that selection. The record
contains no entropy payload and grants no authority.

## Check the selected profile

Use the [TypeScript qualification workflow](../../.github/workflows/typescript-guest.yml)
to check a greeting with the import and a word-count component without it.
The [signed checks](../../tools/qualify_typescript_standard_entropy.py)
use the native tools from that run. They require all 27 normal invocations,
a missing-grant denial before guest entry and six additional entropy cases.
Check that the node shuts down cleanly and every caller is reaped.

The example calls the standard API through a local transitive module.
Use a provider designed for cryptographic use when a protocol requires one.
`Math.random()` is unsuitable for keys or tokens.
