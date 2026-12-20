# Application development

Build a small service, ask it to greet Ada, then change the reply. The
compiler and the test node live outside your project. You can start in an
empty directory without an LSF checkout or a language toolchain.

## Before you install

Use a private working directory and an ordinary account. Choose one host.

- **Windows x86-64** with WSL2 available. Use PowerShell on Windows.
  The first run can import an LSF-managed distribution with your consent.
  C# capsules use the packaged compiler inside Linux. You can build and
  run them without installing a .NET SDK or WebAssembly workload on Windows.
- **Ubuntu 24.04 x86-64** with Linux 6.8 or newer, glibc 2.39 or newer,
  private local storage and an administrator-installed CPython 3.13.17 at
  `/usr/local/bin/python3.13`. The helper checks its own interpreter.

Use a Python 3.13 environment you own with `python`, pip and its scripts
directory on PATH. Install GitHub CLI 2.96 or later independently. Sign in
with `gh auth login` if `gh auth status` shows no GitHub account. The
launcher uses GitHub to fetch and verify the selected tools.

Plan for **several GB of free disk** for the selected compiler, verified
downloads, installation and temporary builds. The exact amount depends on
the language and backend. [Compare the first download for each language](../how-to/install-lsf.md#first-project-downloads)
before choosing one. To preview the packages for your own machine, add
`--plan` to the `lsf new` command below.

## Install the command

Use the **0.1.0-beta.1** launcher from [GitHub Releases](https://github.com/KirilsTurkins/latent-service-fabric/releases/tag/0.1.0-beta.1).
For a different version, choose the guide matching your installed release.
If you are testing a development build, follow the
[approved candidate instructions](developer-setup.md#install-the-candidate-launcher).

The command reads the package location and hash from the project's
protected tag. Review the [trust and installation details](../how-to/install-lsf.md)
before installing on a shared machine.

```bash lsf-install
python -I -m pip install --no-deps -r https://raw.githubusercontent.com/KirilsTurkins/latent-service-fabric/0.1.0-beta.1/packaging/dev/lsf-requirements.txt
```

## Make your first call

Run these commands where you want the new `hello` directory. Keep the
terminal open while the first build completes. In plain Markdown, replace
`rust` with one of the selections below. Git is optional. If you want a
new Git repository, initialize it after `cd hello` and configure its
remote before the first `lsf run`.

```bash lsf-command=guest
lsf new hello --lang rust
cd hello
lsf run
```

Review the language, download and destination when prompted. On first run,
allow LSF to create its private workspace and build the project only if
you trust the source and recipe. Windows also asks about WSL2 provisioning.
The final decision allows local testing, including expiring signatures
where required. None of these decisions publishes a service to other users.

The first line that comes from your application is **`Hello, Ada!`**.
The node stops after the call. A failed build, denied request or missing
host prerequisite produces a diagnostic instead of a sample response.

## Find and edit your code

| Selection | Language | Open this file | Other language files |
| --- | --- | --- | --- |
| `rust` | Rust | `src/lib.rs` | `Cargo.toml`, `Cargo.lock` |
| `c` | C | `src/main.c` | None |
| `typescript` | TypeScript | `src/main.ts` | None |
| `go` | Go | `src/greeting/greeting.go` | `go.mod`, `src/greeting/greeting_test.go` |
| `java` | Java | `src/app/Handler.java` | None |
| `dotnet` | C# | `src/Main.cs` | `Capsule.csproj` |

For example, the C starter has five files.

```text
hello/
  .gitattributes
  lsf.toml
  lsf.lock
  src/main.c
  tests/cases.toml
```

Change the handler's `Hello, ` to `Morning, `, keeping the space after the
comma. Save and run `lsf run Mira`. The new response should be **`Morning, Mira!`**. Try `lsf test greeting-0` to see the old expectation beside the
actual response. Update the successful greetings in `tests/cases.toml`.
For Rust and Go, change the matching native test expectations too.

```bash
lsf test
lsf stop
```

A normal call has already stopped. For continuous editing, start
`lsf run --watch` and press Ctrl+C in the same terminal when finished.
Watch promotes a candidate after its checks pass. Change both the handler
and the tests when you change the expected result.

## Resume tomorrow or share the project

Open the same directory with the launcher on PATH and run `lsf run Mira`.
LSF reopens its private workspace. Use `lsf status` to see what it owns.
After a failed run, `lsf logs --json` shows the last recorded stage and
whether recovery is needed. It keeps private log files out of the result.
Use `lsf recover` to inspect an
interrupted operation and `lsf doctor` to diagnose the host. Review
`lsf clean` to remove disposable workspace data.

Commit the small tree, including `lsf.lock`. Edit `lsf.toml` to configure
the app. LSF maintains the lock. The selected compiler, supplied contracts,
generated bindings, test credentials, receipts and outputs stay outside
Git. Local builds send declared inputs to the selected development host.
An [SSH or container workspace](development-workspace.md) transfers them
to that explicit host. Review access before sending private source.

Adding Git later, changing the repository’s local Git configuration or
moving the project gives the checkout a new identity. Review the workspace
and build permissions again when prompted.
[Retire disposable workspaces](../how-to/toolkit-maintenance.md#free-a-workspace-slot)
before changing the checkout if you no longer need them.

A teammate installs the same launcher, clones the project, runs
`lsf restore --frozen` and makes their own trust decisions. Use a
[reviewed transfer](../how-to/toolkit-maintenance.md) for private libraries
or disconnected work.

## Choose a stateful example

Start with [a counter](../how-to/application-state.md) to commit an
update, read the new count and recover an original result without a
broker. The [transactional aggregate](../learn/create-a-stateful-capsule.mdx)
adds an event. [Order Draft](../operations/run-stateful-order-draft.md)
uses a separate client and two delivery destinations. A persistent server
uses its own [installation and counter](../installation.md).

## Keep building

- [Build a quotation service in your language](../learn/application-recipes.mdx).
- [Add a library](../how-to/application-libraries.md), [request access](../how-to/application-access.md)
  or [migrate a beta project](../how-to/migrate-capsule.md).
- [Connect two capsules](../how-to/application-workspaces.md) or [serve a site and HTTP API](../how-to/application-web.md).
- [Deliver a tested package and roll back](../how-to/application-delivery.md).
- Find [developer commands](../how-to/developer-commands.md). For explicit
  compiler and node control, [create a capsule in a managed workspace](../component-development/creating-a-capsule.md)
  and [deploy or recover it](../learn/deliver-and-recover-a-capsule.md).
