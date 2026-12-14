# Security test specification

Use the [security model](../../docs/architecture/security.md) and [integrated runtime security checks](../../docs/testing/runtime-security.md) to identify the relevant provider, authority and isolation boundary.

Required tests include cross-tenant state denial, forged capability handles, expired handles, forbidden imports, signature rejection, untrusted AOT rejection, secret redaction, oversized payload rejection, call-depth exhaustion, fan-out exhaustion, malformed wire frames, and trust-class placement enforcement.
