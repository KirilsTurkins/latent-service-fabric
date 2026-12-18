# Package an observed static site

For actual Angular/PrimeNG and bilingual Docusaurus examples, follow
[Serve Angular and Docusaurus sites](../how-to/serve-angular-and-docusaurus.md).

To release your existing frontend output with installed binaries and Node.js,
follow the [frontend release guide](../operations/static-release-workflow.md).
It covers organization signing, verification, OCI transfer, publication,
GET/HEAD promotion and rollback without a Rust toolchain. This page explains
the inventory and routing inputs used by that workflow.

To share eligible scripts, styles or fonts with another browser origin, use
[publication-scoped cross-origin grants](../operations/cross-origin-static-assets.md).
Public document navigation alone grants no readable asset access. CORS requires
the exact admitted publication, explicit HTTPS origins and omitted credentials;
it does not relax capsule API or document policy.

`tools/static_site.py` captures an explicit finite file map from an existing
framework build. It writes ordinary `browser-assets` package inputs and a
`static-site-v1` web manifest. Compilation, package assembly and deployment are
separate steps. Neither this adapter nor `latent package build` runs npm scripts.

The adapter accepts this closed input shape (the digest strings below must be
replaced by the SHA-256 digests of the actual observation files):

```json
{
  "formatVersion": 1,
  "profile": "static-site-input-v1",
  "name": "orders-site",
  "version": "1.0.0",
  "assets": [
    {"path": "/index.html", "source": "index.html"},
    {"path": "/assets/main.js", "source": "assets/main.js"},
    {"path": "/assets/main.css", "source": "assets/main.css"}
  ],
  "entryDocument": "/index.html",
  "directoryIndex": {"mode": "disabled", "document": "/index.html"},
  "fallback": {"mode": "spa", "document": "/index.html"},
  "excluded": ["server/main.mjs", ".env"],
  "observations": [
    {"kind": "source", "source": "source.json", "digest": "sha256:<source-observation>"},
    {"kind": "toolchain", "source": "toolchain.json", "digest": "sha256:<toolchain-observation>"},
    {"kind": "build", "source": "build.json", "digest": "sha256:<build-observation>"}
  ]
}
```

```sh
python3 tools/static_site.py --build-output target/site-build \
  --input static-site.json --output target/site-inputs
latent --output json package build \
  --source target/site-inputs/package-source.json \
  --input-root target/site-inputs \
  --sbom-inputs target/site-inputs/sbom-inputs.json \
  --output-dir target/site-package --validate-web
```

The output directory must be new and outside the build tree. Only the named
files become public; the adapter never discovers files recursively. Input paths
are relative portable paths, public paths start with `/`, and both are checked
for aliases and case collisions. Symlinks and reparse points, traversal, the
reserved `/_lsf/` namespace, unsupported media, hidden files, source maps and
obvious server/private output are rejected before writing package inputs.
Exclusions cannot also be public assets. This is an explicit publication
allowlist, not a secret scanner: review the selected bytes before signing.

The profile bounds are 252 public assets, 8 MiB per asset, 16 MiB in aggregate,
232 bytes per relative path, a 256 KiB input descriptor, and three to eight
nonempty observation files of at most 1 MiB each. Exactly one source observation
and at least one toolchain and build observation are required. Supported media
are HTML, JavaScript, CSS, JSON, XML, text, SVG, PNG, JPEG, WebP, ICO and WOFF2. Explicit
media declarations must agree with the supported extension mapping.

The web manifest is also bounded to 256 KiB. Public paths count independently
even when their content hashes match. The 252-file ceiling reserves four of the
package format's 256 layers for web/capture metadata, its SBOM and build-input
receipt. Extra custom package layers consume that same total budget. Native
admission uses the same logical asset count, with a separately bounded 256-slot
allocation allowance that is charged to retained metadata.

Count and byte-limit diagnostics identify the bound, actual value and maximum.
Reduce the complete reviewed output or use explicitly separate publications
when a limit is exceeded; the adapter never silently drops files. The maintained
generator builds and publishes a complete 250-file English/German documentation
fixture at both root and mounted paths. See the
[capacity decision](../../adr/0045-bound-larger-static-documentation-inventories.md)
for the coupled package, SBOM, memory and serving limits.

## Review budget headroom before signing

Current development capture tools add `budget` to their JSON inspection output,
with version `latent.static-site.budget.v1`. The standalone
[budget schema](../../schemas/static-site-budget.schema.json) describes this
diagnostic object. For a compact human rendering, use the same capture command
with `--format human`; it still requires a new output directory:

```sh
python3 tools/static_site.py --build-output target/site-build \
  --input static-site.json --output target/site-reviewed-inputs --format human
```

The summary identifies the capture/web/routing profiles, package name/version,
exact descriptor and manifest digests, and the operator-supplied source
observation. Each numeric capture limit includes actual usage, maximum and exact
remaining headroom. It reports public count, largest file, logical aggregate,
encoded web manifest, descriptor, paths/segments, exclusions, style identities
and observations. The five largest public assets sort by size descending, then
public path ascending for ties. No source directory is rescanned to make the
report: it uses the already bounded captured bytes and exact encoded manifest.

Every public path contributes its full size even when content digests repeat.
The separate distinct-digest byte observation describes deduplication only; it
does not reduce logical admission charges or measure a node's catalog capacity.
Generated web/capture metadata, package-source and SBOM-input byte counts are
separate from public bytes and explicitly describe capture inputs before
assembly. Framework builders may add declared dependency records to the SBOM
input afterward; final generated inventory bytes are inspected during packaging.
The standard package projection reserves four of
256 layers for metadata/SBOM inputs; added custom layers use that same ceiling.
Final generated package bytes and configured node/catalog capacity are not
observed by capture and require their own inspection/admission checks.

The JSON/human report is diagnostic output. It is excluded from
`metadata/static-observation.json`, web metadata, SBOM inputs and signed asset
bytes. Provenance remains operator supplied, with no framework build or
reproducibility claim. A failed bounded capture emits its existing error and no
complete report or package inputs. Neither successful headroom nor a zero
remaining count proves signing, admission, CSP compatibility or serving readiness.

The maintained framework and finite-generator builders save
`capture-budget.json` beside their unsigned packages and expose `captureBudget`
in `summary.json`. The current Node frontend release helper likewise emits
`capture-budget.json` and includes `captureBudget` in its preparation result
before the signing request. It binds provenance to the unchanged capture
observation bytes, rather than including this diagnostic in builder evidence.
These new helper receipts remain separate from historical alpha.5 qualification.

For the versioned Angular/PrimeNG and Docusaurus recipe, reuse
[Serve Angular and Docusaurus sites](../how-to/serve-angular-and-docusaurus.md).
It covers external scripts/styles, the reviewed WOFF2/font preparation above,
critical CSS and base handling, exact style identities and supported client
hydration. Keep its maintained examples and pinned dependencies together;
an arbitrary Angular server bundle is not a static publication recipe.

## Sitemaps and fonts

Include your generated `sitemap.xml` and sitemap index in the explicit asset
inventory. `.xml` files use exactly `application/xml`, with `nosniff`, the normal
size limits and the same GET/HEAD/conditional-response behavior as other assets.
LSF serves the admitted bytes without parsing XML or resolving entities; it does
not generate a sitemap or infer the site's public origin. Set the generator's
public URL and mounted base path before building.

For font-based PrimeIcons applications, prepare the pinned WOFF2-only stylesheet
**before** the Angular or documentation build:

```sh
npm install --save-exact primeicons@8.1.0
python3 tools/static_fonts.py --primeicons node_modules/primeicons --output src/primeicons-woff2
```

The output directory must be new. The helper preserves the icon classes and
license, replacing the font declaration with a single local WOFF2 reference.
Include `src/primeicons-woff2/primeicons.css` in Angular's `styles` list, or use
that stylesheet as a Docusaurus `customCss` input. Remove the original
`primeicons/primeicons.css` import, so the framework bundler does not emit its
WOFF, TTF and EOT alternatives. The framework can hash/copy the WOFF2 asset in
its normal build. Keep the resulting CSS, font and license in the reviewed
public inventory. This recipe targets the font-based package; SVG component
icon libraries do not need font preparation.

PrimeIcons 8.1.0 ships under the [PrimeUI licensing terms](https://primeui.dev/licenses/community),
replacing the MIT notice shipped with 7.0.0. The helper copies the package's
`LICENSE.md` verbatim to the generated `LICENSE.txt`; that notice remains part
of the published asset inventory.

Use the same prepared output for every hosting route you compare. Review
deployment-only files such as `.nojekyll` separately and list deliberate
exclusions; never enable arbitrary hidden files or silently discard referenced
fonts. The maintained generator/browser check loads an actual WOFF2 icon and
checks that no legacy font URL is requested.

Observation references retain their digest and size in private package metadata;
their contents are not copied into the public inventory. They are honestly
marked as operator supplied: capture does not attest that a compiler ran or that
its output is reproducible. The generated SBOM input inventory associates every
captured output with its exact bytes and declares incomplete dependency coverage.
Publisher and builder trust, provenance, SBOM admission and tenant publication
identity remain requirements of the existing
[package and supply-chain workflow](packaging.md).

## Choose the routing policy before signing

Editors and schema-based CI can validate `metadata/web-application.json` with
the [web application schema](../../schemas/web-application.schema.json).
It supports both a CSR entry route and a generator's empty `routes` list with
`staticRouting`. Routing fields and fallback modes are closed: SPA fallback
requires a document, while `none` forbids one. Static routing cannot accompany
a server renderer.

Also run `latent package build --validate-web` and `latent package inspect`.
Native validation checks the actual package kind, digests, asset bytes and that
each routing document names an admitted HTML asset. JSON Schema validates the
document's structure; it cannot verify those package associations or establish
publisher trust.

For Angular CSR, keep directory indexes disabled and select the admitted HTML
entry as the SPA fallback. For static-generator output, choose `redirect` with
`/index.html` as the directory-index document and `{"mode":"none"}` as fallback.
Include `/guide/index.html` explicitly to serve `/guide/`. A request to `/guide`
then redirects to `/guide/` with status 308; `/guide/missing` remains 404.

### Optional signed 404 document

Add this field to the static routing configuration for the site's own 404 page.

```json
"errorDocument": {"profile": "html-not-found-v1", "document": "/404.html"}
```

Add it to `static-site-input-v1` and include `/404.html` in the ordinary reviewed
asset map. Capture copies the same object into `staticRouting.errorDocument`.
It must name a same-publication admitted `text/html` asset with the normal
immutable digest, size and count/byte charges. Missing, non-HTML, private,
hidden, reserved, remote or malformed references fail before publication.
The profile fixes status 404 and cannot name a renderer or another publication.

This is an optional closed-contract extension, retaining `lsf.web-release.v1`
and `static-site-v1`. Omitting it preserves existing manifests and empty-miss
behavior. Older closed readers, including the retained alpha.4/alpha.5 tools,
reject the new member. Use matching beta capture, package, admission and
node tools, then recapture, resign and republish. Do not patch an existing signed
manifest. Historical release receipts and documentation remain unchanged.

Resolution remains exact signed route, exact asset, directory index, then SPA
fallback. An eligible navigation that still misses can select the 404 document;
SPA fallback continues to return its configured 200 entry before this step.
The error document's own missing/corrupt bytes cannot recurse to another fallback.
The maintained finite generator emits a styled `404.html`; the pinned realistic
Docusaurus example selects its existing generated page at root and `/docs`.
Set all error-page links/assets to the build's reviewed mount, as on other pages.

The error body requires the existing current route, tenant/publication and
browser admission. With Fetch Metadata present, both `Sec-Fetch-Mode: navigate`
and `Sec-Fetch-Dest: document` are required. Missing/unknown/partial metadata
does not qualify; with all Fetch Metadata absent, explicit positive `text/html`
Accept qualifies. `*/*` alone does not. Malformed Accept or duplicate/oversized
fields receive the normal bounded 400/431 rejection. Unsupported metadata values
retain the host's normal empty 403 rejection. Metadata is not authority:
missing non-HTML filename extensions and the site-local `/api` and `/_lsf`
namespaces cannot select an error document even with spoofed navigation fields.
Keep other API namespaces on their more-specific operator-owned API triggers;
ordinary browser fetch/script/style/image/font requests never qualify.

The response retains 404, host CSP/security headers, the selected HTML's ETag,
Content-Type and Content-Length, and uses `Cache-Control: private, no-store`.
HEAD has identical representation metadata and no body. Valid If-Match and
If-None-Match are ignored for the unsuccessful navigation: no 200, 304 or 412
upgrade is possible. Malformed preconditions are still rejected. Denied methods,
unauthorized requests, retired/revoked publications and internal read failures
keep their ordinary empty rejection responses. The host does not mutate HTML.
Shared asset-read/cache ownership remains bounded; no guest activation, renderer
heap, execution cell or per-site worker is created. Current authority is checked
again before output, including cached error bytes and HEAD.

The operator controls the host and mount in the static HTTP trigger. The signed
web manifest controls entry, directory indexes and fallback. Changing any routing
policy changes the checked manifest and package identity even when the public
asset bytes are unchanged. Do not edit routing metadata after signing.

Compared with nginx `try_files $uri $uri/ /index.html`, LSF resolves an exact
admitted route or asset, then an optional directory index, then a
navigation-qualified SPA fallback. Script, style, image and API/JSON requests
do not receive HTML fallback. There is no rewrite language, directory listing,
arbitrary filesystem root or framework development server. See the exact
[HTTP and cache contract](../immutable-browser-assets.md).

Routed aliases revalidate; immutable publication URLs retain their exact
publication identity and cache policy. A trigger update is an explicit atomic
control operation. Rollback requires a new operation selecting a currently
eligible publication. Cached bytes never restore revoked authority. Use content
hashed asset names so stale HTML cannot silently load a different version at the
same name; any intentionally retained assets must be present in the selected
publication's signed inventory.

## Build and qualify the maintained references

This section is for contributors testing LSF itself. Application delivery uses
the [frontend release guide](../operations/static-release-workflow.md) and your
organization's signing identities.

`examples/static-sites/csr` is an Angular client-only application with a home
view, a lazy `/orders/:id` route, CSS and visible A/B version markers. Its build
uses the pinned Angular compiler and linker in `examples/renderer-profile`;
the application contains no server renderer. `examples/static-sites/generator`
contains two finite pages representative of a static generator's directory
output. The generator is a conformance fixture, not a Docusaurus runtime.

On the qualified Linux toolchain, build the CLI/node and install the locked
JavaScript toolchain before running the maintained reference build:

```sh
cargo build --locked -p latent -p latentd --all-features
npm ci --prefix examples/renderer-profile --ignore-scripts --no-audit --no-fund
mkdir -p target/static-conformance
objcopy --strip-debug target/debug/latent target/static-conformance/latent
objcopy --strip-debug target/debug/latentd target/static-conformance/latentd
python3 tools/build_static_sites.py \
  --cli target/static-conformance/latent \
  --toolchain examples/renderer-profile \
  --output target/static-conformance/builds
LSF_STATIC_BUILDS="$PWD/target/static-conformance/builds" \
LSF_STATIC_FIXTURE_ROOT="$PWD/target/static-conformance/fixture" \
  cargo test --locked -p latentd --test phase3_static_fixture --all-features \
  -- --ignored --exact export_actual_static_site_fixtures
python3 tools/run_static_site_workflow.py \
  --cli target/static-conformance/latent \
  --node target/static-conformance/latentd \
  --fixture target/static-conformance/fixture \
  --toolchain examples/renderer-profile \
  --chrome "$(command -v google-chrome)" \
  > target/static-conformance/receipt.json
```

The build output directory must be new. Docker supplies the owned, pinned TLS
OCI registry; an explicitly supplied `--registry-origin` and `--registry-ca`
can select an existing test registry. The fixture exporter signs the actual
four packages using test publisher/builder keys and a finite test policy.
Export fresh evidence immediately before the workflow so its admission proof
remains current. These fixture keys and policy are local conformance inputs;
operator deployments use their own publisher, builder and tenant policy.

The build keeps source, toolchain, generated-byte and package observations
separate. It records the supplied-file assembly profile, incomplete declared
dependency coverage and `reproducibility: not-checked`. It does not claim a
hermetic or independently reproduced framework build. B explicitly retains A's
content hashed public assets in B's signed inventory so an A document already
loaded during cutover can finish loading its original scripts.

The workflow inspects and verifies every package, pushes it to OCI, pulls by
exact package digest, compares all package/evidence bytes and publishes the
pulled package. It then uses the existing `trigger` management commands and
recovers each operation receipt by operation ID. Real Chromium checks deep
links, router navigation without a document reload, refresh, lazy scripts,
CSS, CSP, missing scripts/API requests, root and `/docs` generator mounts and
canonical 308 redirects. It holds A's script request across a committed B
trigger update and proves both the completed A view and a fresh B view.

The same run performs an explicit rollback to A, switches to B again, revokes
A, rejects conditional reads of A and refuses a new rollback to revoked A.
It checks foreign publication denial and paginates the actual audit API to
associate committed operations with exact static identities. Initial, dormant
and final node inventories retain zero granted cells, active activations and
compiled images; request owners return to baseline and the actual node joins
its HTTP, asset, compiler and control owners during shutdown. Cold and warm
request timings are bounded observations, not throughput or CDN benchmarks.
The [retained local qualification](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/evidence/static-site-local-2026-09-22.json)
records Chromium 153, 73 actual CLI processes, ten committed static operations
across 15 audit pages, and the exact CLI/node and package digests. The CI receipt
is produced independently from its checked-out source and built executables.

CI runs this workflow inside the existing conditional renderer/browser job
and retains `static-site-receipt.json` with the other delivery receipts. The
adapter's adversarial tests and the real HTTP tests additionally cover path
aliases, private outputs, symlinks, saturation, corrupt assets, revocation
between selection and delivery and blocking-read ownership during shutdown.

For an unconfigured or denied navigation, the node sends an empty, uncached
403 or 404. Chromium can replace that response with its own privileged error
document. The browser oracle checks the origin status, zero content length and
cache policy separately from that document's identity; the bounded HTTP client
checks the actual origin body. The same required lane runs controlled Chromium
vectors that reject nonempty origin errors, incorrect status, cacheable errors
and missing zero-length framing. These vectors validate the oracle; the signed
publication workflow supplies the real-node evidence.

The signed workflow also has a physical corruption vector for its configured
404 asset. Immediately after the stopped restore, before that asset first
enters the verified HTTP cache, the harness changes one byte in the active
restored installation's original digest-addressed blob. It requires empty,
uncached GET and HEAD 502 responses and checks Chromium's origin framing and
error-document identity. The fixed signed bytes are restored through the held
original inode in `finally`, including when the campaign is cancelled. GET and
HEAD must then select the original signed 404 representation again. Normal
guide delivery, request-owner retirement and conservative catalog accounting
remain checked; corruption never authorizes a renderer or fallback document.
The two documentation publications each retain all 250 captured assets under
the unchanged 252-asset ceiling. Their receipt labels these counts as signed
fixture inventory, alongside actual node ownership and catalog observations;
it does not report physical cache allocation or a throughput benchmark.

## Apply a static publication and recover an operation

After verifying and publishing your signed package, put the returned exact
publication ID into a trigger such as:

```yaml
apiVersion: latent.dev/v1alpha1
kind: HttpTrigger
metadata:
  name: orders-get
  tenant: customer-a
spec:
  target:
    kind: static-web
    publication: publication:sha256:<admitted-publication-id>
  configuration:
    profile: static-site-v1
    scheme: https
    host: customer-a.example.com
    path: /
    pathMatch: prefix
    method: GET
```

Save the reviewed manifest as `orders-get.yaml`. Set `OperatorConfig` to
the [private CLI configuration](../reference/operator-cli.md#credentials-and-limits)
for the tenant operator. Read the current trigger before applying a change.

```sh
latent --config "$OperatorConfig" --output json trigger get orders-get
```

Set `TriggerGeneration` to `data.trigger.generation` and `StateVersion` to
`data.stateVersion`. For a confirmed absent trigger use generation zero and
the state version from the same observation. A failed connection is not an
absence observation. Choose a fresh `OperationId` and retain it with those
values.

```sh
latent --config "$OperatorConfig" --output json trigger apply orders-get.yaml \
  --operation-id "$OperationId" --expected-generation "$TriggerGeneration" \
  --expected-state-version "$StateVersion"
latent --config "$OperatorConfig" --output json trigger operation "$OperationId"
```

Create a separate named HEAD trigger with
`method: HEAD` when HEAD is required; unrelated application triggers do not
inherit GET behavior. For the generator mounted at `/docs`, build its public
links with that mount and use `path: /docs` with `pathMatch: prefix`.

If a connection fails after submission, query the original operation ID before
deciding whether to retry. A cutover changes the exact publication in a new
trigger operation using current preconditions. Rollback follows the same
procedure and selects a still-eligible prior publication; a revoked publication
must remain denied even when its bytes are cached. Inspect the returned target,
trigger generation, publication, web manifest and asset digests before treating
the operation as complete.
