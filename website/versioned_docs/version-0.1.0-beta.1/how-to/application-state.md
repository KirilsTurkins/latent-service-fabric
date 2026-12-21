# Keep a local counter and recover an update

Use [the installed command](install-lsf.md) on a supported development
backend. Choose `rust`, `c`, `typescript`, `go`, `java` or `dotnet`. The
first run needs the transaction toolkit for that language. The counter
starts with state alone. No broker, dispatch credential, HTTP target or
separate database is required.

```sh
lsf new clicks --lang c --template counter
cd clicks
lsf state plan
lsf state start
lsf state read
```

Check the service, namespace and runtime grants. Approving storage allows
the private node to retain data after shutdown. Review the separate
fixture, publication-specific access and namespace decisions. A fresh
counter starts at zero. Each foreground command checks the installation
and stops the node when it finishes. `lsf run` and `lsf test` query this
counter without submitting a mutation.

## Give each change a name

```sh
lsf state add first-sale 3
lsf state add first-sale 3 --apply
lsf state add stale-order 1 --only-if-empty --apply
lsf state recover first-sale
lsf state recover stale-order
lsf state read
```

The first line previews the update. The second commits it. Since the
counter is now nonempty, the stale order has a durable rejection. The
last read still returns 3. Use a fresh name for each different command.

If a response is lost, keep the same checkout, installation and caller.
Run `lsf state recover first-sale` with the original operation name.
The private journal binds that name to the original command and attempt.
Recovery rechecks the caller's authority. It can report an unknown
outcome if evidence is no longer available. A fresh read shows current
state and cannot prove which earlier operation changed it. Never send a
replacement update to find out.

Edit the rule under `src/`, rebuild and read again. Keep the existing
namespace, service identity, schema and toolkit. The node only activates
a changed signed build after reviewing the new publication. An
incompatible schema needs a separately planned migration and backup.
Stopping preserves state. Review `lsf state remove` first. To destroy
this checkout's local data and recovery history, run
`lsf state remove --apply` and confirm the exact owner.

## Enable state in an existing project

From a compatible standard project in the examples tenant, run
`lsf state enable`. Review the proposed change to the active contract
and toolkit. `lsf state enable --apply` keeps your existing source and
tests, adds a new rule under `counter/` and selects `tests/counter.toml`.
Port your business logic into that rule. A separate library selection or
custom identity needs its own migration. Commit or save your original
files before switching contracts.

For an intentionally maintained schema, select an existing file with
`--schema state.toml` on both commands. The supported layout is

```toml
version = 1
key = "aggregate/count"
encoding = "unsigned-u64-little-endian"
```

## Add delivery to a separate application

Choose `--template transactional-aggregate` for a deferred event, or
create a draft that also needs a qualified HTTP destination.

```sh
lsf new orders --lang java --template order-draft --draft alice
cd orders
lsf state effects
lsf state effects --event-inspection ../event --http-inspection ../http
lsf state effects --event-inspection ../event --http-inspection ../http --apply
lsf build
```

The draft ID and language determine the service identity. Ask the operator
for the output of `latentd inspect-configured-event-effects` and, for the
draft, `latentd inspect-configured-http-effects`. Use one matching
destination per inspection. Keep inspections outside the checkout.
Review the binding, target incarnation, retry count, maximum intent age
and deduplication profile. A recipient must deduplicate for the entire
delivery window. Transaction recovery and external delivery are separate.

Apply records local requirements for the package. The operator must still
review the provider, sign the exact package, prepare its namespace, grant
access and enable delivery. `lsf state effects --clear --apply` forgets
the local selection. Revoke existing grants at the operator separately.
