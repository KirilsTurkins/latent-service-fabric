# Inspect a composition

Check a selected component, HTTP route or typed child before sending application
traffic. Use the [beta frontend](../start/developer-setup.md) and the
[matching operator CLI](../installation.md).

## Check prerequisites and declarations

`doctor` reads host prerequisites. With a workspace it also observes the selected
node; it does not execute a project recipe:

```bash
latent-dev dev doctor --workspace "$Workspace"
```

Prepare a [composition input](../../schemas/dev-composition-input.schema.json)
with the actual package, component, publication, deployment generation and
contract/function identities. The [support matrix](../development/composition-support.md)
explains supported, unsupported and untested declarations. Then run:

```bash
latent-dev dev preflight --input "$Composition"
latent-dev dev preflight --input "$Composition" --workspace "$Workspace"
```

The first command checks the captured structure and profile definitions. The
second can inspect the provisioned backend and actual preparation through its
authenticated operator. Neither runs or deploys a guest. Definition support,
preparation, live observation and execution are separate result fields. An
unobserved authority field stays unobserved; a package digest grants no access.

Keep the declaration tied to the outputs you actually inspected:

| Input | Source to retain |
| --- | --- |
| Package/component/contract digests and local byte paths | The same captured build, package inspection and extracted WIT metadata; paths resolve relative to the composition file |
| Tenant, publication and deployment generation | Your authenticated node configuration and exact admitted deployment, not an arbitrary digest substituted for a publication ID |
| Revision, route and HTTP/provider binding selection | Current target inspection and configured provider/policy records; preserve generations as full-width decimal strings |
| Language, WIT shape and profile | The selected compiler's actual output and the support matrix; an unlisted combination remains untested |

For a separately installed operator instead of a developer workspace, select its
absolute executable path, exact `sha256:<64-lowercase-hex>` byte identity and
private configuration explicitly:

```bash
latent-dev dev preflight --input "$Composition" \
  --operator "$Operator" --operator-sha256 "$OperatorSha256" --config "$OperatorConfig"
```

Do not combine `--operator` with `--workspace`. The digest selects already
authenticated operator bytes; it supplies no publisher, tenant or application
authority. This path still performs read-only inspection/preparation and never
repairs, deploys or repeats an application call automatically.

## Inspect the exact installed target

For an existing Java HTTP installation, set `Publication` to its real
`publication:sha256:` identity. Set `OperatorConfig` to the path to the
[tenant administrator CLI configuration](../reference/operator-cli.md#credentials-and-limits).

```bash
latent --config "$OperatorConfig" --output json route target --service examples/java-http-adapter \
  --contract latent:web/application@0.1.0 --function handle \
  --publication "$Publication" --include-preparation
```

Use your actual service, contract and function for a different target. Inspect
the returned publication/revision, deployment and route generations, HTTP
bindings, provider/policy identities and preparation result. `exportCompatible`
and `httpCompatible` describe different surfaces. Multiple canary candidates
without a routing key do not predict a future request's selected revision.

This read starts no application activation. It can perform bounded native
preparation when requested. A target or policy change invalidates the observation;
normal dispatch checks current authority again. See
[target inspection](../reference/target-inspection.md) for bounds and selectors.

## Inspect an actual failure

After sending one controlled request, find the retained roots for its real
service. Set `ActivationId` to an ID returned by the first command before
running the second.

```bash
latent --config "$OperatorConfig" activation roots --service examples/java-http-adapter --page-size 32 --output json
latent --config "$OperatorConfig" activation tree "$ActivationId" --page-size 32 --output json
```

Follow a returned page token explicitly. Diagnostics describe the producer's
actual stage, reason and available allocation terms; absence remains unknown.
An empty retained page is not proof that no request ran. Do not infer guest
memory exhaustion from a generic allocation failure or infer effect completion
from an activation result. [Activation inspection](../reference/activation-inspection.md)
defines retention, tenant permissions and sanitized fields.

For a lost transactional response, use
[original command recovery](../operations/transaction-recovery.md). Repeating the
request or refreshing its edit precondition cannot resolve its original outcome.
