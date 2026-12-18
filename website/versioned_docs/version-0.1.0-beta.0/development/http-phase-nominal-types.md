# HTTP phase nominal resource dependency

The explicitly selected `latent:http/phase-timing@0.4.0` interface reuses the
original upload, body and chunk identities from streaming HTTP0.3. WIT resolution
implicitly imports that dependency. A phase-only component needs its resource
and value types; importing its eight old callable methods would additionally
require an operational legacy provider.

Runtime preparation already distinguishes the nominal dependency from an
operational import. Normal contract derivation and package/admission semantic
validation now recognize the same closed case: the exact phase interface must
be present, the original interface must have no functions, and every retained
named type and resource must have its original full structure and identity.
Only the unused legacy `response` record may be absent after normal component
emission; all other canonical types remain mandatory. If present, that record
is validated in full too. A partially callable old interface, other missing/extra/changed type,
lookalike resource, changed phase interface or nominal-only old world still
refuses. All comparisons consume the existing shared structural-work allowance.
The complete original legacy interface keeps its existing validation.

When contract derivation reports `component-interface-shape-mismatch`,
check the owner of the resource in both the source interface and the
emitted component. A compiler can omit the unused legacy `response`
record. The parser accepts that specific omission and the reviewed
readiness pruning. It rejects changed types, calls to legacy functions
and altered phase operations.

The [native and emitted-graph checks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39443901256)
exercise the owner comparison, malformed graphs and exhaustion of the
comparison budget. Verify the budget snapshot before and after a refusal
to catch an unexpected charge.

This recognizes descriptive types. It installs no provider, grants no legacy
operation, changes no default host profile and supplies no destination, credential
or stream authority. Fresh signed Java/TypeScript qualification remains separate.
