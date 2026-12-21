# ADR-0041: Publish single-source, version-bound documentation

## Status

Accepted under [#346](https://github.com/KirilsTurkins/latent-service-fabric/issues/346).
The decision covers Docusaurus, source ownership, exact links, bounded asset
handling and supported base paths. Check the [publication workflow](../.github/workflows/docs-pages.yml)
and [release procedure](../docs/operations/native-release-promotion.md)
for the current permissions and deployment sequence.

## Scope

The [documentation site](../website/README.md) shares its sources with the
repository. Maintainers review setup, application and operator paths alongside
the corresponding implementation. Published versions retain their own commands,
examples and diagrams.

## Authoritative locations

| Material | Owner and location |
| --- | --- |
| Website application, dependencies, plugins and tests | Independent TypeScript/Docusaurus package in `website/`, with its own exact npm lock |
| Current prose | Existing `docs/`; optional reviewed `.mdx` only when interaction is needed |
| Main docs presentation | Exactly one main docs plugin reading `../docs` directly, with Start/Learn/How-to/Reference/Understand/Contribute sidebars |
| Decisions | Existing `adr/`, presented by a separate labelled docs-plugin instance; acceptance of an ADR is not feature availability |
| Runnable sources | Their owning SDK/application/example projects; never replacement implementations inside the website |
| Scenario registration | `examples/guides/`, reserved for #351/#357; registration references full owning sources, not pasted six-language copies |
| Normative contracts | Existing WIT, Protobuf and product schema directories; website JSON schemas govern documentation metadata only |
| Generated local data | `website/.docusaurus`, `.generated`, `build` and `node_modules`, ignored and never source branches' published content |

Markdown paths remain valid in the checkout. No current or historical document,
benchmark payload or evidence byte is moved or rewritten for compilation.
The repository and its published site share one authoring path. The retired
Wiki has no separate writer, public archive or redirect requirement.

The compiler uses Docusaurus's experimental `markdown.format: 'detect'`: `.md`
is CommonMark/GFM-compatible prose, `.mdx` is executable MDX. The pinned compiler
must build the actual corpus and fixtures, including tables, fences, Unicode,
HTML/details, anchors and diagrams. Experimental support is a tested dependency,
not an assertion of universal GitHub Markdown equivalence. Unsupported syntax
fails with its source location; do not hide warnings by broadly disabling checks.

## Routes and source boundaries

The main plugin publishes current documents below `/docs/`; decisions live below
`/decisions/`. Paths and ADR numbers remain stable; case, ambiguous routes,
missing targets and anchors are validated. The repository-link plugin resolves
relative links against the owning source, never a duplicated prose tree.
Published documents become site routes. SDK/source/WIT/schema/evidence links
become exact commit-pinned repository links, not public copies of those trees.
Existing explicitly historical source identities stay historical.

The resolver rejects escapes beyond the repository, encoded separators, missing
or wrongly cased targets, unsafe schemes and symlinks/reparse escapes. No remote
include, arbitrary source import or signing/credential material is copied by a
Markdown link. Only individually approved, bounded illustrations/downloads are
copied; unapproved ordinary source links remain repository links. Global brand
assets belong to `website/static/brand`; documentation illustrations belong to
the associated content snapshot. Project base path and custom-domain root are
separate tested build configurations, not deployment claims.

## Versions and one publishing authority

The [Pages workflow](../.github/workflows/docs-pages.yml) runs from
`release`. Its normal input is a complete site from successful push CI
on an exact reviewed `development` commit. The same workflow controls
recovery to a previously published artifact. A tag or pull request cannot
publish a second site independently.
Each [retained snapshot](../docs/development/website-versions.md) binds
the verified runtime, documentation and example source identities.
Deployment requires protected environment approval, exact reviewed source/run
identity and only the publisher job's necessary Pages/OIDC permissions. PR
builds have no publishing credentials, no privileged PR execution and no writes
to a trusted publication cache.

The snapshot command creates the content, sidebar, asset, example and
manifest trees together. Each immutable manifest names the documentation source commit, exact
runtime/profile compatibility, example source commits/hashes, illustration
hashes, source/edit URL commit and correction provenance. Released snapshots
come from the existing release, never relabelled development. A released page
may read only its registered versioned examples and illustrations: missing
version data fails, never falls back to current SDK code. Global brand changes
are the deliberately separate shared exception. Corrections retain the original
runtime/example identity and record a reviewed correction commit; changed
example semantics require renewed qualification, not just a prose patch.

Keep development guides clearly labelled. Freeze a release snapshot only
after the runtime tag and its exact source are known. Check the version
switch and the deployed source identity after publication.

## Finite coverage and authoring review

[The coverage index](../website/content/coverage.json) relates supported tasks
to the relevant guides, source files, tests and reviewers. Its schema and tests
reject duplicate entries, missing paths and inconsistent completion claims.
A page reference alone cannot establish that a reader completed a task.

Each practical guide must contain: reader outcome, supported version/profile,
prerequisite tools and authority, complete example source, copyable commands,
expected observations, meaningful failure cases, cleanup, deeper reference and
actual validation level. Review separately checks retained activation IDs,
uncertainty, cancellation versus completed cleanup, overload and finite resource
ownership where applicable. Reference-only pages and source extraction are not
runnable-guide evidence. Test doubles are not real-node qualification.

The normal coverage check validates truthful structure and references. The
separate acceptance mode rejects pending human reviews or missing execution
evidence; file/page existence cannot promote a row. #237 and the named content
owners supply command walkthroughs and version-bound evidence; the parent reviews
the finite matrix. Automated Markdown compilation does not replace pedagogy,
visual/accessibility review or actual product tests.

## Execution, interfaces and maintenance

Website install/check/test/build commands neither invoke Cargo nor execute SDKs,
start nodes/registries, fetch includes or use deployment credentials. They read
existing content as data. Site configuration, local plugins, dependencies and
MDX are reviewed executable build inputs, not a sandbox for hostile authors.
The repository input index stays in server-only plugin closures: Docusaurus
serializes site configuration into browser code, so private paths and complete
source inventories must never be plugin-option data in that configuration.
The snippet extractor accepts an exact source manifest, a permitted path
and a bounded named region. It returns display text with verification
metadata. Accessible controls select languages and copy the matching example.
Search and navigation use page and version metadata.

Scoped website CI checks generated paths, source fixtures, security inventory
and the built site. A documentation change must still pass the applicable
repository and security checks.

Framework and plugin updates require exact pins, upstream identity review,
dependency audit, corpus builds and path, MDX and base-path tests. Guide owners
maintain walkthroughs. The site checks cover search, accessibility, version
snapshots, publication and rollback.

## Rejected alternatives

- A root npm workspace would couple website dependencies/commands to SDK and
  Angular qualification; `apps/website` would blur runtime application ownership.
- An independently edited `website/docs` would create competing product prose.
- A wholesale Wiki branch merge would import duplicate instructions and a
  second publishing path.
- Copying repository roots would publish private fixtures/signing material and
  unbounded benchmark archives. Links are not authority to copy them.
- A manually maintained six-language paste library would drift from owning
  sources and conceal language-specific lifetime and transport contracts.

## References

- [Existing CI profiles](../docs/development/ci-profiles.md), [SVG convention](../docs/svg-style.md), [SDK boundary](../sdk/README.md).
- [Docusaurus docs plugin](https://docusaurus.io/docs/api/plugins/@docusaurus/plugin-content-docs), [Markdown modes](https://docusaurus.io/docs/markdown-features), [versioning](https://docusaurus.io/docs/versioning), [deployment](https://docusaurus.io/docs/deployment).
