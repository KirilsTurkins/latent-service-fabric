# Catalogue-free Go HTTP and tenant reuse

Use the [ordinary client guide](go-default-http-libraries.md) to choose a
client. Use these tests to check that the normal Go builder works without
the compatibility catalogue and that an invocation cannot reuse another
tenant's network authority.

## Build and isolate the application

Start with the builder, tenant and pending-request checks from the
repository root.

```sh
python3 -B -m unittest tools.tests.test_go_catalogue_free_build \
  tools.tests.test_go_http_tenants tools.tests.test_go_http_managed_pending
```

These tests check source capture, isolation and peer behavior. To check a
signed guest on Linux, follow [the Go HTTP fixture](../../tools/qualify_go_http_tenants.py)
with the pinned compiler and Bubblewrap. Pass the current Go template
qualification directory to `--native-qualification`. It must contain the
source manifest, native binaries, companion builds and signed node receipt.
Choose a fresh `--output` directory outside the checkout.

The fixture captures Sling `v1.4.0`, Requests `v0.24.3` and a private
module with a goroutine, a WaitGroup, a timer and embedded content. It
removes access to the private origin after normal dependency review and
capture. The [staged builder](../../tools/go_catalogue_free_build.py)
includes the recipe, its Python imports, required templates and ABI inputs.
It excludes optional client references and catalogue readers. Verify the
source identities before and after the build.

The test signer scopes the same component to two tenants with
`demo-sign-neutral-resources`. The signed packages must preserve the WIT,
source snapshot, recipe and build observation. This operation changes
packaging scope only. One manager and execution cell serve two independent
HTTP installations with separate origins and credentials.

Check the full ordinary [node schedule](../../tools/go_http_tenant_node.py).

- Require all 19 signed cases and four denials before guest entry. Check
  the exact 15 peer contacts, including the credential checks. No request
  may leak a cookie or proxy credential.
- Exercise both default clients and the separately delegated
  `RoundTripper`. Refuse foreign origins in each path. Verify that a
  return or trap with a partially read body retires the original owners.
- Check the selected revision, invocation budget, CLI exit and physical
  activation and provider retirement before reuse. Finish with fresh calls
  in both tenants and a clean node stop.

## Separate managed worker selection

Select `--managed-runtime` when building the fixture for managed workers.
Require `go-component-activation-v5` in both the module selection and
the actual build observation.

This schedule exercises three signed calls. Each client times out with
the response headers held, then a fresh Sling request uses the private
worker. The fixture's one-second context deadline permits a live
observation within the ordinary five-second grants and 120-second root
budget.

### Check cancellation while both clients are active

Before releasing either held response, observe a private worker waiting
on `Poll::Pending`, the admitted context timer and its pending wait. Check
the original Store and cell, one live HTTP connection and running request,
two broker calls and an unfinished CLI. The observer has sixteen attempts
within two seconds. Its allowed nine to sixteen live tasks include eight
runtime reservations. At least one wait and one timer must remain.

Require both context cancellations, four denials before entry, three
authorized peer contacts, a fresh parsed response and a clean shutdown.
Check physical retirement and zero active provider owners after each root.
An elapsed timeout alone cannot prove the live accounting state.

This fixture exercises typed HTTP over a controlled plaintext connection.
For socket grants and TLS, follow the [network selection guide](../how-to/choose-network-access.md).
