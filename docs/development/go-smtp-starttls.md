# SMTP and STARTTLS from Go

[Create a Go TCP project](../component-development/go-authoring.md#standard-tcp-projects)
with `--standard-net`. The generator selects `go-component-activation-v7`,
imports the stream interface and requests an outbound operation. Use the
[development provider](../reference/standalone-streams.md) on Linux. Publish with
an explicit TCP grant for the server and port, plus the required clock and
entropy capabilities. Supply the intended trust roots and server name. The
node owns the TCP connection and the Go guest performs TLS verification.

## Use the standard client

The following helper accepts a configured destination and a certificate pool.
Use the server's DNS name for `serverName`, without a port. A failed upgrade
returns an error before any application command is sent over the new session.

```go
package mailcheck

import (
    "crypto/tls"
    "crypto/x509"
    "net/smtp"
)

func Check(address, serverName string, roots *x509.CertPool) error {
    c, err := smtp.Dial(address)
    if err != nil {
        return err
    }
    defer c.Close()
    if err := c.StartTLS(&tls.Config{
        ServerName: serverName,
        RootCAs: roots,
        MinVersion: tls.VersionTLS12,
    }); err != nil {
        return err
    }
    if err := c.Noop(); err != nil {
        return err
    }
    return c.Quit()
}
```

`smtp.Dial` uses ordinary `net.Dial`. `StartTLS` upgrades that same connection
and repeats EHLO. The [SMTP workflow](../../.github/workflows/go-smtp-tls-runtime.yml)
checks TLS 1.2 and 1.3, a wrong peer name, an untrusted root and a fresh verified
connection. Its protocol probe sends no credentials or mail.

## Use a published client

The [captured module](../../sdk/go-guest/runtime/published-smtp-conformance/go.mod)
pins `github.com/emersion/go-smtp` for the installed client check. Its
`DialStartTLS` factory connects through the same declared endpoint. Use
[ordinary dependency capture](../component-development/go-dependencies.md) to
include the module in an offline build. The fixture runs its background worker
and backoff timer before connecting.

Treat a disconnect after sending DATA and before receiving the final SMTP
reply as **delivery unknown**. The server may already have accepted the message.
Reconcile delivery before retrying. The installed outside-module test covers
an acknowledged delivery, a recipient refusal before DATA, a lost final reply
after acceptance and a separate fresh delivery. The peer records each
commitment independently of the client's result.

## Resource limits

The compiler authenticates Go's private certificate cache source before
adapting it for the declared stream profile. The cache accepts up to eight
distinct certificates, 16 KiB per DER value and 64 KiB of DER in total.
Capacity is checked before copying or parsing a new entry. An existing entry
can still be read at capacity. The cache preserves the configured chain,
signature and hostname checks.

DER and parsed objects stay in the guest heap until Store destruction.
Budget for both under the [Go memory limits](../runtime/go-activation.md#size-the-invocation).
Application cleanup callbacks remain unavailable. A fresh invocation starts
with an empty cache.

Idle stream maintenance inspects the active connection's original policy,
publication and provider generation for revocation. A revoked idle connection
closes without another guest request. New calls and physical I/O continue to
use the final admission fence. This lets a guest handshake obtain system
entropy while a separate idle connection check is running.
