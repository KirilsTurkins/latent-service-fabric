# Send C stdout and stderr to the log provider

Set `runtimeProfile` to `c-standard-stdio-v1` in `capsule-project.json` and in any
captured dependency selection. Resolve and review the new lock, then use the
normal build, signing and admission workflow. The operator must separately
authorize the log capability and provide a finite `logBytes` budget. Neither
the profile nor the derived WIT installs a grant. For an application that
also needs clocks or entropy, use the [combined facilities profile](c-standard-facilities.md#combined-ordinary-libc-facilities).

| API boundary | Finite semantics |
| --- | --- |
| stdout / descriptor 1 | One accepted UTF-8 record per underlying write, level `info`. |
| stderr / descriptor 2 | Same ownership, level `error`. |
| Formatting and buffering | The actual libc formats values. An SDK-owned reactor initializer at priority 101 selects unbuffered stdout/stderr before ordinary default-priority dependency initializers, so successful ordinary writes do not depend on application shutdown glue. |
| Scatter/gather writes | At most 16 vectors per call. One accepted record contains at most 256 bytes and ends at a UTF-8 character boundary; a longer write reports the accepted prefix length so its caller can continue. Memory ranges used by the prefix and its complete UTF-8 are checked before host dispatch. Empty writes make no host call. |
| Encoding | UTF-8 may cross vector boundaries. Invalid, incomplete, overlong, surrogate or out-of-range sequences return `EILSEQ`; this is a textual log sink rather than a binary byte stream. |
| Budget / invalid input | Host budget exhaustion returns `EAGAIN`; too many vectors or host invalid-field errors return `EINVAL`, and invalid memory returns `EFAULT`. The original activation log ledger remains authoritative for every accepted record. |
| Unavailable / denied / rejected log | Return `EIO` with no success-labelled byte count. The existing log WIT exposes `unavailable` rather than a separate permission error; the port does not invent a more precise errno. |
| Descriptor queries | Only stdout/stderr have a non-inheritable write right. They report unknown file type and no terminal/seek/filesystem semantics. Other descriptors return `EBADF`. |
| Seek / close | stdout/stderr return `ENOTSUP`, other descriptors `EBADF`. No successful seek or close is fabricated. |

Successful writes mean the current host log sink accepted the record. They do
not acknowledge external export, durable delivery or a remote flush. The port
adds no replay, background worker, pending message queue or private log buffer.
Host-derived correlation, field restrictions, encoded-byte charging and sink
ownership remain in the existing host implementation. Arbitrary dependency
messages remain untrusted application content; callers must not put credentials
into them. A failure does not transfer an error string or a borrowed guest
buffer beyond its generated call.

The compiler captures the SDK adapter as part of the unchanged SDK lock,
derives a separate WIT world containing only the log import, and binds generated
application bindings, final contracts and runtime identity to the selected
profile. Tampering with the adapter or borrowing the clock profile invalidates
the build. The reactor initializer runs in guest activation memory, not on the
build host. No logging handle survives activation retirement.

## Check an application library

Use [the C workflow](../../.github/workflows/c-guest-authoring.yml) to
exercise ordinary stdio in a captured library and its initializer. Without
the log grant, admission must fail before guest execution. With the grant,
check the initializer's first record, stream severity, UTF-8 across vectors,
the byte ceiling and the error from a refused write. Invoke again to check
that buffering and error state do not leak to the next call.

Writable files, stdin, scratch storage, process environment, locale emulation,
binary stdio, concurrent libc calls, pthreads and async log helpers remain
outside this finite profile. Unknown final imports still fail component
validation. See the [C authoring guide](c-authoring.md).
