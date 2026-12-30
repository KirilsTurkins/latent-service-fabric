# Website development and validation

## Outcome and supported boundary

Build the current repository documentation as a static Docusaurus site without
building Rust, executing SDKs, starting an LSF node or obtaining deployment
credentials. This implements the publication model selected in
[ADR-0041](../../adr/0041-publish-single-source-version-bound-documentation.md).
Website checks cover the rendered documentation; SDK execution and native
runtime qualification retain their separate source-bound results.

```mermaid
flowchart TD
  Source["docs/ and adr/"] --> Validation["Bounded source and link checks"]
  Validation --> Output["Static website output"]
  Output --> Reader["Reader browser"]
```

The main docs plugin reads `../docs` directly from `website/`; decisions use a
separate `../adr` plugin. There is no edited `website/docs` copy. Edit the current guides in those source directories and preserve
the recorded files of frozen releases. The Wiki and its publishers are
disabled. For a failed deployment, follow the
[protected publication procedure](website-publication.md).

## Toolchain and installation

The site and framework example pin the maintained `html-minifier` package
under the name requested by Docusaurus and html-webpack-plugin. The build
[preload](../../website/toolchain/html-minifier.mjs) lets those CommonJS
consumers use its ES module entry point on Node 24. Use the repository
build commands so both consumers receive the same entry point.

Use Node **24.22.3**, Python **3.11 or newer**, and the repository-prepared
npm **12.2.3** bundle. These website pins do not change the SDK or
Angular qualification profiles. [The private package](../../website/package.json),
[lock](../../website/package-lock.json) and
[reviewed identities](../../website/content/toolchain.json) are isolated from
root Cargo and SDK manifests. Docusaurus 3.10.2, React 19.3.1 and TypeScript 7.1.2
are exact pins, not floating recommendations. There is no root npm workspace.

The [package manager inputs](../../website/toolchain/source.json) define
`npm-12.2.3-lsf-bundle-v11`. Preparation verifies 16 registry archives
and four local change descriptions before writing deterministic TARs
under `target/`. It executes no downloaded code. The toolchain lock
authenticates the whole npm archive. The website and framework locks
select the same reviewed HTTP cache, braces and deepmerge sources.

Use this npm distribution for existing projects. It omits the interactive
project initializer and its template evaluator. The command `npm init` exits
with an error before writing a project or executing a generator.

The bundle uses upstream glob 15.0.20 and minimatch 11.0.31. The two
npm workspace and package metadata helpers still declare glob 14. The
toolchain checks their declared ranges and the exact glob override.
Tests exercise workspace matching, manual page discovery and cancellation
in synchronous, asynchronous and iterator calls. Pattern expansion
beyond its limit raises an error. For a hidden workspace, list its
directory explicitly. A recursive pattern such as `**/.*` must not
silently add a workspace. The [consumer changes](../../website/toolchain/repairs/npm-consumers.json)
preserve this rule and adapt npm tools to the tar 8.2.3 stream API.

Preparation verifies the dependencies of all 13 selected packages,
including scoped packages. The matcher uses brace-expansion 5.1.6
and the existing balanced-match 4.0.4. The selector parser uses
util-deprecate 1.0.2. All installed packages remain in advisory
scanning. The website and framework inventories also
pin tinypool 2.2.0, source-map-js 1.3.0, postcss-selector-parser 7.2.1 and KaTeX
0.19.1, including transitive copies, for the October 2026 advisory fixes. Current
website overrides also pin serialize-javascript 7.1.5, launch-editor 2.14.2 and
follow-redirects 1.16.3 and qs 6.17.2. The source/lock and authenticated distribution records
own the exact graph; older build receipts keep their v4 identity.
This is not an upstream npm release. The [toolchain instructions](../../website/README.md)
describe offline inputs and the explicit maintainer-only refresh path.

From the repository checkout in a POSIX shell:

```text
cd website
node --version
python3 toolchain/prepare.py
npm ci --prefix toolchain --ignore-scripts --no-audit --no-fund
node scripts/check-package-manager.mjs
export PATH="$PWD/toolchain/node_modules/.bin:$PATH"
npm --version
npm ci --ignore-scripts --no-audit --no-fund
npm run check
npm test
npm run build
npm run build:root
```

The checked-in `.npmrc` also disables dependency lifecycle scripts, requires the
engine versions, and bounds npm fetches to one retry and 60 seconds per request.
Use `npm ci`, not a fresh unlocked install, for verification. Framework build
code still executes when explicitly invoked: lifecycle-script suppression is
not a dependency sandbox. The checked-in package intentionally does not declare
`type: module`; the pinned Docusaurus generated webpack registry expects that
package boundary. Local plugins/scripts remain explicit `.mjs`, and application
configuration/pages use TypeScript.

The first production output is `website/build/project/`, configured for
`https://kirilsturkins.github.io/latent-service-fabric/`. The second is
`website/build/root/`, configured for the reserved example origin
`https://docs.example.invalid/`. Both are **local configurations**, not claims
that either deployment or custom domain exists. The wrapper accepts only these
fixed output locations, uses two SSR tasks/worker threads, a 4 GiB Node heap
ceiling and a ten-minute production-build deadline. It terminates the owned
process tree on timeout. The server is static output, not an LSF execution host.

For a live authoring preview:

```text
npm run start
```

It listens only on `127.0.0.1:3000`; stop it with Ctrl+C. The source/route/asset
inventory is a startup snapshot: restart the preview after adding files,
changing routes/anchors, changing asset registration or dependencies. A fresh
production build, not hot reload, is the acceptance check.

## Actual built-site tests

Install the exact browser associated with the locked Playwright package, then
test both completed production outputs:

```text
npm run browser:install
npm run test:build
npm run test:theme
npm run test:examples
npm run test:versions
npm run test:discovery
```

Browser installation and `test:build` each have a three-minute deadline.
Theme, example and discovery checks each have five minutes. Version checks
have ten minutes. A timeout fails the check. Browser files stay in
`website/.generated/browsers` and a normal site build leaves them alone.

Run all five suites before publishing. Each checks the source revision,
document and version inventory, public scripts and copied assets before
serving either build on loopback. Private build paths in public JavaScript
fail validation.

| Suite | Coverage |
| --- | --- |
| `test:build` | All pages, local links, anchors, commit-pinned edit and source links, embedded examples and search indexes. Chromium checks nested reloads, SVGs, Mermaid, a narrow viewport and a 404 for an unknown page. |
| `test:theme` | Layouts, diagrams and assets in light and dark modes. |
| `test:examples` | Rendered examples, language selection and copying source. |
| `test:versions` | The published version menu and a separate build with synthetic snapshots. |
| `test:discovery` | Search indexes checked against the rendered HTML, keyboard navigation, setup downloads and desktop and mobile accessibility. |

Unexpected external browser requests and JavaScript errors fail the check.
Docusaurus serializes its
configuration: the private input index is held in server-only closures, not
serializable plugin options. A public input fingerprint invalidates compiler
caches when revisions, document bytes/routes, approved assets or base paths change.

`website/.generated/build-evidence.json` retains compact counts, source SHA,
dirty flag and base paths. Each output has `site-manifest.json` with page and
approved-asset hashes. Hashes describe checked-out bytes, not rewritten or
normalized historical content. A dirty local build is labelled and is not exact
commit publication evidence; final publishing must require a clean bound source
and the recorded snapshot identities.
Small `project-home.png`, `project-mobile.png`, `root-home.png` and
`root-mobile.png` screenshots remain under `.generated/` for visual inspection.

Generated dependencies/output remain under ignored `website/node_modules`,
`.docusaurus`, `.generated` and `build`. Stop the preview before cleaning only
those website-local generated directories. Do not clean repository source,
another worktree, root `target`, SDK build trees or benchmark evidence as part of
website maintenance.

## Markdown, links and approved assets

Current navigation groups pages by the reader's task. Start contains setup;
Learn contains capsule, client and web walkthroughs; How-to contains development
and operator tasks; Reference contains command, language profile and protocol
details. Each uses collapsible subsections defined in
[`navigation.mjs`](../../website/lib/navigation.mjs). OS differences belong inside
the relevant guide. Language implementations share selectable examples in the
capsule guide; compiler integration recipes belong in the language profile
subsection. Contribute remains for work on LSF itself.

The same navigation builder creates current and newly frozen sidebars. Tests
check that every published document belongs exactly once, the first application
path stays ordered, and the six compiler profiles do not duplicate the learning
path. Existing frozen release sidebars remain unchanged.

Registered example markers in Markdown render the reviewed `CodeExample`
component with its shared language selector. Ordinary Markdown prose stays
inert. Use registered scenarios from `examples/guides/`; extraction checks the
selected source, language and region with finite byte/line bounds. Keep the
implementation in its owning SDK or example. Historical pages use their frozen
example bundle and cannot fall back to the current SDK source.

For a long setup script, place `<!-- lsf-download: setup-name.ps1 -->` immediately
before its PowerShell fence, or use `.sh` with Bash and `.py` with Python. The
site offers a download and a collapsed source view, both from that same fence.
It does not execute the script. Keep the short invocation and expected outcome
visible in the guide.

The actual pinned compiler's `format: detect` distinguishes CommonMark/GFM `.md`
from interactive `.mdx`. Upstream describes CommonMark detection as experimental;
the fixture suite tests its actual behavior instead of assuming GitHub rendering
equivalence. Tables, fenced code, details/HTML, Unicode, headings and Mermaid
syntax have compiler fixtures; the production build covers the entire current
non-Wiki docs and ADR corpus. Source bytes are not bulk-converted to MDX.

Supported front matter uses safe YAML parsing. IDs/slugs are collision-checked;
front matter cannot change a file's execution mode. Draft/hidden/custom-edit
overrides require an explicit publication-contract extension instead of silently
evading the page inventory. Literal HTML/MDX URLs pass the same resolver as
Markdown links. MDX imports are restricted to reviewed site components and theme
components, with direct traversal/linked-file checks. MDX, site code, plugins
and dependencies are nevertheless **reviewed executable build inputs**, not
hostile-author sandboxes. The plugin never fetches remote includes or executes
owning SDK examples to fill a page.

Relative links resolve from the original source path. Published docs and ADRs
map to site routes; other tracked files/directories map to the exact source
commit on GitHub. Current repository Markdown anchors and source line anchors
are checked locally. Explicit historical commit URLs remain historical; external
URL availability is not asserted by the local checker. Case mismatches, missing
targets, ambiguous routes, unsafe URL schemes, encoded path separators and
repository escapes fail.

[Asset registration](../../website/content/assets.json) permits only explicit
bounded SVG illustrations/global brand files and bounded text/JSON downloads in
approved documentation-asset paths. No repository root, SDK tree, private
fixture, signing material or benchmark archive is copied. Registered SVGs are
copied byte-for-byte. Their checked URLs become literal image attributes
rather than webpack resolving a project-prefixed URL as a filesystem path;
broken-link/image errors stay enabled and real built-image loading is tested.
Approved file hyperlinks use Docusaurus's static `pathname://` marker only after
local resolution and approval, avoiding router-added trailing slashes. Authored
markers cannot bypass preflight; the built-output checker still verifies every
static target and copied byte. Mixed image/download references have a fixture.
Global brand assets live under `website/static/brand` and use a channel-independent
route; version-associated illustrations use the content channel and byte hash.
The brand directory is not implicitly copied. Current diagrams and immutable
release copies are recorded in the [illustration inventory](../assets/illustrations.json).

## Check coverage

The [coverage inventory](../../website/content/coverage.json) maps the required outcomes to pages, sources and executable checks. Run the acceptance check after changing those routes.

```text
npm run coverage:acceptance
```

Keep each outcome tied to its actual workflow. A page with a valid link can still describe a command that no longer exists.

## Maintained interfaces and publication

Repository CI selects the maintained website validation profile and retains
full validation for unknown source. Generated-directory exclusions are scoped;
they do not exempt website source from validation. The website manifest and
lock are included in the SDK/ecosystem security inventory. Follow the
[protected publication and rollback procedure](website-publication.md) after a
successful development push. A local preview does not establish public delivery.

## Dependency update and failure ownership

@KirilsTurkins owns framework/plugin upgrades and review. Verify official
registry/upstream identities, update exact pins and the isolated lock in a PR,
then run the complete commands above plus fresh npm/OSV checks of every locked
dependency. No automatic dependency
merge or workflow approval is added. Three narrow reviewed overrides remove
actual lodash-es, serialize-javascript and SockJS/uuid advisory matches; the
toolchain record names their exact upstream commits and compatibility rationale.
They are patched dependencies, not advisory suppressions. The install/runtime
API fixtures and real production build must continue to pass when retiring them.

Missing files/anchors or asset approval fail preflight with their original source
path. Compiler errors remain visible and must be fixed in owned code or reported
as migration incompatibilities; do not rewrite frozen content to hide them.
Browser installation failure is distinct from a passing compiler test. No live
Pages deployment, released snapshot, full guide acceptance, or Linux-host result
is inferred from local Windows success.
