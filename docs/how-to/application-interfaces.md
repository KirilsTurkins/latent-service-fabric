# Give a capsule its own API

Start in a [small application](small-application-projects.md). Use one
versioned identity for each public interface. If the tenant is `shop`, its
own packages begin with `shop:`. Renaming a package across that boundary
also changes the service identity and requires a fresh review.

## Start without the tutorial

```sh
lsf new pricing --lang java --template blank --package shop:pricing
cd pricing
lsf run Mira
lsf api add quote --arg items:u32 --arg express:bool --returns u32
lsf api add quote --arg items:u32 --arg express:bool --returns u32 --apply
lsf api inspect
lsf invoke --operation quote 42 true
lsf test quote-example
```

The first call echoes `Mira`. The added handler returns the first argument
of the selected result type, so the example returns `42`. Replace that body
with your calculation. If no argument matches, the starter returns a small
constant. The preview lists every affected file. Repeat with `--apply` to
add the method and its test. A name conflict leaves the existing method
alone. With a terminal, `lsf api add` prompts for the signature.

The same steps work with `--lang rust`, `c`, `typescript`, `go` or `dotnet`.
For an existing greeting use `lsf api name --package shop:pricing --apply`
to keep the greeting and change its public identity. When there is more
than one method, select it explicitly. An argument can be a string, a
boolean or an unsigned 32-bit integer. Each operation has a typed success
and a string error. The advanced compiler workflow remains available for
other shapes, providers and transaction interfaces.

| Language | Edit in a new project | Success and declared error |
| --- | --- | --- |
| Rust | `src/lib.rs` | Return `Ok` or `Err` |
| C | `src/main.c` | Complete the reply exactly once |
| TypeScript | `src/main.ts` | Return the value or throw the declared string |
| Go | `src/greeting/greeting.go` | Return a value and a Go error |
| Java | `src/app/Handler.java` | Return `Result.ok` or `Result.err` |
| C# | `src/Main.cs` | Return `Result<T, string>.Ok` or `Err` |

C receives a borrowed UTF-8 byte view. It is valid only during the call.
`lsf_join` copies the prefix, bounded view and suffix into one result of at
most 65,536 bytes. `lsf_error` completes a declared error. `lsf_u32` and
`lsf_bool` complete the respective scalar replies. Do not retain, free or
return the borrowed pointer. The generated bridge releases the input and
transfers the output to the component. Keep the `lsf/` include tree reserved.

## Change a contract deliberately

```sh
lsf api export original.wit --apply
lsf api export api.wit --use --apply
lsf api diff --against original.wit --exact --json
lsf api inspect --wit
```

Export writes only the selected application package. `--use` makes the WIT
file authoritative. For an existing file use `lsf api use api.wit --apply`.
The compact adapter accepts the versioned `api` interface and `service`
world with the signatures above. The selected language supplies its own
runtime imports. Imported host interfaces cannot be added by editing a
method. The private projection includes the locked supporting packages.
`lsf api inline --apply` moves the supported signatures back into `lsf.toml`
and leaves the WIT file untouched. Review or remove that copy yourself.

Run `lsf api inspect` to see the selected version, arguments, reply and
error types, asynchronous operations and required runtime imports. The
installed resolver reads the whole world, so even a counter's `scan` export
appears when the starter has no scan case. For a method such as `unit-price`
the handler name is `unit_price` in C and Rust, `unitPrice` in Java and
TypeScript, and `UnitPrice` in Go and C#. Use `--wit` for the definition.

The compatibility command compares the current world with the supplied
older WIT or project directory using the packaging resolver. Look at
identity, arguments, result types, import changes and affected tests before
upgrading consumers. An unsupported comparison cannot certify compatibility.
`--exact --json` includes the package lock and contract metadata.

## Check a change

Edit `tests/cases.toml` and run `lsf test`. An example case looks like this.

```toml
[[case]]
name = "priority"
operation = "quote"
args = [7, true]
returns = 7
```

Use `error = "message"` for a declared error. Put a larger text argument
under `tests/data/` and reference it as `args = [{ file = "tests/data/long.txt" }]`.
Each file must be UTF-8 and at most 1 MiB. Prefer a short case name that
you can pass to `lsf test`. The report names the source and reproduction
command. The node observer compares the reply from that call. It never
reissues an invocation to obtain a diff. Use `lsf test --raw --json` locally
for typed replies up to 8 KiB. Keep sensitive payloads out of test logs.

### Test the built component locally

For a standalone application without provider grants, the installed Linux
or Windows launcher can run a supported case on the local Wasmtime test
host. A Windows build still uses its managed WSL2 compiler. For example,
from a C shipping project, run the following commands.

```bash
lsf test --list
lsf review --portable
lsf test --portable shipping-0
lsf test
```

Portable execution requires separate consent for this exact revision.
The host checks the compiled component, manifest and contracts without
deploying to a node. Unsupported cases cannot pass. Add `--raw --json`
to inspect the bounded typed result locally. Use the final command
to check real node admission and deployment before packaging. Stateful
tests, provider grants, sites, workspaces and remote builds require the
corresponding node workflow.

### Run language unit tests

Rust and Go handlers can run ordinary unit tests with `lsf test --native`.
This separate decision permits the exact reviewed code to run under the
Linux workspace account outside WebAssembly. Use a disposable backend and
review the sources first. The command uses the selected Cargo or Go tools
and private build directories. Run `lsf test` for the separate node checks.

## Work in an editor

Preview `lsf editor --tasks`. Run `lsf editor --tasks --apply` to produce a
private VS Code workspace. Open the reported path in an editor you trust.
It includes optional process tasks using the same installed `lsf` command.
It contains no saved approvals. If your TOML editor supports JSON Schema,
associate `lsf.toml` with `lsf-project.schema.json` beside the private
workspace file. The schema covers applications, workspaces and sites.
Use `lsf validate` for the installed profile and project path checks on a
capsule. Language service settings point at the
application, private include paths, type declarations, JDK source path,
.NET references, Cargo crate or Go module as appropriate. Editor tools are
optional. Opening the folder cannot install tools or authorize a build.

For exact generated types, run `lsf editor --prepare` to preview the
additional decisions. With `--prepare --apply`, the selected guest tools
operate on an isolated copy with external network access disabled.
C receives the selected WIT headers. TypeScript gets generated declarations
and local call types. Java gets a classpath and generated APIs. The C#
design project gets the selected facades and compile references. Go uses
a private workspace for generated packages and the SDK runtime. Rust uses
the native Cargo project. Use `--member NAME` inside a shared workspace.
Remote preparation still needs explicit backend approval. No test node or
production credential is required for generating these files.

Use `lsf editor check` to detect a stale view. Preview the changes with
`lsf editor refresh` and apply them with `lsf editor refresh --apply`.
A handler edit reuses prepared declarations. If the interface,
SDK or dependency lock changed, repeat `--prepare --apply`. Review the
compiler location in the original handler on failure. For tools that
need local discovery, `--link --apply` can add a
`.clangd` or `tsconfig.json` pointer when that file is absent. Leave the
pointer out of Git. Existing user settings are preserved. Run
`lsf editor clean --apply` to remove the owned files. Edited files block
cleanup so you can keep your changes.

### TypeScript project settings

You can keep a `tsconfig.json` with comments at the project root. For example,
`{"compilerOptions":{"noUncheckedIndexedAccess":true,"noImplicitReturns":true}}`
applies both checks to the guest build and private editor project. You can
also set `exactOptionalPropertyTypes`, `noImplicitOverride`,
`noFallthroughCasesInSwitch`, `noPropertyAccessFromIndexSignature`,
`noUnusedLocals`, `noUnusedParameters`, `allowUnreachableCode`,
`allowUnusedLabels`, `noUncheckedSideEffectImports` and
`forceConsistentCasingInFileNames`. Use boolean values.

The selected compiler uses strict ES2022, ESNext modules, Bundler resolution,
the ES2022 library, no ambient types and no emit. An explicit `include` must
cover the source directory. Keep other editor preferences in a separate
configuration. LSF names unsupported options before compiling. It never
follows an application `extends` path or changes the application file. Use
static imports for the reserved `@lsf/` modules. The selected SDK supplies
their declarations and runtime. A package, npm alias or `paths` override
cannot replace them.

### C# project settings

The packaged compiler builds the capsule on the Linux backend. To use
Roslyn locally, open `Application.csproj` beside `application.code-workspace`
with a C# language service that supports .NET 10. Run
`lsf editor --prepare --apply` first to include generated types and
reviewed references. This private project links to your C# sources.
Keep editing those files in your checkout.

Keep the application namespace and additional classes under the selected
source directory. A `Capsule.csproj` can set `Nullable` to `enable`,
`disable`, `annotations` or `warnings` alongside `TargetFramework` set to
`net10.0`. The setting applies to your sources and the editor. The generated
bridge retains its SDK settings. Review exact `PackageReference` versions
with [the library commands](application-libraries.md).

LSF reads this project as data. It refuses target imports, extra build
properties, analyzers and local MSBuild hooks. If the rest of the solution
needs those features, put the capsule in its own directory.

### Go package names and tests

Set your module name in `go.mod`, for example `module shop.example/orders/v2`.
Keep the selected Go version. The three standard examples use ordinary
arguments and return a value and an error. Place exported operations in one
named package below the source directory. Additional packages can import
one another using the application module path. The private export adapter
selects the handler package by its functions. Keep the tests with the package
when moving it. A module rename does not rename the service.

Run `lsf test --native` on the standalone greeting, shipping and word-count
examples, then `lsf test` to exercise the capsule on a node. Native tests
run outside Wasm with a separate approval. An enclosing `go.work` cannot
supply an undeclared package. Review changes to requirements, sums or
local replacements through [the library commands](application-libraries.md).

Aggregate and Order Draft use `package application` and import transaction
types from `lsf.dev/sdk/api`, with capabilities under `lsf.dev/sdk/state`
and `lsf.dev/sdk/intents`. Use `lsf editor --prepare --apply` for the
matching private Go workspace. There is no public module to fetch at these
paths. The component compiler uses its own generated package names.
