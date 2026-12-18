# Bounded HTTP response reason metadata

The broker response head can retain an optional raw HTTP/1 reason phrase.
`None` means unavailable; `Some([])` means an actual empty phrase. The retained
I/O buffer reserves its complete capacity, at most 512 bytes, until the head is
dropped. Existing result, metadata, host-memory and operation ownership apply.
Controls and DEL reject, with HTTP horizontal tab permitted.

Enable [phase timing](../testing/http-phase-timing.md) to expose the observed
reason through `latent:http/phase-timing@0.4.0`. The finite HTTP/1 observer
reads the status line before the parser can discard non-ASCII bytes. It keeps
the final response's reason across fragmented reads and clears the connection
slot before reuse. An informational response cannot supply the final reason.
The legacy streaming interface has no reason field. Other protocol versions
do not acquire a synthetic HTTP/1 phrase.

For [TypeScript Fetch](../component-development/typescript-fetch-profiles.md),
test a custom Latin-1 reason, an empty reason and the unavailable case.
The [transport tests](../../crates/latent-http/src/tests/responses.rs)
also cover oversized data and the capacity retained by an admitted result
after its session closes. Test the original owner through result release
and verify clean refusal paths before reusing the connection.
