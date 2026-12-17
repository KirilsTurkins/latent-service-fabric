# Test suites

Rust unit and integration tests live with their crates and applications.
Repository and tooling tests live in [tools/tests](../tools/tests/).
Start with [validation](../VALIDATION.md) and the [shared invariants](../docs/testing/invariants.md).

| Question | Specification |
| --- | --- |
| Can a changed interface still serve existing clients? | [Compatibility](compatibility/README.md) |
| Does the backend preserve execution semantics? | [Conformance](conformance/README.md) |
| Do the actual node, clients and providers work together? | [Integration](integration/README.md) |
| What happens when a process or network operation fails? | [Fault injection](chaos/README.md) |
| Does live work keep its original charge until cleanup? | [Resource ownership](leak/README.md) |
| Does authority hold across tenants and failure paths? | [Security](security/README.md) |
