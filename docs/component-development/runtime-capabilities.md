# Guest API and runtime capabilities

Start with the [dependency workflow](../how-to/add-application-libraries.md).
Choose a profile for the APIs the library and its dependencies actually call.
Verify the final imports and run the relevant operations on the target node.
The tables below describe the current project choices. The
[machine-readable matrix](../reference/guest-runtime-capabilities-v1.json)
records individual source revisions and limits. It is a snapshot of
the combinations tested at those revisions. It neither restricts
package selection nor grants access. To run a check on the current
build, use the [guest runtime checks](../testing/guest-runtime-checks.md).

## Java

| Need | Supported path | Boundary |
| --- | --- | --- |
| Package data | [ClassLoader resources](java-resource-conformance.md) | Immutable resources with independent per-open stream positions |
| Call an HTTP API | [HttpURLConnection](java-httpurlconnection.md) and [phase timing](../testing/http-phase-timing.md) | A provider must support the requested timing contract |
| Schedule concurrent work | [Activation fibers and scheduled work](../runtime/java-activation-fibers.md) | Work belongs to the activation. General native threads and arbitrary monitor behavior are outside the profile |
| Connect a mail client | [Socket factories](java-authoring.md#use-the-default-tcp-socket-factory), [Angus](java-dependencies.md#managed-service-initialization) and [JSSE](../../sdk/java-guest/README.md#guest-tls-with-jsse) | The public Angus transport constructor and JSSE certificate tests use separate components |
| Serve requests | [Buffered HttpServer registration](java-httpserver.md) | The shared ingress owns the listener |

## Go

| Need | Supported path | Boundary |
| --- | --- | --- |
| Read application data | [Embedded Go resources](../testing/go-resource-runtime.md) | Capture declared files with their module |
| Call an HTTP API | [Standard clients and middleware](../development/go-default-http-libraries.md) | Review middleware retries separately from provider attempts |
| Run goroutines | [Scheduling, synchronization and timers](../runtime/go-activation.md) | Queue reservations, stack limits and the original deadline still apply |
| Use a network client | [TCP](go-authoring.md#standard-tcp-projects) and [SMTP STARTTLS](../development/go-smtp-starttls.md) | Guest TLS works on granted connections. No general DNS access |

## Rust

| Need | Supported path | Boundary |
| --- | --- | --- |
| Read resources or entropy | [Packaged resources](packaged-resources.md) and [entropy](rust-standard-entropy.md) | Compile-time inclusion does not expose a filesystem |
| Call an HTTP API | [WASI HTTP clients](rust-authoring.md#selected-ordinary-wasi-http-clients) and [default executor pools](../testing/rust-owned-thread-source.md#two-default-threadpools-with-wasi-http) | The sibling pool example needs ten Native owners. The smaller default limit cannot run that example unchanged |
| Use workers and timers | [Selected threading runtime](../testing/rust-owned-thread-source.md) | Use the matching sysroot, compiler checkpoints and executor. Tokio and Rayon are outside this profile |
| Open a stream | [Standard TCP](../../sdk/rust-standard-runtime/README.md#outbound-tcp-through-the-standard-library), [named addresses](../../sdk/rust-standard-runtime/README.md#named-ipv4-tcp) and [lettre STARTTLS](rust-authoring.md#required-starttls-with-lettre-and-rustls) | Select the recipe for the required transport. The address reference preserves the original authority |

## C

| Need | Supported path | Boundary |
| --- | --- | --- |
| Embed resource bytes | [C23 compiled resources](c-compiled-resources.md) | The compiler consumes selected immutable inputs. Writable scratch is separate |
| Call an HTTP API | [libfetch](c-authoring.md#ordinary-libfetch-http-profile) and [neon](c-authoring.md#plain-http-with-neon) | Use the documented method, header and body profiles |
| Coordinate workers | [Cooperative contexts](../development/c-runtime-context.md) and [thread preparation](../development/c-thread-preparation.md) | Only the selected pthread, C11 and timed wait surfaces run |
| Connect with libcurl | [TCP setup](../../sdk/c-guest/README.md#selected-literal-ipv4-streams) and [SMTP](../testing/outbound-stream-conformance.md#released-c-smtp-client) | Polling and copied named addresses require their respective companion profiles. Recompile all participants for the named ABI |

## TypeScript

| Need | Supported path | Boundary |
| --- | --- | --- |
| Import data | [Capture npm inputs](typescript-library-authoring.md) and [Buffer](typescript-buffer-profile.md) | Imported bytes and supported Buffer operations do not provide Node filesystem access |
| Call an HTTP API | [Buffered and phase Fetch](typescript-fetch-profiles.md) | Match the provider, streaming contract and timeout semantics to the selected runtime |
| Schedule callbacks | [Import runtime](typescript-import-runtime-candidate.md) and [published delay](typescript-published-delay.md) | The synchronous dependency profile does not supply the asynchronous Fetch engine |
| Use a socket | [Node-style TCP](typescript-node-net.md) and [verified TLS](typescript-network-compatibility.md#author-a-verified-tls-client) | Use the selected modules and peer verification. Public DNS and arbitrary Node APIs remain outside this profile |

## .NET

| Need | Supported path | Boundary |
| --- | --- | --- |
| Read manifest data | [Resource lookup](../testing/dotnet-resource-runtime.md) | No ambient host filesystem |
| Call an HTTP API | [HttpClient](../development/dotnet-standard-http.md) and [published clients](../development/dotnet-published-http.md) | Select the supported handler and body profile |
| Schedule managed work | [Task runtime](dotnet-task-runtime.md) and [finite waits](../testing/dotnet-finite-task-waits.md) | Test the specific wait, cancellation and callback APIs used by the package |
| Deliver mail | [TcpClient and public machine name](dotnet-authoring.md#configure-the-public-name-seen-by-a-socket-guest) and [SslStream](../../sdk/dotnet-guest/README.md#sslstream-client-tls) | The guest name is public application configuration. It does not expose the machine running the node or authorize a peer |

## Interpretation and updates

A successful build establishes compatibility with that compiler and selected
inputs. An invocation also needs an installed provider, service binding,
current authority and enough budget. [Choose network access](../how-to/choose-network-access.md)
before requesting permissions. A typed HTTP grant never authorizes raw TCP.

Check [runtime ownership](../runtime/activation-runtime.md) for what happens at
root return, cancellation and timeout. A completed callback does not prove that
every native allocation has retired. A lost reply does not authorize replay.

When a profile changes, update the relevant guide and table here.
Record a new measurement against its own source baseline. Keep
package observations in the [compatibility catalogue](../compatibility-catalogue/README.md).
