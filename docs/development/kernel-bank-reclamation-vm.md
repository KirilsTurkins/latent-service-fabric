# Fixed bank reservation reclamation

The normal provider remains Unsupported. The qualification-only bank entry
partitions the original atomic 1,048,576-byte metadata admission into two affine
524,288-byte guards before the factory can be entered. It adds no quota, ledger,
connection allowance or runtime permission. The remainder retains the original
pool owner. Inline guards remain covered by the existing size-based precharge.

Only the private retirement read of the same Resource's protected observation
descriptor can consume that Resource's bank guard. The original factory File
must already be closed; the complete fixed record, original birth/expiry and
deadline must match. Pure decoding, RequestAccepted, receipt drop, cancellation,
abandonment and failed entry cannot construct this authority. The observation
descriptor closes before the bank proof leaves the private flow.

Every outcome still quarantines the connection and original remaining owners.
Even authenticated Root return retains the other 524,288 bytes and original
4,096-byte observer reservation. This is a conservative quota partition, not a
measurement of complete VFS, LSM, allocator or native overhead. Whole native
quota refund, complete allocation closure, socket operations and production
enablement remain unqualified.

## Check the consumer

The [Linux example](../../crates/latent-streams/examples/kernel_bank_reclamation_vm.rs)
requires the development outbound feature. Compile it from the workspace root.

```sh
cargo check --locked -p latent-streams --features development-outbound --example kernel_bank_reclamation_vm
```

CI [compiles this example](../../tools/ci/suites.d/kernel-bank-reclamation-vm.json).
Execute it only in an isolated VM with the protected kernel observer.
A failed entry or ordinary close without a matching protected return record
must retain the full reservation. Only the matching bank return may release
its half. A successful build alone cannot establish that the kernel emitted
a return record.
