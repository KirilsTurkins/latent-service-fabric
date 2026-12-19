# RFC-0010 · Small application projects

Accepted in [ADR-0066](../adr/0066-keep-generated-inputs-outside-applications.md) for [developer experience](https://github.com/KirilsTurkins/latent-service-fabric/milestone/13), 2026-12-18.

## Summary and motivation

An application author should be able to review a service name, a handler and
tests without learning how the runtime is packaged. In the 0.1.0-beta.0
greetings, 437 of 454 Java files and 72 of 88 C files belonged to the SDK.
Each new checkout repeated those public inputs and the build snapshot.

## First session

The installed command is `lsf`. After the platform prerequisites, one verified
user-local installation supplies the command. The first two LSF invocations
are `lsf new hello --lang java` and, inside `hello`, `lsf run`. Installing
a launcher, downloading tools, creating a private host, trusting a recipe
and granting test fixture consent are distinct decisions. Display the purpose
and duration before each prompt. No required prompt contains a digest.

On Linux use the local supported helper. On Windows the CLI provisions an
owned WSL2 distribution with permission. Remote SSH or a devcontainer is an
explicit target. Both shells discover the application and private workspace
again. A client-only application does not install a build node. A persistent
Linux service goes through the native installation and operator path.

1. Read the actual typed greeting. Change its text in the handler.
2. Run `lsf test`. The unchanged expected value now fails. Edit the expectation
   in `tests/cases.toml`, rerun and inspect `git diff`.
3. Commit the source, native inputs, test file, `lsf.toml` and `lsf.lock`.
   Reopen in another terminal. A teammate can run the same checkout using
   their own verified tools and new local decisions.
4. A library change needs an explicit resolution and review. A frozen build
   must leave both native and application pins unchanged. A disconnected
   transfer must contain the selected objects, policies and notices.
5. `lsf stop` retains an owned workspace. `lsf clean` needs explicit consent
   to remove disposable resources. Neither action can target production.

## Detailed contract

| Input | Owner and effect |
| --- | --- |
| `lsf.toml` | Author-owned TOML, format 1. A standalone capsule needs a name and language. A workspace lists members, while a static site needs a name and output directory. The [editor schema](../schemas/lsf-project.schema.json) describes the shape. The parser also enforces portable names, closed tables, non-overlap, bounded UTF-8 and safe paths. |
| `lsf.lock` | Generated TOML, format 1. Exact signed archive and inventory roots, template digest, source, ABI, runtime and release provenance. A default lock is bounded to 2 KiB. An SDK can be shared only through a matching verified product. |
| Native files | Package manifests, meaningful native locks and intentional resources are ordinary source. No compiler path or trust flag belongs here. |
| Interface | A named preset selects WIT, its platform packages and adapter. Deliberate custom WIT is author-owned. [ADR-0003](../adr/0003-use-wit-as-the-capsule-contract-authority.md) governs both paths. |
| Application tests | Typed inputs and expected results compile into the established scenario engine. Inherited runtime denials and recovery checks remain required. |
| Generated inputs | The private tree contains the expanded project, capsule, SDK, WIT, tests and transaction companion. Its exact bytes remain observable to the existing validators. |
| Local state | Installer receipts, backend, port, user, trust, deployment journal, credentials, test signatures and mutable compiler caches remain private. |

Application fields override versioned defaults. A workspace can supply an
otherwise absent value. An explicit conflict fails. The lock constrains the
selected template and tools. Backend settings cannot override those inputs.
A release tag commit identifies the promotion. The selected developer
revision identifies the build. They can differ.

## Compatibility and failure semantics

Existing `latent-dev dev` and `latent` commands retain their formats.
`latent-dev app` is the same command implementation used by `lsf`. A legacy
snapshot can be inspected or migrated explicitly. Discovery stops at Git
boundaries and refuses competing descriptors. Reading a clone cannot fetch
or run tools. Interrupted setup retains its reservation. An uncertain
operation is looked up by its original identity before another dispatch.
Only an owned, disposable and explicitly selected test target may receive
test authority. Trust of a publisher, a project, new executable inputs,
network access and deployment remain separate.

## Allocation, alternatives and validation

The toolkit contains one private content pool per authenticated product.
Every application still verifies its logical file set. The compiler receives
isolated bytes so writes cannot mutate another project. A handler edit
changes the source identity and signed admission, while leaving recipe trust
and the portable lock alone. See [the decision](../adr/0066-keep-generated-inputs-outside-applications.md)
for alternatives and the per-project limits.

Use the small C handler and the signed Java application first. Prove an
actual response, a failing assertion, an approved edit, a separate absolute
path and cold restore. Repeat with all maintained adapters. A template
expansion test qualifies only the input model. Installed-host qualification
must independently cover launch, compilation, admission, node responses,
resource use, cancellation, restore and recovery. The [integrated gate](https://github.com/KirilsTurkins/latent-service-fabric/issues/2546)
owns that decision.
