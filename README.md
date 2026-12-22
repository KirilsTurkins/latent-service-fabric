# Latent Service Fabric

Latent Service Fabric (LSF) runs WebAssembly services on a standalone Linux
node. Each capsule declares typed interfaces and the capabilities it needs.
A capsule can also use host-owned transactions with durable state and
deferred effects. Stateless capsules need no transaction store.

Deploying another service adds code and bounded metadata. It requires no
idle service process, thread, socket, guest heap or connection pool.

An incoming request creates an **activation** in a fixed pool of execution cells.
Each activation gets fresh guest state. Completion, failure, timeout or
cancellation starts cleanup. The runtime reuses a cell only after cleanup is confirmed.
Retained memory stays charged until its owner retires.

## Try LSF

[**Build your first application**](docs/start/application-development.md)
on Windows x86-64 with WSL2 or Ubuntu 24.04 x86-64. The guide covers the
host prerequisites, the one-time launcher install and your first edit.
With `lsf` on PATH, run these commands in a directory of your choice.

```sh
lsf new hello --lang rust
cd hello
lsf run
```

The greeting returns **`Hello, Ada!`**. Choose `rust`, `c`, `typescript`,
`go`, `java` or `dotnet`. The project keeps your source, tests, `lsf.toml`,
`lsf.lock` and a few language files. The verified compiler, generated
bindings and local node stay outside the repository. No LSF checkout is
required.

- [Call a running service](docs/how-to/install-lsf.md#connect-a-standalone-application)
  from a Linux application or [adopt existing code](docs/how-to/small-application-projects.md#existing-code-and-editor-support).
- [Evaluate a server without root](docs/how-to/install-lsf.md#try-a-native-server),
  [install a persistent node](docs/installation.md) or
  [build LSF from source](docs/start/first-node.md).
- [Migrate a beta project](docs/how-to/migrate-capsule.md) or
  [keep a compiler workspace under explicit control](docs/start/developer-setup.md).

LSF is experimental. These instructions use [0.1.0-beta.1](https://github.com/KirilsTurkins/latent-service-fabric/releases/tag/0.1.0-beta.1).
Read [what changed in beta.1](docs/start/development-changes.md) or choose
the guide for your installed version on the [documentation website](https://kirilsturkins.github.io/latent-service-fabric/).
Hostile multitenancy and production performance remain outside the tested scope.

## What you can build

| Goal | Current support | Start here |
| --- | --- | --- |
| Run a stateless service | Typed Component Model contracts, bounded execution and fresh state per activation | [Build a quotation service](docs/learn/application-recipes.mdx) |
| Commit state and stage an effect | Fresh queries, explicit expected versions and recovery by the original command ID | [Start with a counter](docs/how-to/application-state.md) |
| Call a service from an application | Native Rust, C, TypeScript, Go, Java and C# clients using the shared local RPC profile | [Client guide](docs/learn/use-a-client.mdx) |
| Use host capabilities | Policy-controlled providers with shared pools and activation-owned resources | [Use capabilities](docs/learn/use-capabilities.md) |
| Add a library | Review a dependency graph, build offline and choose a supported runtime | [Add application libraries](docs/how-to/application-libraries.md) |
| Connect to an external service | Typed HTTP or explicitly enabled development TCP with separate grants | [Choose network access](docs/how-to/choose-network-access.md) |
| Serve a website | Angular/PrimeNG and Docusaurus build recipes, signed static packages, recoverable GET/HEAD cutover and optional edge gzip | [Deliver a website](docs/how-to/deliver-a-website.md) |
| Combine a website and an API | Static publications and a restricted TypeScript HTTP service under one origin | [Preview a site and API](docs/how-to/application-web.md) |
| Operate a container node | Non-root Linux profile, private CI and probes, TLS edge, consistent backup and exclusive ownership handover | [Container guide](docs/operations/container-runtime.md) |
| Render an Angular application | A supported, bounded server-rendering profile with browser assets | [Angular walkthrough](docs/learn/build-and-deliver-angular.mdx) |
| Deliver and recover changes | Signed packages, OCI transfer, admission, managed deployment, staged rollout, canary observation and rollback | [Delivery guide](docs/package-delivery.md) |

External client support and **capsule authoring** are separate: all six client
languages can call LSF, and each has a dedicated guest authoring path with
documented supported profiles and limitations. The
[guest SDK guide](docs/component-development/guest-sdk.md) describes the available
build paths without implying that every external client is also a guest SDK.

The Rust, TypeScript, Java and .NET packages use `0.1.0-beta.1`.
C and Go source SDKs follow the repository release tag; they do not have a
separate package version. Keep the toolkit and its authenticated selection
together when upgrading, using a fresh input directory as described in setup.

The standalone node can install outbound HTTP, local blobs, clocks, randomness
and a bounded JetStream publisher. Operators select the provider and grant its
operations to each deployment. [Standalone provider configuration](docs/reference/standalone-providers.md)

An explicitly configured transaction can commit state and a deferred HTTP
or JetStream intent together. After a lost reply, look up the original
command and inspect each effect separately.
[Create a stateful capsule](docs/learn/create-a-stateful-capsule.mdx) · [Install a client](docs/learn/install-a-transaction-client.mdx) · [Transaction recovery](docs/operations/transaction-recovery.md) · [Roadmap](docs/roadmap.md)

Clustering remains planned. Management RPCs are
local; application HTTP ingress has its own
[listener and security configuration](docs/reference/http-ingress.md).

[![Review and compile captured inputs, sign and admit the package, then authorize guest execution or static-file delivery.](docs/assets/package-delivery.svg)](docs/assets/package-delivery.svg)

## Resource and security model

```text
resident ownership = fixed node services + bounded metadata/caches + active and retiring work
```

The number of node processes, threads, sockets and execution cells must not grow
with the number of deployed services. Runtime limits bound queues, budgets,
provider resources and retained results. Cleanup uncertainty keeps a cell
quarantined and accounted for instead of making it available for reuse.

A signature, a package checksum and an invocation ID have different purposes.
Package verification establishes provenance; current policy and admission decide
whether execution is allowed. Capabilities require explicit grants. The current
in-process runtime is not a separate-process security boundary against an engine
compromise. Read [architecture](ARCHITECTURE.md),
[execution security profiles](docs/runtime/execution-security-profiles.md) and
[security reporting](SECURITY.md) for the supported boundary.

## Repository map

| Path | Contents |
| --- | --- |
| `apps/` | `latentd` standalone node, `latent` operator CLI and the clustered control-plane placeholder |
| `crates/` | Runtime, storage, policy, provider and management implementations |
| `wit/` | Typed capsule interfaces and platform capability contracts |
| `api/proto/` | Invocation, node and management RPC definitions |
| `schemas/` | Declarative resource JSON Schemas |
| `sdk/` | External clients, common profile and guest bindings |
| `examples/` | Capsule, application, contract and deployment examples |
| `docs/` | Guides, references, architecture and engineering records |
| `adr/`, `rfcs/`, `research/` | Accepted decisions, future proposals and experimental work |
| `tests/`, `benchmarks/` | Test specifications and retained measurements; executable tests also live with their implementations |
| `tools/`, `website/` | Build and validation tools and the documentation site |

WIT defines guest interfaces, Protobuf defines RPCs, and JSON Schema defines
declarative documents. SDKs and generated bindings consume those authorities;
they do not define independent wire contracts.

The [workspace package index](crates/README.md) links a detailed README for every
Rust package. Use the [package architecture walkthrough](docs/development/workspace-packages.md)
to trace publication, activation and transaction flows across their owners.

## Contribute and validate

Start with [CONTRIBUTING.md](CONTRIBUTING.md) for the change workflow and
[toolchain setup](docs/development/toolchain.md) for exact supported versions.
After installing those prerequisites, the normal Linux validation entry point is:

```bash
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install --requirement tools/requirements.lock
make validate
```

For a focused change, use the [local test runner](docs/development/local-tests.md)
to select the relevant registered suite. CI uses reviewed
[change profiles](docs/development/ci-profiles.md); generated files stay in build
output directories. Expensive scale probes and resource campaigns require
explicit selection. [VALIDATION.md](VALIDATION.md) explains coverage and limits.

On Linux, `make benchmark-smoke` builds and runs the standalone RPC checks.
For latency, throughput, durable writes or the time from an edit to a reply,
use the [paired performance guide](benchmarks/performance/README.md).
It explains which calls count and how to inspect a slow result.

[Engineering records](docs/development/engineering-records.md) retain past gate
decisions and measured comparisons with their original source and environment.
They are evidence for those runs, not current installation instructions or a
claim of production cluster capacity.

## License

Latent Service Fabric is source-available under the [Elastic License 2.0](LICENSE)
(ELv2, SPDX `Elastic-2.0`). You may use, copy, distribute and modify LSF under
those terms. The license restricts offering LSF as a hosted or managed service,
interfering with license key functionality and removing or obscuring notices.
When sharing LSF, include the license and identify modified copies.

Third-party material keeps its own terms. See [NOTICE](NOTICE) and the license
files shipped with each distribution. For earlier releases, use the license
included with that release.
