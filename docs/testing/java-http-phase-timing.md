# Connect and read timeouts in Java

Set `httpClient.profile` to `lsf.java.httpurlconnection.phase-timing.v1`
in the project. Select `teavm-activation-fibers-io-v1` with activation and
monotonic clock imports. The phase interface is
`latent:http/phase-timing@0.4.0` and requires host ABI V7 with its own
provider, binding and HTTP grant. Transaction authority cannot be combined
with this profile. See [HTTP phase timing](http-phase-timing.md) for the
shared behavior and [Java HTTP](../component-development/java-httpurlconnection.md)
for the streaming alternative.

Nonzero `setConnectTimeout` values select the provider's actual queue/DNS/TCP/TLS
connection-establishment boundary. Nonzero `setReadTimeout` values select response
headers and each subsequent provider read, independently. Zero remains an absent
phase timer. Neither setter extends or replaces the original activation deadline.
Only the new typed connect/read timeout outcomes become `SocketTimeoutException`;
original root interruption retains its root outcome or `HttpFailure` code and
cannot satisfy a phase-timeout assertion. A timed-out header operation retains its explicit uncertain-completion
cause. Failed operations preserve the first exception and never recreate or
replay an upload or body read.

Response-message metadata uses actual bounded Latin1 reason bytes: unavailable
is `null`, observed empty is `""`, and no status-derived phrase is synthesized.
The selected body owner is acquired before validating those bytes so a malformed
result closes that owner. Existing request/body/chunk bounds, redirect refusal,
header ownership and immutable views remain in force. HTTPS remains explicitly
unsupported. A TCP or streaming grant cannot authorize this interface.

## Isolate timeout causes

Use the [phase runner](../../tools/qualify_java_http_phases.py) and hold
the connection, headers or a later body read at the peer. Keep the root
deadline longer than the selected phase when testing the phase limit.
Repeat with a shorter root deadline and with explicit cancellation.
Compare the exception, first failure and peer contact count. A failed
getter must not open another request.

## Isolate tenants

Exercise two publications against different origins on a shared cell.
The [tenant checks](../../tools/java_http_tenant_node.py) cover origin
selection, timeouts and cleanup.
Give each tenant its own installation, credentials, configuration digest
and grants. Prepare each publication at the observed lifecycle generation.
The reply must have `prepared: true` and `executionAuthorized: false`.

Use an authorized invocation to check the selected origin. Try the
other tenant's origin and check for zero contacts. Repeat after a timeout
or cancellation. Inspect provider and Store retirement before deciding
whether the node can safely reuse capacity.
