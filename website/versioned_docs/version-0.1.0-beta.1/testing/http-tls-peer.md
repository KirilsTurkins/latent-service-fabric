# Controlled HTTPS peer

The additive `TLSPeer` uses the existing HTTP parser, credential checks, vectors,
gates and socket/contact limits over real TLS1.2/1.3 with HTTP/1.1 ALPN. Each
accepted socket occupies its original slot during the handshake too. Handshakes
have a five-second deadline inside the original peer lifetime. TLS readiness
resumes the pending read or write, retains an unaccepted write buffer unchanged,
and drives already-decrypted bytes without releasing an explicitly held gate.

Fixture origins are HTTPS loopback endpoints. A disposable certificate names
the loopback IP; its separately scoped trust root is an explicit operator test
input. Credentials remain private fixture inputs. Neither private keys nor
authorization values enter observations, guest packages or snapshots. This
transport fixture advertises JSON, error-status and held-header/body vectors;
the existing plain HTTP redirect vectors are explicitly unavailable here.

The portable checks cover readiness direction, pending buffers, bounds,
ALPN, held gates, CLI startup and typed receipts. Run six transport cases
on Linux. Check parsed JSON over TLS 1.2 and 1.3, a wrong hostname, an
untrusted issuer, retirement after a stalled handshake and an early TLS
body close. Generate the disposable key outside the output directory.
Retain the public certificate, tool and source identities, peer contacts
and teardown result.

[The process peer](../../tools/standard_http/process_peer.py) accepts
`--certificate` and `--private-key` together. Omit both for plaintext.
An incomplete pair, relative path, oversized file or nonregular input
must fail before opening a listener. Run a domain request with each TLS
version. Reject a wrong hostname without sending an HTTP request, then
verify the peer's final observation and subprocess exit.

These tests exercise the encrypted peer. Signed consumers separately
verify the actual guest, grants, application outcome and physical
retirement. A successful peer handshake establishes no kernel memory bound.
