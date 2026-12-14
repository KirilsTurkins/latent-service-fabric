# Development outbound TCP installation

Outbound stream installation currently requires a Linux x86_64 node built with
`development-outbound-streams`. Ordinary builds reject this configuration. The
bounded design was accepted in [ADR-0061](../../adr/0061-bound-standard-outbound-streams.md)
on October 16, 2026. Production installation still depends on its implementation
and [qualification gates](../runtime/outbound-stream-qualification.md); acceptance
of the design did not enable it in ordinary builds.

For an existing v1 installation, set `providers.outboundStreams.nonblocking`
to `true` for pending connections and polling. Named IPv4 clients also need
`providers.outboundStreams.configuration.namedIpv4`. The node rejects a
named installation without the nonblocking companion. See the [grant and
budget example](../how-to/choose-network-access.md) and [operator workflow](../runtime/outbound-stream-operator.md).

The node reads immutable destination facts from its existing protected JSON
configuration. Protect the parent directory with mode `0700` and the file with
mode `0600`, using the existing standalone configuration loading path. Configuration
derivation checks the exact endpoints and addresses without opening a socket or
creating node storage. Startup installs the original capability broker and bounded
provider pools without creating a guest Store or contacting any destination.

This complete minimal configuration selects one explicit local TCP peer. Replace
the example administrator token before starting a node. A stream binding and
provider installation grant no guest access: the normal capability administrator
must separately authorize exact stream operations and endpoints for the selected
deployment. Empty capability policy state denies guest requests.

```json
{
  "formatVersion": 1,
  "dataDirectory": "data",
  "nodeId": "stream-development-node",
  "credentials": [{"token": "replace-with-at-least-32-random-bytes", "subject": "administrator", "tenant": "examples", "role": "admin"}],
  "budgetProfile": {"mode": "phase3", "maximumOutboundRequests": 8},
  "capabilityPolicies": {"formatVersion": 1},
  "audit": {"mode": "durable"},
  "providers": {
    "formatVersion": 1,
    "outboundStreams": {
      "identity": {"id": "streams", "tenant": "examples", "service": "stream-host", "epoch": 1},
      "configuration": {
        "formatVersion": 1,
        "profile": "lsf-outbound-streams-v1",
        "destinations": [{
          "endpoint": {"host": "127.0.0.1", "port": 32123, "transport": "tcp"},
          "addresses": {"networks": ["127.0.0.1/32"], "specialAddresses": ["127.0.0.1"]},
          "resolution": {"kind": "static", "addresses": ["127.0.0.1"]}
        }],
        "limits": {"maximumTransferBytes": 65536, "idleTimeoutMillis": 1000, "absoluteTimeoutMillis": 5000, "maximumConnections": 4, "maximumConnectionsPerTenant": 2, "maximumConnectionsPerActivation": 1}
      }
    },
    "bindings": [{"name": "stream-binding", "tenant": "examples", "consumerService": "guest-stream", "providerService": "stream-host", "contract": "latent:network/streams@0.1.0", "providerBinding": "streams-installed"}]
  }
}
```

The exact special-address exception above applies only to the selected loopback
IP. A broad CIDR never grants loopback, private, link-local or metadata access on
its own. DNS configuration requires an explicit resolver peer and bounded TTL;
ambient resolver discovery and proxy settings do not apply.

TCP payload is opaque. Guest TLS and application authentication belong to the
selected language runtime and independently authorized secret capabilities.
The [direct host TLS source proposal](../runtime/outbound-stream-host-tls-review.md)
uses a separately explicit destination with protected SHA-pinned DER roots and
the exact endpoint hostname. Its installation remains `unsupported` until the
original TLS parser/native-memory allowance is qualified. TCP cannot inherit its
trust policy; neither transport accepts client key paths, environment lookup or
plaintext application credentials. Node
administrator credentials remain protected by the existing configuration owner.

The optional `maximumConnections` setting narrows the provider generation to
1–32 occupied slots. Within that generation `maximumConnectionsPerTenant`
limits a tenant across all its sessions and destinations to 1–32 slots.
`maximumConnectionsPerActivation` limits a session to one or two stream owners.
The defaults are 32, 32 and 2. Omitting these settings keeps existing
configuration digests stable. All three apply before dialing, alongside the
shared node pool limits. An opening that has
yet to run still occupies a slot. Closing a handle cannot release a slot held
by physical cleanup. The operator's rotation command keeps each existing
limit when the new record omits it. To restore a default, supply it explicitly.

After deploying a capsule, an authenticated node operator can inspect the same
bounded ownership counters with the normal command:

```bash
latent --config client.json capability list --deployment your-deployment-id --include-node-usage
```

Select an existing protected credential with the `operator` role for this query.
Tenant administrators and invocation callers cannot request shared node usage,
and request metadata cannot manufacture that role. The response includes
`stream_configuration_epoch`, `stream_retired_generations`, `stream_stopped`,
`stream_owners`, `stream_connections`, `stream_pending_operations`,
`stream_retained_chunks`, `stream_maintenance_owners` and two live byte counters.
Live bytes follow the retained connection owners, not a cumulative audit total.
The owner total samples registry slots, quarantine and provider generations
separately. It can miss a moving or reused opening and can count a quarantined
opening twice, so it is neither a complete lower nor upper bound at one instant.
The optional node counter `stream_opening_owners` counts opening reservations
that have no live connection object when their registry row is sampled.
It can include a TLS handshake or retirement of a cancelled attempt.
After stop, the drain outcome takes this counter's place.
These reservations are included in `stream_owners`. Do not add them to
that total or infer the number of open sockets from them.
A zero count does not establish physical retirement. An outstanding opening
does not necessarily mean a physical socket has been created. Each provider's
32 registry rows are shared by live or retiring connections and openings; a
connect can return `Exhausted` before pool admission when all rows are occupied.
The pending operations field retains its registered-operation meaning; it does not count
unregistered openings or a socket retained after its operations have ended.
These observations carry no endpoint, payload or credential data and grant no
permission. Busy inspection returns a bounded error. Missing physical observation
is explicit as `outbound-streams-no-retained-observation`, rather than fabricated
zero counters. Combine these values with the existing pool/I/O counters and
authenticated node cleanup topology when assessing actual retirement.

Retirement fences the provider and cancels its original I/O owners. Drain
checks that the current registry and every retired registry are closed and
empty before sampling their quarantines. This order covers openings that
transfer to quarantine while inspection is in progress. Drain also waits
for tracked connections, pending operations and retained chunks. A deadline
can return a retained-owner report. Even when all these checks pass, the
development provider reports `retirement-unconfirmed` because kernel
allocations have a separate lifetime.

Shutdown
reports stream owners, physical connections, pending operations, retained chunks
and the one maintained control future alongside existing provider-pool and I/O
snapshots. A clean result requires actual stream and maintenance owners to be
zero; the node joins the original maintenance task before that result. See the [rotation and recovery workflow](../runtime/outbound-stream-operator.md)
for authenticated operations, retained old owners and inspection after a lost response.
