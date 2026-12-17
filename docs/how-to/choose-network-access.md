# Choose network access for a dependency

Start with the call the library makes. A package lock determines which code
you build. The node checks what that code can do when the capsule runs.
These recipes require specific compiler and host profiles. Check the
[version and supported targets](../start/development-changes.md) first.

| What the application does | Select | What to authorize |
| --- | --- | --- |
| Fetch a bounded HTTP response | [Buffered HTTP](../runtime/outbound-http.md) | The method, destination, path and allowed headers |
| Process a response incrementally or upload in parts | [Streaming HTTP](../runtime/streaming-http.md) | The HTTP operation and destination, with limits for the stream and chunks |
| Set connect and per-read timeouts independently | [HTTP phase timing](../testing/http-phase-timing.md) | The distinct phase provider, binding and grant |
| Talk to a TCP peer, for example an SMTP server | [Development TCP](../reference/standalone-streams.md) on a feature-enabled Linux node | The exact host, port, transport and stream operations |
| Receive an HTTP request | [Shared ingress](../reference/http-ingress.md) or [Java handler registration](../component-development/java-httpserver.md) | An inbound route and principal for the application |

An HTTP grant cannot authorize a TCP connection. A TCP provider cannot
enforce an HTTP path or strip a credential from arbitrary protocol bytes.
Prefer the typed HTTP profile for an HTTP client that supports it.
A strict transactional command must use an authorized [deferred effect](../development/deferred-http-installation.md)
for external delivery. A direct socket write cannot be rolled back.

## Match the client to a runtime

1. [Capture the dependency](add-application-libraries.md) and its transitive inputs.
   Check the [runtime matrix](../component-development/runtime-capabilities.md)
   for the constructors, waits and timers the dependency actually uses.
2. Select the matching application recipe below. Use its standard client API.
   Build offline and inspect the emitted imports. A dependency can compile
   successfully and still require an unavailable provider.
3. Match those imports to the [host profiles](../runtime/host-abi-profile.md#optional-host-profiles).
   Have the operator install the provider and bind it to the service.
   Grant the deployment only the operations and endpoints the library uses.
4. Test with a controlled peer. Check both the response and how many times
   the peer was contacted. Repeat with an ungranted port and verify zero
   contacts. A timeout after sending data can leave the remote outcome
   unknown. Reconcile the original operation before considering a retry.

| Guest | TCP recipe | What to check |
| --- | --- | --- |
| Rust | [Standard TCP](../../sdk/rust-standard-runtime/README.md#outbound-tcp-through-the-standard-library) and [lettre STARTTLS](../component-development/rust-authoring.md#required-starttls-with-lettre-and-rustls) | Select the sysroot that supplies the socket and TLS dependencies. Named addresses have a separate profile. |
| C | [IPv4 streams](../../sdk/c-guest/README.md#selected-literal-ipv4-streams), [libcurl with Mbed TLS](../component-development/c-standard-facilities.md#https-with-guest-side-tls) and [libcurl SMTP](../testing/outbound-stream-conformance.md#released-c-smtp-client) | A client that polls a pending connect needs the nonblocking companion. Code that copies a named IPv4 address needs the matching opt-in ABI throughout the build. |
| TypeScript | [Create a TCP project](../component-development/typescript-node-net.md) | Use the import runtime for the supported `net` and `node:net` APIs. For HTTP, compare the [Fetch profiles](../component-development/typescript-fetch-profiles.md). |
| Go | [Standard TCP projects](../component-development/go-authoring.md#standard-tcp-projects) and [guest STARTTLS](../development/go-smtp-starttls.md) | Select the network profile for the ordinary client and its TLS requirements. |
| Java | [Socket factories](../component-development/java-authoring.md#use-the-default-tcp-socket-factory) and [Angus initialization](../component-development/java-dependencies.md#managed-service-initialization) | Use the public transport constructor. Check [JSSE support](../../sdk/java-guest/README.md#guest-tls-with-jsse) separately for TLS. |
| C# | [IPv4 TCP](../component-development/dotnet-authoring.md#use-a-standard-ipv4-tcp-client) and [guest name](../component-development/dotnet-authoring.md#configure-the-public-name-seen-by-a-socket-guest) | MailKit can read its own name before connecting. The configured public name identifies the guest and grants no remote access. |

## Example: budget a named connection

Suppose a client resolves `mail.example.test` and connects to port 587.
For the [named IPv4 companion](../runtime/outbound-stream-profile.md#named-ipv4-addresses),
authorize `resolve-ipv4` and `connect` for that same name, port and TCP
transport. Allow at least two outbound requests for this sequence. A budget
of one can cover resolution and leave no capacity to connect. Include the
read, write and readiness operations the protocol needs.

A copied address still refers to the original grant. Do not turn the returned
number into a new numeric grant. An expired address or a replaced provider
requires a new authorized lookup. If the library upgrades to TLS, use its
supported guest TLS configuration and verify the peer name. The ordinary
node has no stream provider and the development node does not offer host TLS.

See the [protocol matrix](../testing/outbound-stream-conformance.md#finite-protocol-and-language-matrix)
for the tested combinations and [operator instructions](../runtime/outbound-stream-operator.md)
for installation, rotation and recovery.
