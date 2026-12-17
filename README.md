# Latent Service Fabric

Latent Service Fabric (LSF) runs WebAssembly services on a standalone Linux
node. Each capsule declares typed interfaces and the capabilities it needs.
Development also supports optional host-owned transactions with durable
state and deferred effects. The published alpha.5 runtime is stateless.

Deploying another service adds code and bounded metadata. It requires no
idle service process, thread, socket, guest heap or connection pool.

An incoming request creates an **activation** in a fixed pool of execution cells.
Each activation gets fresh guest state. Completion, failure, timeout or
cancellation starts cleanup. The runtime reuses a cell only after cleanup is confirmed.
Retained memory stays charged until its owner retires.

## Try LSF

Start with [application development](docs/start/application-development.md).
Install the packaged tools, create a greeting in Rust, C, TypeScript, Go, Java or
C#, and run it on a local development node. The controller creates the private
credentials and manages build, test, edit/watch, restart and cleanup. Your
application stays outside the LSF checkout; you do not build LSF itself.

Use Windows x86-64 with WSL2 or supported Linux x86-64. An explicit SSH backend
and optional development container use the same workflow. Native Windows can
also run the supported portable tests on already compiled capsules.

For a persistent Linux server, follow [native installation](docs/installation.md).
[Run a node from source](docs/start/first-node.md) remains available for
contributors and readers who want to inspect the lower-level steps.

LSF is experimental. The `0.1.0-alpha.5` distribution separates the native
server runtime from the controlled development toolkit. Use the matching
[installation and support instructions](docs/installation.md); an alpha release
does not certify hostile multitenancy or production performance. The historical
`0.1.0-alpha.3` release is source-only.

The [documentation website](https://kirilsturkins.github.io/latent-service-fabric/)
provides Start, Learn, How-to, Reference, Understand and Contribute sections.
Choose the development documentation for this branch; published versioned guides
describe their own release and may differ from the current source.

[Changes since alpha.5](docs/start/development-changes.md) covers the newer
source workflows: application-library capture, approved generators, immutable
resources, selected ordinary-library runtimes, composition diagnostics and
explicitly configured transactions. The guide links the exact runtime and
physical-memory evidence rather than implying package-wide compatibility.
Use the published version's guides for downloaded alpha.5 tools.

## What you can build

| Goal | Current support | Start here |
| --- | --- | --- |
| Run a stateless service | Typed Component Model contracts, bounded execution and fresh state per activation | [Create a capsule](docs/component-development/creating-a-capsule.md) |
| Commit state and stage an effect on Development | Fresh queries, explicit expected versions and recovery by the original command ID | [Create a stateful capsule](docs/learn/create-a-stateful-capsule.mdx) |
| Call a service from an application | Native Rust, C, TypeScript, Go, Java and C# clients using the shared local RPC profile | [Client guide](docs/learn/use-a-client.mdx) |
| Use host capabilities | Policy-controlled providers with shared pools and activation-owned resources | [Use capabilities](docs/learn/use-capabilities.md) |
| Add a library | Review a dependency graph, build offline and choose a supported runtime | [Add application libraries](docs/how-to/add-application-libraries.md) |
| Connect to an external service | Typed HTTP or explicitly enabled development TCP with separate grants | [Choose network access](docs/how-to/choose-network-access.md) |
| Serve a website | Angular/PrimeNG and Docusaurus build recipes, signed static packages, recoverable GET/HEAD cutover and optional edge gzip | [Deliver a website](docs/how-to/deliver-a-website.md) |
| Combine a website and an API | Static publications and a restricted TypeScript HTTP service under one origin | [Static site and API](docs/how-to/static-site-and-api.md) |
| Operate a container node | Non-root Linux profile, private CI and probes, TLS edge, consistent backup and exclusive ownership handover | [Container guide](docs/operations/container-runtime.md) |
| Render an Angular application | A supported, bounded server-rendering profile with browser assets | [Angular walkthrough](docs/learn/build-and-deliver-angular.mdx) |
| Deliver and recover changes | Signed packages, OCI transfer, admission, managed deployment, staged rollout, canary observation and rollback | [Delivery guide](docs/package-delivery.md) |

External client support and **capsule authoring** are separate: all six client
languages can call LSF, and each has a dedicated guest authoring path with
documented supported profiles and limitations. The
[guest SDK guide](docs/component-development/guest-sdk.md) describes the available
build paths without implying that every external client is also a guest SDK.

SDK packages and developer bundles in this release use `0.1.0-alpha.5`.
C and Go source SDKs follow the repository release tag; they do not have a
separate package version. Keep the toolkit and its authenticated selection
together when upgrading, using a fresh input directory as described in setup.

The standalone node can install outbound HTTP, local blobs, clocks, randomness
and a bounded JetStream publisher. Operators select the provider and grant its
operations to each deployment. [Standalone provider configuration](docs/reference/standalone-providers.md)

On Development, an explicitly configured transaction can commit state and a
deferred HTTP or JetStream intent together. After a lost reply, a caller can
look up the original command and inspect the effect separately. The published
alpha.5 toolkit predates these transaction paths.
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
