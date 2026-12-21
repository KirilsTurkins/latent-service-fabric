# Set up your editor for a capsule

For a project with `lsf.toml`, use [the installed editor commands](../how-to/application-interfaces.md#work-in-an-editor).
Preview `lsf editor --prepare --tasks` before applying it. The generated
workspace lives outside your checkout.

Start with a [standard development project](../component-development/creating-a-capsule.md#use-a-standard-development-candidate)
created by `dev init`. The installed SDK can generate language-service files
before you build a component. The frontend can also add VS Code tasks for
building, running and stopping the workspace. Both steps are optional.

## Generate types offline

Run the following command in a Linux x86-64 shell with the matching installed
toolkit and the original project directory. On Windows, use a WSL editor session
with access to both Linux paths. In a remote workspace, run it where the sources
and compiler are available. Generated paths belong to that environment.

Use the setup values for `StandardTools`, `Language` and `Project`. Choose
`c`, `typescript`, `java` or `dotnet`. Point `Project` at the directory containing
`latent.project.json` or its `app` directory.

```bash
"$StandardTools/sdk/bin/python" -I -B \
  "$StandardTools/recipe/tools/${Language}_capsule.py" editor "$Project"
```

The command verifies the installed toolkit and any reviewed dependency lock.
It uses a fresh copy of the captured inputs. It does not fetch packages, run
application generators, grant permissions or start a node. Complete
[dependency review](../component-development/application-dependencies.md) before
using a library. A project that requires executable package inputs needs its
separate build workflow.

The output includes the editor entry path. Run the command again after a WIT,
profile, dependency or source layout change. Keep local settings outside
`.latent/editor`. A refresh replaces the selected language's generated directory.
The component compiler always stages its own bindings from the captured project.

### C

The [C toolkit](../component-development/c-authoring.md) writes `probe.h`,
`probe_aliases.h`, the target headers and one compilation command per translation
unit. The database uses the selected C11 or C23 profile, Wasm target, macros
and reviewed includes. Set clangd's `--compile-commands-dir` to the directory
containing the printed database path. To check a greeting from the project root
with clangd installed, run

```bash
clangd --compile-commands-dir="$PWD/.latent/editor/c" --check="$PWD/app/src/main.c"
```

Follow `lsf/text.h` to `lsf/guest.h` and the generated declarations. A changed
argument type in WIT should point to the conflicting C definition.

### TypeScript

Open the project root in your TypeScript editor. A small `tsconfig.json` there
extends `.latent/editor/typescript/tsconfig.json`. Setup preserves a personal
configuration and reports a conflict if it cannot install its pointer. Keep
the configuration outside `app`.

For reviewed npm packages, setup links the project's top-level `node_modules`
to the captured tree under `.latent/editor/typescript`. This lets TypeScript
read package exports with the selected conditions. A conflicting local tree
or personal configuration stays untouched. Use a clean project directory if
those files belong to other tools.

The [TypeScript toolkit](../component-development/typescript-authoring.md)
uses Jco declarations, strict ES2022, SDK module mappings and reviewed package
conditions. The greeting's `greet(name)` infers `name: string`. The default
environment supplies neither the browser DOM nor ambient Node types.

### Java

The [Java toolkit](../component-development/java-authoring.md) runs its
installed JDK 25 with `-proc:none`. Open the printed `Capsule.code-workspace`
in VS Code with Java support. For another IDE, use `app/src` and
`.latent/editor/java/generated` as source roots. The exact interop and reviewed
JAR paths are listed under `java.project.referencedLibraries`. Keep annotation
processing disabled. There is no Gradle import or TeaVM build.

In the shipping starter, renaming `quote` in WIT changes `Bindings.Exports`.
The check points to the incompatible `Capsule.java`. Restore the contract or
update your implementation and run the command again.

### C# and .NET

Open the printed `Capsule.Editor.csproj` with C# support for .NET 10. It links
the original `app/src` files to generated WIT types, SDK facades and reviewed
compile assemblies. Intermediate files stay beside the editor project. Leave
the captured `app/Capsule.csproj` and its SDK lock alone.

The [C# toolkit](../component-development/dotnet-authoring.md) runs Roslyn
directly with the installed reference assemblies. It does not load application
targets, analyzers or NativeAOT. Both Java and C# return a nonzero exit code
for a type mismatch and publish the refreshed declarations for diagnosis.
After correcting the handler, rerun the check and continue with the
[component scenarios](../component-development/creating-a-capsule.md#3-build-and-prepare-the-node).

## Run VS Code tasks

After trusting the project, generate tasks from the setup terminal.

```bash
dev editor --workspace "$Workspace" --project "$Project" --frontend "$Frontend"
```

Existing `.vscode/tasks.json` files are preserved. In VS Code, choose
**Tasks: Run Task** to build, watch or inspect the workspace. Opening the folder
does not start a task. Watch reports compiler locations against the original
source and clears old diagnostics after a successful build. A failed build
keeps the previous deployment available.

After ending watch, use **LSF: status** to check the node and **LSF: down** to
stop it. If a connection dropped during a change, follow
[workspace recovery](../how-to/developer-commands.md) before repeating it.
