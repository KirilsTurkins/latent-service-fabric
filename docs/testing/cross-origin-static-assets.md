# Test cross-origin assets on signed publications

The [operator guide](../operations/cross-origin-static-assets.md) explains how
to opt a publication into cross-origin access. The native tests check
[ADR-0049](../../adr/0049-scope-cross-origin-assets-to-publications.md) against
the node's HTTP and static asset handlers. They exercise grant removal, renewal,
expiry, revocation and restart with a real browser and a separate wire client.

## Regression fixtures

The [fixture manifest](../../tools/cross-origin/fixtures/cross-origin-native-2026-10-30.1817de8.json)
binds the [node lifecycle data](../../tools/cross-origin/fixtures/cross-origin-native-2026-10-30.1817de8.qualification.json.gz)
and [browser data](../../tools/cross-origin/fixtures/cross-origin-native-2026-10-30.1817de8.browser.json.gz)
to their source and hashes. The workflow test checks both compressed and
decompressed bytes, all 11 lifecycle stages, 19 browser cases and cleanup
after each node stop. Run the native campaign below to test a new build.

## Reproduce the maintained campaign

Use the pinned [contributor toolchain](../development/toolchain.md) on Linux
x86-64. Run from a matching checkout with the node's normal native prerequisites,
an installed Chromium executable and a **new** output directory. The locked
renderer-profile toolchain supplies Playwright and a real PrimeIcons WOFF2 file.

```sh
python3 -m pip install --requirement tools/requirements.lock
python3 -m unittest tools.tests.test_cross_origin_native_schema tools.tests.test_cross_origin_native_workflow -v
node --test tools/cross-origin/contract.test.mjs tools/cross-origin/native-network.test.mjs
cargo test -p latentd --lib --locked cross_origin -- --nocapture --test-threads=1
cargo build --locked --bin latent --bin latentd
npm ci --prefix examples/renderer-profile --ignore-scripts --no-audit --no-fund
python3 tools/cross-origin/native_qualify.py \
  --cli target/debug/latent --node target/debug/latentd \
  --toolchain examples/renderer-profile --chrome "$(command -v google-chrome)" \
  --font examples/renderer-profile/node_modules/primeicons/fonts/primeicons.woff2 \
  --output target/cross-origin-native-local
python3 tools/ci_cargo.py run format
python3 tools/ci_cargo.py run clippy
```

This explicit qualification command does not replace the normal exact-case suite
catalogue or claim that listing/building tests executes them. CI owns the same
campaign in `.github/workflows/cross-origin-assets.yml`, retains source, native
products, tests and receipts, and fails on any mandatory stage or cleanup failure.
Its reviewed ownership-local contract accompanies command changes.

The only Node HTTPS peer serves the external caller document; **all assets and
CORS decisions come from native LSF**. Chromium's network-service ExtraInfo
captures actual headers and raw 304 responses, including CORS failures. Missing
wire evidence cannot become a pass. A real opaque-origin document provides the
null-Origin case. Malformed/duplicate Origin is tested by the separately labelled
wire client, not fabricated as browser JavaScript behavior.

Only the disposable Chromium context bypasses trust for its test certificate;
wire clients verify that certificate and no system trust store is changed. The
original `tools/cross-origin/browser.mjs` still records feasibility only and
cannot be used as a native qualification receipt. Deployment certificates,
proxy networking, session authorization and third-party-cookie policy remain
separate operational/security responsibilities.
