# Synchronous Send in the .NET WASI HTTP profile

The maintained compiler source derives both default-handler synchronous `Send` methods
only when the existing captured TaskWait/CoreLib and standard HTTP profile are
selected together. Ordinary `new HttpClient()` construction stays intact. The
error-only profile keeps its original unsupported synchronous method.

## Send a request

Each derived method passes the original request and cancellation token to its
own unchanged `SendAsync`, then joins its original Task through `GetAwaiter` and
`GetResult`. The separately authenticated CoreLib supplies that join. It adds
no handler, task pump, request replay, host import, capability or budget.
`SendAsync`, request validation, body handling, cancellation and response
ownership retain their original implementations. The outer port therefore
keeps the original lazy handler/telemetry chain. Each port checks that every
other method is unchanged; the serialized product is reopened and checked as
in the existing port.

At entry, the outer synchronous method calls the original CoreLib
`CancellationToken.ThrowIfCancellationRequested` before `SendAsync`. The
compiler checks the existing method reference and token identity. An already
cancelled token therefore cannot start an outbound attempt or open a peer
connection. This adds no cancellation implementation to `SendAsync`.

## Asynchronous pre-cancellation

The same TaskWait-selected BCL derivation also checks an already-cancelled token
at the entry to the pinned `WasiHttpHandler.SendAsync`. The original 63-byte IL
preimage is authenticated separately. The prefix returns CoreLib's ordinary
`Task.FromCanceled<HttpResponseMessage>` with that exact token; it does not enter
the original async state machine or allocate its WASI request wrapper. For an
uncancelled token, every original instruction and the state machine remain
unchanged. The default outer handler still validates a null request first.

## Check the selected implementation

Use the [.NET workflow](../../.github/workflows/dotnet-guest.yml) to prepare
the tools and native test products. The
[standard HTTP runner](../../tools/qualify_dotnet_standard_http.py) accepts
`--synchronous-send` to exercise
`client.Send(request, HttpCompletionOption.ResponseHeadersRead, token)`.
Select `--pre-cancelled-async` in a separate run for asynchronous
pre-cancellation. Keep the two outputs in separate directories.

For either already-cancelled request, expect zero outbound attempts and no
peer connection. To test later cancellation use a peer that holds its
response after receiving a request. Check the original cancellation token,
the number of contacts and the final provider owners. Once dispatch has
started, cancellation alone cannot prove that the peer rolled back the
request. See [the HTTP profile](dotnet-standard-http.md).
