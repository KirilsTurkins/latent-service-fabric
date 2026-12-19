# What’s new in beta.1

**0.1.0-beta.1** shortens the route from an empty directory to a working
application. Install `lsf` once, choose a language, and keep the code and
tests in a small standalone repository. On Development, check for the
[matching release](https://github.com/KirilsTurkins/latent-service-fabric/releases)
before using the published install commands.

## What goes into Git

| You maintain | LSF maintains |
| --- | --- |
| `lsf.toml`, source, application tests and native project files | A short `lsf.lock` that you commit with the project |
| Optional application WIT, shared contracts and public site assets | Platform WIT, language SDK, bindings, private build inputs and compilation outputs outside the repository |
| Dependencies and capability requests for review | Local grants, credentials, operation receipts and test state in protected storage |

The C greeting has five files. Other starters add the native files their
language needs. The supported stateless starters fit within eight files
and 64 KiB. Stateful starters fit within twelve files and 96 KiB. The
limits apply to new projects. Application source and deliberate assets can
grow independently.

## Choose a task

- [Build your first application](application-development.md) or
  [add a price calculation](../learn/application-recipes.mdx). Run
  `lsf test` for the installed node and `lsf run --watch` while editing.
  Use [`lsf test --portable`](../how-to/application-interfaces.md#test-the-built-component-locally)
  to check a compatible component without deploying it.
- [Choose an API and prepare your editor](../how-to/application-interfaces.md).
  Inline signatures work across all six guests. Export the interface if you
  want to own its WIT.
- [Review a dependency](../how-to/application-libraries.md) and
  [request access](../how-to/application-access.md). Choosing a library
  grants it no network or deployment authority.
- [Connect two services](../how-to/application-workspaces.md) using one
  contract and one workspace lock, or [serve a site](../how-to/application-web.md).
  A static-only site can run without a guest compiler.
- [Keep a counter](../how-to/application-state.md) with no broker. Name
  each update so you can recover its original result after a lost reply.
  [Order Draft](../operations/run-stateful-order-draft.md) adds two separate
  delivery destinations. A committed edit and completed delivery have
  independent outcomes.
- [Call an existing service](../how-to/install-lsf.md#connect-a-standalone-application)
  from a Linux application without installing a guest compiler or node.
- [Transfer tested bytes to an operator](../how-to/application-delivery.md)
  for independent verification, deployment and rollback. Test signatures
  are limited to the selected disposable node.

## Move an existing project

Start with a [side-by-side migration](../how-to/migrate-capsule.md).
Keep the original until the new project has passed the same tests. Copy
the small repository to a new location and restore its lock. For isolated
networks or non-public libraries, prepare an explicit transfer first.
[Manage the toolkit](../how-to/toolkit-maintenance.md) covers staged
upgrades, rollback and safe disk reclamation.

The [explicit developer workflow](developer-setup.md) is still available
for existing `latent-dev` workspaces, individual compiler inputs, portable
tests and advanced scenarios. Do not mix receipts between installations.

## Upgrade a standalone server

The native runtime uses Wasmtime 48.0.12 and redb 5.0.1. The
[beta.0 upgrade](../../packaging/linux/INSTALL.md#upgrade-from-beta0-to-beta1)
requires the exact published predecessor, a reviewed transition and a
complete backup. The transaction store format and application ABI are
retained. A local developer toolkit update cannot upgrade a persistent
server.

Check [storage and effects](../architecture/state-and-effects.md),
[resource budgets](../runtime/resource-budgets.md) and
[transaction recovery](../operations/transaction-recovery.md) before
operating a stateful service. Rolling back a deployment does not undo
committed business changes or withdraw notifications. Keep dispatch paused
when restoring older history and reconcile pending work before resuming.
