# Captured NuGet application inputs

Use `dotnet_capsule.py add PROJECT PACKAGE --version EXACT_VERSION` to add an ordinary `PackageReference` to the application's `Capsule.csproj`. Keep the maintained SDK properties, WIT items, compiler package lock and `vendor/lsf` unchanged. Package identities describe provenance and do not require an LSF catalogue entry.

Resolve into a fresh review candidate, accept its exact lock, and compile offline:

```powershell
python tools/dotnet_capsule.py add ./my-csharp MemoryPack --version 1.21.4
python tools/dotnet_capsule.py resolve ./my-csharp --candidate ./nuget-candidate.json --dotnet ./reviewed-dotnet/dotnet --tools ./reviewed-native-aot
$candidate = 'sha256:' + (Get-FileHash -LiteralPath ./nuget-candidate.json -Algorithm SHA256).Hash.ToLowerInvariant()
python tools/dotnet_capsule.py review-lock ./my-csharp --candidate ./nuget-candidate.json --expect $candidate
python tools/dotnet_capsule.py dependencies ./my-csharp
python tools/dotnet_capsule.py build ./my-csharp --tools ./reviewed-native-aot --output ./my-csharp/target/build-1 --repository https://github.com/example/application
```

MemoryPack includes an executable source generator. Its first build stops with the exact approval request described below; inspect and explicitly approve that request on a fresh build attempt. Dependency review alone does not approve compiler execution.

The fetch stage uses .NET SDK 10.0.100, a fresh home/cache and an SDK-owned restore project. It evaluates only reviewed literal package, resource and trimming declarations. It never imports application targets, directory props, property functions or an application's generated `obj` inputs. Native NuGet selects versions, transitive edges and assets for `net10.0` and `wasi-wasm`; changing those targets requires an installed compiler/runtime profile. Conditions using these two target properties and literal equality/inequality are recorded. Package `IncludeAssets`, `ExcludeAssets` and `PrivateAssets` retain native semantics. Version conflicts remain native restore errors.

`packages.lock.json`, the normalized `nuget-resolved.lock.json`, original package archives and selected bytes are bound independently of the SDK's compiler lock. Signed NuGet content hashes use the pinned SDK's NuGet algorithm and signature-integrity check; the original ZIP's SHA-256 is a separate identity. Missing graph edges, changed content hashes, unsafe archives, mutated SDK packages and unobserved offline asset fallback fail explicitly. The compiler never uses an ambient NuGet cache or installs dependencies during a guest invocation.

Native lock and assets documents are limited to 16 MiB each. Duplicate JSON fields, malformed values and nonstandard numeric constants are rejected before graph selection, exact review or offline package-cache preparation; an ambiguous native document cannot silently replace a selected package or asset record.

Package names and coordinates are compared with their canonical case-insensitive
identities. Case aliases in one lock target, package table or dependency edge,
and multiple versions of one package within a selected assets target, fail with
`nuget-native-package-identity-ambiguous` before acceptance or offline cache
creation. Unique mixed casing remains valid, as do different versions selected
by separate framework/runtime targets. These checks do not require catalogue
membership or alter the SDK/compiler locks.

The reviewed composer is checksum-pinned WAC 0.10.1 and includes the [upstream imported-resource alias fix](https://github.com/bytecodealliance/wac/pull/205). The SDK's original bundled composer and selected composer have separate identities in `compiler-patches.json`; source, compiler selection, containment and package inputs bind the change. That fix does not supply missing runtime interfaces or methods. After NativeAOT succeeds, the build retains `native-aot-raw.wasm` (at most 64 MiB) and its WIT JSON (at most 4 MiB) before runtime selection. Profile rejection therefore preserves the actual output after the temporary workspace is retired. NuGet asset verification uses the project declarations independently of the authoritative WIT imports. Before composition, `closed-runtime-coverage.json` compares the actual NativeAOT and runtime-adapter WIT metadata and names missing interfaces, types and methods. Missing-member failures also retain a bounded compatibility report. Member presence remains a necessary check; WAC checks type signatures, final validation rejects residual WASI imports, and execution requires separate qualification.

Application builds with captures require Linux x86-64 and bubblewrap. The maintained NativeAOT distribution, BCL/reference assemblies, WASI SDK, closed runtime adapter, child tools, Python standard library and observed loader files are captured and rechecked. A fresh compiler-owned package cache receives only the exact SDK packages and verified application closure. Compilation runs with network, home and credentials unavailable; source and package inputs are read-only. A finite SDK-owned account entry supplies compiler identity without importing the host's account database. The compiler host uses invariant globalization and disabled diagnostics; the optional SDK LTTng provider remains hashed but its unavailable ABI is not enabled. Offline NuGet keeps signature verification enabled with the captured SDK's certificate bundles and offline revocation mode; it does not claim current online certificate revocation evidence. [NuGet's signature verification documentation](https://learn.microsoft.com/en-us/dotnet/core/tools/nuget-signed-package-verification) describes the SDK certificate bundles. These are compiler settings and do not grant application runtime behavior. Receipts target a trusted single-user build host and retain `hermetic: false`.

For Python-based inputs, the loader uses the captured library directory
during observation and compilation, even if CPython has an absolute RUNPATH.
The approval binds the distribution hash and relative directory. Moving the
output directory alone does not invalidate it.

Build an outside library from its own preparation tree. This makes its sources
visible inside the compiler namespace while keeping sibling applications and
the enclosing output tree out.

Use literal `EmbeddedResource Include="resources/prefix.txt" LogicalName="example.prefix"` declarations for captured application data. The maintained compiler preserves those bytes and ordinary managed assembly resource lookup. Resources inside captured managed package assemblies retain their assembly ownership. Embedding grants no host filesystem access. Resource names, bytes, selected package ownership and final component identity must remain consistent with signed package/resource evidence; inclusion alone does not establish every resource-reader implementation.

For a resource shipped inside a private NuGet package, declare the
`EmbeddedResource` in the library project before packing it. Open it through
`typeof(Worker).Assembly.GetManifestResourceStream("outside.price-card")`
inside that library. The signed example reads a UTF-8 price card, awaits
`Task.Delay(10, token)`, fetches JSON with `new HttpClient()`, then compares
the two documents. It runs after removing both private source projects and
their feed. The same component also exercises Flurl.Http 4.0.2 and Refit
16.4.0 through their ordinary factories.

`TrimmerRootDescriptor` items must refer to captured literal paths. The actual NativeAOT compiler performs reflection/trimming analysis; unsupported JIT, dynamic loading, native/PInvoke assets and missing runtime members remain concrete incompatibilities. An assembly's managed PE header is a capture preflight, not proof of its complete AOT compatibility. `Task`, `ThreadPool` or timer references do not imply blanket package rejection and do not establish their execution: #746 owns those runtime ports, and #693 owns ordinary `HttpClient`.

The [descriptor reflection qualification](../testing/dotnet-reflection-qualification.md)
uses an ordinary captured outside DLL, runtime-selected type/member names and
the exact descriptor material. Its signed component programme distinguishes a
caught dynamic-load refusal, an uncaught terminal trap and a fresh successful
reflection call. Source controls alone do not qualify that runtime behaviour;
use its successful exact-source hosted receipt before making that claim.

Immediately before locked restore, the captured recipe verifies each active
trimming descriptor and project-declared embedded resource against its reviewed
digest and size. A path overwritten by canonical WIT, project generation or
another compiler setup step fails with
`nuget-compiler-resource-preimage-mismatch`; compiler-owned output is retained
instead of restoring application bytes over it. Unchanged inputs and inactive
target conditions keep their existing behavior. This identity fence does not
establish supported reflection or emitted-component compatibility.

The application-native asset restriction is checked by the same selected-graph
analysis during resolution, exact lock review, offline cache preparation and
the compiler's post-restore selection recheck. A selected `native` asset or
`runtimeTargets` entry with `assetType: native` fails with
`nuget-selected-native-asset-runtime-abi-unavailable`. A native file that is only
present in a package's inventory does not trigger this restriction. Exact
SDK/compiler-native inputs retain their separately reviewed ownership; this
check does not authorize new application native code. Selected asset metadata
must be an object; malformed metadata fails with the closed
`nuget-native-asset-metadata-invalid` diagnostic without exposing its contents.
This preflight does not prove reachability, P/Invoke method compatibility,
reflection support or actual component execution.

Package targets, analyzers, source generators and `.resx` processing are executable compiler inputs. A first build retains `executable-input-approval-request.json` and stops before running them. Review its exact original/selected hashes, source, compiler distribution, loader closure and namespace policy, then pass its retained identity with `--executable-approval` on a fresh build attempt. Any changed source, lock, recipe or compiler input invalidates approval. After the owned NativeAOT process exits, the build retains generated source under `executable-input-outputs/` with an exact approval/input/recipe/compiler binding in `executable-input-outputs.json`. Capture rejects unsafe paths, more than 8192 entries or more than 64 MiB of generated bytes. The receipt records whether the compiler command succeeded; partial output from a failed command remains diagnostic evidence. Capture precedes runtime inspection and composition, so later ABI failures preserve the generated source. A successful build rechecks both the original generated bytes and retained copy before binding the receipt into build materials. Arbitrary application MSBuild targets remain outside the reviewed recipe.

For additional local/private feeds, pass `--feed-config` with `{"sources":[{"name":"private","url":"https://feed.example.com/index.json","patterns":["Example.*"],"authorizationEnv":"LSF_PRIVATE_NUGET_AUTH","username":"token"}]}` or a local `path` containing only `.nupkg` files. Feed mappings preserve native package-source selection. Credentials enter only an owned fetch configuration; public fetch receipts retain endpoint/location digests. Offline compilation inherits neither credentials nor feed configuration. `update PROJECT PACKAGE --version EXACT_VERSION` and `remove PROJECT PACKAGE` edit only application package declarations. They preserve SDK packages and the accepted lock; unsupported conditional edits require explicit source review. Resolve with `--update-lock` after a change, inspect the fresh candidate and accept its exact digest with `review-lock`. An old accepted lock remains unusable with changed declarations.

On Linux, optional `"tlsTrust":{"caFile":"feed-trust/public-roots.pem"}`
selects a complete project-relative public CA bundle for the owned restore child.
Its exact bytes bind native capture, review and later builds; machine trust and
certificate/hostname verification remain unchanged. See the
[private-feed lifecycle programme](../testing/dotnet-private-feed-lifecycle.md)
for its profile, limits and separate hosted qualification requirements.

Feed names must be unique ignoring ASCII case across the SDK feeds and every
additional source. NuGet's [source provider](https://github.com/dotnet/dotnet/blob/79c85d969a02abd06c2202949318fd4c21e5e7a0/src/nuget-client/src/NuGet.Core/NuGet.Configuration/PackageSource/PackageSourceProvider.cs#L121)
selects source names case-insensitively, so `private` and `Private` cannot select
two distinct feeds. All names are checked before local archives are read or
credentials are retrieved; ambiguity fails with
`nuget-explicit-feed-policy-invalid`. Unique names keep their original casing in
source mappings, credential elements and public identity receipts. This source
preflight does not establish authenticated private-feed execution qualification.

Resolution holds a project-owned authoring lock and stages native restore locks, asset metadata and original archives privately. It rechecks sources, SDK, descriptor, resolver and hash helper before publication. Failed attempts preserve the accepted lock and roll back their own published native/manifest bytes while preserving concurrent user edits. A successful resolution remains a candidate until exact review; cache presence grants no trust. A frontend project stores the manifest, accepted lock and CAS at its outer project root, with native inputs bound to its selected application directory. An inner shadow capture is rejected.

Use the [workspace approval commands](application-dependencies.md#review-a-compiler-execution-request)
to inspect a refused installed build and select that generator request for build or watch.

For a maintained frontend project, `test PROJECT --workspace WORKSPACE --select TEST` and `watch PROJECT --workspace WORKSPACE --select TEST` verify the same reviewed closure before delegating to normal `dev test` and `dev up --watch`. These commands preserve operator grants, recipe trust, package signing and admission; a changed lock or recipe requires normal fresh trust. `--frontend` requires its exact `--frontend-sha256`, or the owner delegates through its maintained source controller. Uncertain remote mutations retain their original exit code and are never retried automatically. An Ubuntu 24.04.5 run rebuilt and deployed a private NuGet library with an embedded resource, picked up its revised value, then rebuilt the application after removal. The selected tests returned `42/SDK/captured watch data`, `43/SDK/captured watch data` and `removed/SDK`. All three signed workspaces stopped cleanly. This source-built toolkit used the packaged frontend, an explicitly trusted source node and network-isolated compilers.

Selected usernames and passwords must be nonempty strings of at most 16384
characters. ASCII controls and characters that cannot form valid XML are
rejected before restore; ordinary XML escaping preserves valid credential values.

The required .NET CI qualifier selects MemoryPack 1.21.4 and an independent developer NuGet assembly absent from the catalogue. The ordinary application calls `MemoryPackSerializer.Serialize` and `Deserialize` on a `MemoryPackable` payload; native NuGet captures MemoryPack.Core and the actual MemoryPack.Generator executable. The developer assembly performs ordinary embedded-resource lookup. Its feed and source are removed after capture. The qualifier first verifies generator denial without approval, then explicitly approves its fresh exact request under the SDK fixture policy and checks the retained generated payload source. Normal application builds never approve their own requests. The resulting component must still pass the existing signing, admission and node execution checks. Exact-head successful receipts are required before claiming this generated serialization qualification. The earlier SmartFormat/Newtonsoft.Json/ZString fixture remains available as a retained failed composition control; its NativeAOT success does not establish runtime compatibility.

The optional `dotnet-hash-entropy-v1` port requires the application's authoritative
world to import `latent:random/random@0.1.0`, with its normal installed provider
and explicit operator grant. It redirects only the captured CLR's
`SystemNative_GetNonCryptographicallySecureRandomBytes`; the separate secure
entrypoint retains its existing denial. The [pinned native implementation](https://github.com/dotnet/runtimelab/blob/8449ba666dd991e495d8363d9852f18eb86a1aa1/src/native/libs/System.Native/pal_random.c)
and exact original archive/member hashes identify the upstream input. The private
C object calls WASI insecure entropy; a separate adapter supplies only the two
reviewed insecure interface versions from the declared LSF random capability.
It rejects oversized or wrong-length results and propagates unavailable entropy
as a failure. It creates no entropy provider, grant, fixed seed or cryptographic
random implementation.

Reinstall the source-bound tool distribution after this SDK change. The compiler
retains the original native preimage, private object, trusted target and actual
link-response binding in `noncrypto-entropy-port.json`. It separately preserves
`compiler-patches-preparation.json` and binds the completed `compiler-patches.json`
and generated object into final build materials. Coverage examines both selected
adapters, rejects duplicate exports, and still requires real WAC composition,
validation and the exact final declared graph. This source port and its derivation
checks do not qualify ordinary resource lookup or MemoryPack execution. Those
claims require a fresh signed node run with the unchanged application/library
sources, entropy denial controls, recovery and measured retirement.

The application-library qualifier explicitly adds that import before NuGet
capture. Its optional node configuration binds one normal random provider only
to the greeting service. After installing the existing clock grant, it requires
the still-missing entropy grant to fail with zero guest fuel, memory and effects.
It then binds the exact installed provider profile, configuration digest and
epoch, and grants only `bytes` for that service and publication: at most 16
operations, eight input bytes, 4096 output bytes and five seconds. Existing
authoring defaults and other languages keep their original grants. This setup
retains ordinary secure-random denial and records no random payload bytes.

When an additional adapter is selected, the compiler connects every actual WASI
import once by its complete interface name. It retains the bounded
`runtime-composition.wac` source and `runtime-composition.json` receipt and binds
both into build materials. The original raw component, inspected graphs and
selected adapters must match before and after the owned composer runs. The
reviewed WAC binary still checks actual signatures and resource identities;
application host imports pass through to normal admission and grants.

## Test a resource-bearing package

Check that the application reads the expected embedded text and binary
resources. Test the type initializer, handled exceptions and cleanup with
a fresh activation. After a trap, fuel exhaustion or cancellation, wait for
the original activation to retire before testing a new request. An
interruption can stop the Store before managed `finally` clauses finish.
If the outcome is uncertain, recover the original request instead of
submitting it again. A restart must also respect the
[trusted-clock lease](../reference/package-admission.md#clock-leases-retries-and-fresh-admission).

To test an update, prepare two versions of the same package with different
embedded data. Capture the selected version, review the dependency graph
and remove access to the feed before compiling. Update the native lock
explicitly and review the new recipe. Check that the old signature fails
for the changed build. Run the initial version, replacement and removal
in independently approved workspaces and verify the resource from each.
The SDK lock should stay unchanged.

The installed watch fixture copies its declared random WIT from the verified
vendored SDK, then selects the existing system-random provider through
`prepare-test --consent-test-fixtures --admission signed-fixture --fixtures`.
The selected JSON is
`{"random":{"maximumOperations":16,"maximumOutputBytes":4096}}`. This
fixture grants only `bytes` when requested. It allows at most 16 operations,
eight input bytes, 4096 output bytes and five seconds. Lower positive limits
are accepted. Set `allowU64Value` to `true` inside `random` if a dependency also
needs numeric draws. Both operations share one rule and its limits, and the
output limit must then allow at least eight bytes. Seeds, output values and
unknown fields are rejected. Provider selection grants no authority. The scenario must separately
request the exact random and monotonic-clock capabilities through the normal
policy owner, bound to its service and publication. The ordinary .NET profile
keeps its original monotonic-clock selection; refusing consent leaves providers
and policy state untouched. This source-controlled test selection does not
enable other .NET entropy or runtime APIs.
