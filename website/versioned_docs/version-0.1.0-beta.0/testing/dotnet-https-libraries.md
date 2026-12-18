# Check .NET clients over HTTPS

Use the [HTTPS workflow](../../.github/workflows/dotnet-https-libraries.yml)
to exercise [Flurl and Refit](../development/dotnet-published-http.md)
through the typed HTTP provider. The provider owns the TLS connection.
The grant does not authorize raw TCP or provide a general client socket.
Use an explicit test trust root and disable public roots for this check.

## Check trust, identity and cancellation

The trusted profile requires eleven real signed outcomes: both libraries parse
the domain body and 404/500 responses, both cancel genuinely held headers, an
ordinary body stream is disposed early, and fresh invocations use both default
clients. Four further independent nodes require each library to reject a
trusted certificate with the wrong name and a server whose issuer is absent
from the explicitly installed trust roots. Those four refused handshakes must
send no HTTP request or credential.

Certificates and private credentials are disposable fixture inputs. The public
receipt retains the server certificate and the actual operator trust bytes;
private keys and authorization values are excluded. Root inputs are installed
through the normal typed HTTP provider configuration, with public roots off.
The original request, root, activation, timer, queue, memory, fuel and cleanup
bounds remain in force. Each result must be charged, resolve the same signed
component and complete the original physical/provider retirement checks. All
five nodes and TLS peers must be reaped. Each refused client gets its own node
and peer so that its result must include a distinct failed handshake rather
than inheriting any provider failure state from another call.

When a test fails, separate the observations at the TLS peer from the
HTTP request count. A refused TLS handshake can make a TCP connection
without sending any request headers. Check [the adapter boundary](../development/dotnet-standard-http.md)
before changing the library's error handling.
