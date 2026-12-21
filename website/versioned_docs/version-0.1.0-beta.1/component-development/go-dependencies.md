# Captured Go modules

Use ordinary application `go.mod`/`go.sum`, with an exact native module selection. Keep the SDK's vendored runtime/module/compiler locks unchanged. Application coordinates identify provenance and do not require an LSF catalogue entry.

Edit only application requirements with `add`, `update` and `remove`. Supply an exact native version; `--path` optionally selects a local replacement. These commands run only the pinned native Go metadata editor with networking and automatic toolchain installation disabled. They preserve unrelated native directives, SDK files and the accepted capture. Then use the explicit `lock` fetch stage to select native requirements/checksums in a fresh owned mirror, followed by capture and exact review:

```powershell
python tools/go_capsule.py add ./my-go github.com/mattn/go-runewidth --version v0.0.16 --go ./reviewed-go/bin/go
python tools/go_capsule.py add ./my-go private.example.test/my-module --version v0.0.0 --path ../my-module --go ./reviewed-go/bin/go
python tools/go_capsule.py lock ./my-go --go ./reviewed-go/bin/go --tag application_feature
python tools/go_capsule.py resolve ./my-go --candidate ./go-candidate.json --go ./reviewed-go/bin/go --tag application_feature
$candidateDigest = 'sha256:' + (Get-FileHash ./go-candidate.json -Algorithm SHA256).Hash.ToLower()
python tools/go_capsule.py review-lock ./my-go --candidate ./go-candidate.json --expect $candidateDigest
python tools/go_capsule.py dependencies ./my-go
python tools/go_capsule.py build ./my-go --output ./my-go/target/build-1 --repository https://github.com/example/application
```

The resolver uses the pinned Go version with an empty home/cache, disabled toolchain installation, explicit proxy/checksum policy and no Go workspace/environment configuration. Native minimum-version selection, module replacements, excludes, build tags and target/runtime selection are recorded. Both original module ZIP `h1` hashes and module-manifest hashes must match reviewed `go.sum` entries; expanded files must equal the safe original archive. Local module bytes and runtime/compiler modules are separate attributable artifacts. Relative/absolute local replacements are transformed automatically into owned captured paths with original bytes, patch preimages and selected digests retained. Unselected local replacement paths cannot become ambient fallback paths during compilation.

`lock` runs native `go mod tidy` and `go mod download all` against the selected application and observed local replacements. After tidy, it retains the SDK's exact generated-binding runtime requirement as an explicit build dependency, even when ordinary application source does not import WIT helpers. It checks that requirement against the authenticated SDK lock, refuses version overrides, replacements and exclusions, and verifies the selected native version and both original module checksums before publication. This build dependency is captured and reviewed with the application graph; compilation does not add an unreviewed module or use an extra cache. It restores original replacement path semantics before publishing `go.mod`/`go.sum`, checks source/tool/policy/SDK identities again, and rolls back its own partial publication on failure without overwriting a concurrent edit. It never runs `go generate`, application code or a compiler. Pass the same explicit `--proxy-config` to `lock` and `resolve` for private sources. A successful lock still requires capture and review; changed declarations or checksums invalidate the accepted capture. After `update` or `remove`, repeat lock, resolve and exact review before building or granting frontend trust. The normal `test` and `watch` commands delegate to the maintained frontend after verifying the captured inputs.

Builds with application captures use the maintained Linux namespace. The complete Go distribution, SDK runtime, componentize-go, validator, native helpers and observed loader files are captured and rechecked. Offline module-download records populate a fresh compiler-owned cache; proxy/checksum network access and automatic toolchain installation remain disabled. The native compiler vendors actual selected application code before applying the exact SDK runtime overlay. SDK-generated module imports follow the application's module identity; application and transitive imports keep ordinary Go semantics. Generated bindings and source movement, runtime preimages/selected bytes, package selection and embedded-resource names are recorded. No native Go compiler silently replaces the maintained async/component compiler.

Application `src` entrypoints still implement their generated export packages. Additional package directories and `go:embed` files are preserved, including relative resource lookup within a moved export package. Embedding makes immutable component data; it grants no host filesystem access. Native C/assembly/object paths are diagnosed only when selected in reachable application packages. Generator directives are captured data and `go generate` is never run. Executable tool declarations require a separately approved isolated stage; this ingestion slice does not enable generators.

For a private module proxy, pass `--proxy-config` containing `{"proxy":"https://proxy.example.com","sumdb":"off","private":["private.example.com/*"],"authorizationEnv":"LSF_PRIVATE_GO_AUTH","username":"token"}`. The explicit resolver uses an owned netrc for that endpoint. Builds never inherit those credentials or ambient module caches. Checksum policy is an explicit trust decision; reviewed native sums and immutable object identities still bind every selected artifact. Public capture receipts use digests for local locations and proxy configuration, while native project inputs may contain private module coordinates.

An explicitly supplied `authorizationEnv` must name an available credential.
Proxy tokens retain the 8192-character limit and reject whitespace and ASCII
control characters before any native resolver command runs.

The required Go CI qualifier selects two independent application libraries: the application directly calls `go-runewidth`'s ordinary `StringWidth` API and the outside-checkout developer module's `Prefix` API. The Unicode library also captures its `uniseg` transitive dependency; transitive presence alone cannot count as an independent application selection. The qualifier checks direct requirements against the native selected graph and exact captured artifacts, exercises build tags and embedded UTF-8 input, and deletes the original external source. The emitted component goes through existing signing/admission/node checks. Exact-head successful receipts are required before claiming that qualification; native module metadata and host controls are not guest execution evidence.

The default compiler profile is `go-component-async-v1`. Importing a
module does not grant timers, sockets, threads or a different scheduler.
Review a changed capture after an update or removal. Until then, the
previously accepted bytes remain available to their original consumers.
Use a trusted single-user compiler host. The build reports `hermetic` as
`false`.

The captured-library qualification also requests panic, retained allocation and CPU spin through that same outside module. The default profile and original invocation budgets remain selected. It checks a known terminal result, bounded guest memory and physical idle ownership, then invokes a fresh signed component instance after each fault. A separate cancellation case first observes that exact running activation, sends one cancellation request and refuses to retry an uncertain mutation. Every successful greeting verifies ordinary library `defer` and caught `panic`/`recover`, embedded UTF-8 and binary bytes, and zero prior activation-local state. Terminal host interruption does not assert that guest defers execute after the Store has stopped. These additional cases require current-head native CI; they do not borrow execution claims from optional timer/GC profiles.

The installed watch test uses two outside Go modules with a local
transitive requirement and embedded data. It removes the original source
directories before compilation. It then changes both root replacements
and removes both modules. After each change, review the capture and trust
the exact recipe. A signature for the old build must fail on the new one.

Use a separately approved signed workspace for each version. The expected
results are `42/resource`, `43/resource` and removal. Invoke twice per
workspace. Check that the activation IDs differ, the revision and SDK
lock stay fixed, no prior activation state appears and shutdown finishes.
Registry fetching belongs to authoring. Compilation runs in the isolated
compiler namespace under an unprivileged user.

Delivered builds select the captured application's exact module downloads when either dependency manifest or lock is declared at its verified project owner. The ordinary SDK module cache remains selected for base projects without those declarations. A partial or invalid capture still fails normal verification; it cannot fall back to the SDK cache. The compiler continues rejecting any extra cache combined with a captured application closure. Source controls stop at the first mocked tool boundary and do not qualify the emitted component. Failed watch evidence exposes only bounded owned-build taxonomy and digests; raw compiler text, arguments and private workspace paths remain on the ephemeral runner.

## Explicit private proxy trust and qualification

On Linux, an explicit proxy policy can also select `"tlsTrust":{"caFile":"proxy-trust/roots.pem"}`. The file is a project-relative public PEM CA bundle, limited to 512 KiB and 256 certificates. Private keys, additional data, aliases and infrastructure paths are refused. Only that resolver child receives an owned CA copy and an empty certificate directory through `SSL_CERT_FILE` and `SSL_CERT_DIR`. Machine trust is unchanged. Include any public roots needed by the selected checksum service in the bundle. This selection has no Windows resolver implementation and refuses there.

Use the same policy for native lock and capture. The source CA bytes become a native lock input; their logical path, digest, size and `go-linux-explicit-proxy-ca-v1` profile enter the accepted graph. Resolver and recipe identities, the owned copy and original CA are checked again before publication. Changing the CA invalidates normal accepted-lock verification. The policy file and credentials remain outside the project; the public CA remains available for offline verification. An explicit `sumdb:off` permits private acquisition under reviewed sums and does not assert publisher authentication.

The hosted private-proxy campaign uses fresh unknown root/transitive module coordinates, two versions, native build tags, target-selected source and UTF-8/binary `go:embed` resources. It exercises ordinary add/lock/resolve/exact-review/update/remove, missing/wrong credentials, untrusted TLS, changed source at the same version, missing/tampered captured objects and changed CA bytes. Each negative preserves the accepted lock. Its native Linux reference uses captured downloads with resolution disabled and supplies no component execution credit.

The peer, private key, credentials and original package sources are removed before four offline component builds. Both actual initial outputs are separately signed and executed, followed by update and removal; these four signed nodes use the original native products and four companion components. Source, recipe, SDK bindings, captured closure, pinned compiler materials and selected runtime must remain identical, and both runtime receipts bind their own real component. Raw component digests are recorded without a reproducible-byte claim. Each signed stage requires three fresh successful invocations, the complete selected revision, zero outbound/child/effect consumption and physical idle observations. Public artifacts contain fixed receipt projections and digests, with no policy, key, credentials or raw command streams.
