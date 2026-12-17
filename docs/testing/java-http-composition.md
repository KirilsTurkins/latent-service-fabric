# Signed Java domain and ordinary HTTP adapter regression

Use this synthetic fixture to check a [Java HTTP adapter](../component-development/java-http-composition.md)
against the domain it calls. It needs no private application, provider
credentials or mail account. It compiles four Java projects and tests
the signed components on a standalone node. The
`latent.java-http.qualification.v1` result identifies the exact
sources and runtime. Check [transactions](java-transaction-qualification.md)
separately.
## Reproduction and allocation decision

The domain exports a list of a 13-field record, including UTF-8 strings and a
full-width unsigned 64-bit sequence. This is a small real Java component with
retained WIT and generated bindings. Its signature needs more conservative host
space when the lifting allowance increases. `hostcall_fuel` bounds Component
Model value transfer; it is distinct from activation guest CPU fuel.

Signature planning retains checked addition/multiplication and the existing
proof: `fixed + lifting_fuel * max(4, ceil(largest_inline_element / sizeof(Val)))`.
Type-node, name, collection, depth, decoded-value, encoded input/output and
lifted-value bounds remain finite. Preparation validates uncalled exports and
host import types. No value is lifted to discover that its host allocation is
unsafe. Stores and canonical results remain invocation-owned; rejection and
cancellation reclaim physical owners before returning a reusable cell.

Installing HTTP ingress now installs a separate buffered-web codec profile.
Actual `latent:web/application@0.1.0` component exports select it. Every other
component uses the service profile, including a broker-authorized child running
on the same HTTP node. A signed manifest must agree with the actual surface.
Selecting the web profile adds no capability grant. A component containing both
web and typed exports would need to satisfy the web proof for its whole surface;
this fixture deliberately retains an isolated typed child.

| Profile | Lifting allowance | Lifted-value bound | String bound |
| --- | ---: | ---: | ---: |
| Service values v1 | 128 KiB | 16 MiB | 256 KiB |
| Buffered web values v1 | 2 MiB | 64 MiB | 512 KiB |

Both complete codec profiles, the profile-selection revision and all revised
limits participate in compiler/prepared/authenticated native-cache identity.
The native-cache restart regression changes a buffered-web bound while retaining
the source, signing key and catalog; the old image cannot reach the loader.
The former globally widened HTTP policy's rejection is retained through the
ordinary managed preparation owner using the identical signed Java bytes. A
separate disposable node selects the closed `developmentPreparation` profile,
which requires explicit consent, loopback and local experimental isolation and
rejects HTTP ingress, renderers and isolated AOT. The authorized activation tree
records the actual configured bound, required allocation, fixed bytes, lifting
fuel, multiplier and profile identity; public Invoke stays redacted. This
development fixture preserves the historical receipt and does not recreate the
unavailable reporting application.

## Executable qualification

Install the pinned [contributor toolchain](../development/toolchain.md), including
Java, Gradle, WASI SDK and the current binding generators. Prepare the same
executables used by the Java authoring checks.

```bash
cargo --config .cargo/managed-guest.toml build --locked -p latent -p latentd --bins \
  --features latentd/development-test-node \
  -p latent-packaging --example package --example capsule_contracts \
  -p latent-policy --example capsule_authoring
python3 tools/qualify_java_http_composition.py \
  --output /tmp/lsf-java-http-composition-unique \
  --wasi-sdk /opt/wasi-sdk-29.0-x86_64-linux
```

Choose a new absolute output each time. The owner captures the actual checkout,
compiler inputs, independent component/package/source identities and generated
bindings. It signs only after both builds finish, using disposable short-lived
demo trust, admits through the real enforced supply-chain verifier, and executes
the identical components under former-global, current standalone and current
HTTP-enabled node profiles. The optional development feature is compiled into
these qualification executables solely for the consented reproduction.
Compilation receives no signing keys. Failed attempts keep their original
`BUILD-FAILED.json`, `QUALIFICATION-FAILED.json`, node receipts and bounded logs.

The composed drain fixture declares 10 billion CPU fuel in its domain and adapter
before the compiler captures those projects; the independent compatible revision
declares one less. The SDK creator retains its original one-billion default and
the node retains its original ten-billion ceiling. Generator checks run against
the exact generated adapter before this recorded fixture declaration edit.
`projects/qualification-budgets.json` preserves both descriptor digests and every
original non-CPU dimension. Inspect the signed execution and check that the
service child fits its share of the fuel grant during promotion.
An exhausted child can release its cells without testing drain.
Require both physical owners and quota reservations after promotion,
then cancel and check actual release.
To exercise the delivered native `latent-dev` frontend against this same running
standalone node, add `--native-frontend /absolute/path/latent-dev` and
`--native-frontend-build-receipt /absolute/path/build.json`. The original native
build receipt must match the binary digest and the four current packaged
preflight resources. The owner freezes declarations from the original signed
OCI layers and independent build metadata, then uses the supported target RPC
to pin the selected publication, deployment generation, engine and provider
policies. It retains native positive, finite negative, former-profile allocation
and original-policy-change checks before asserting their outcomes. These
read-only observations grant no execution authority. Provisioned workspace
qualification uses its separate native installer owner.

The workflow exercises direct versus composed typed values, selected public
routes, denied/missing grants, full-width values and UTF-8, declared errors and
Java exceptions, malformed/over-limit strings/lists/records, fresh invocation
after rejection, physical cancellation cleanup, canary, stale target, drain and
rollback. The [Java CI owner](../../.github/workflows/java-guest-feasibility.yml)
retains public build and outcome artifacts even on failure. Check both
the standalone and composed calls before interpreting a successful
build as a working adapter.
