# Check .NET HTTP content, task lifetime and tenant isolation

Run `python3 -B -m unittest tools.tests.test_dotnet_http_mixed` to check
the configuration, response accounting and cleanup rules. Exercise the
same cases against the signed application to check actual guest behavior.
The fixture uses the [ordinary HttpClient handler](../development/dotnet-standard-http.md)
and one execution cell. It exercises body handling and managed work on the
same signed component.

## Select the failing behavior

| Modes | Required observable behavior |
| --- | --- |
| 0 | Fifteen unsupported standard handler options remain catchable; the original argument-validation precedence and three false support flags remain |
| 1–2 | A single consumed response stream is shared, reaches real EOF and closes idempotently; copying to a caller-owned output does not dispose it |
| 3–4 | Headers-read and content-read requests remain genuinely incomplete behind a real peer body gate while a separately authorized sibling completes; default Task and AsyncLocal contexts remain distinct, while ThreadLocal follows the actual recorded managed thread identities |
| 5–7 | Normal StreamContent owns and disposes its source exactly once; an incomplete HttpContent producer queues initial bytes and admits sibling progress; a short declared-length upload fails after its original dispatch without retry |
| 8–10 | The unchanged request limit refuses extra bytes; a partial body retains caller-token cancellation and sibling progress; disposing a response closes its original unread body |
| 11–13 | Root return joins the real accepted child and its awaited finally before success; an uncaught root trap retains its separate terminal and physical-retirement oracle; a logically cancelled TaskCompletionSource cannot be overwritten by an accepted task's actual later body completion |
| 14–17 | Reserved cookies and an ungranted origin cause no contact, a 302 is returned without following its foreign location, and the next activation starts a fresh client/context |
| 18–19 | Original root cancellation and a shorter root deadline remain platform terminal outcomes while the real body is pending |

## Distinguish sibling progress from peer progress

Hold the suffix of one response. Let the guest consume JSON from a second
granted origin, check that the first task is still pending and send a
separately charged marker. Only then should the peer release the suffix.
A completed server write alone cannot establish that the guest processed it.

For cancellation and early disposal, preserve the order of the peer events
and check the final owners. If termination wins the race before the active
sample, report the observed result without assuming a live operation.

## Check two tenants

Give each publication a separate HTTP registration, credentials, pool,
origin and nonce. Prepare both without granting execution during setup.
Verify that neither tenant can contact the other's origin and that the
operator credential is scoped to its tenant. After cancellation and an
uncaught trap in one tenant, invoke the other and then both. Check that
each response contains only the expected nonce.

Provider limits remain 4,096 request bytes, 32,768 response bytes, 16,384-byte
chunks and two outstanding chunks. Managed runtime limits remain tasks 8,
executors 2, queued work 8, waits 16, timers 8, results 8 and native owners 8.
There is one execution cell, no larger fuel or memory allowance, and no new
default. The sibling cases use two explicitly granted primary origins so their
progress does not assume simultaneous dials to one pool key.
