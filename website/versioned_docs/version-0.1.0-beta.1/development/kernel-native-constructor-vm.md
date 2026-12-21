# Native stream constructor in a Linux VM

Use this check to observe how a Rust stream provider acquires and retires a
protected kernel descriptor. The
[Rust example](../../crates/latent-streams/examples/kernel_constructor_vm.rs)
uses the qualification-only constructor in the
[provider](../../crates/latent-streams/src/provider.rs). That entry point
does not enable the normal stream installer.

## Select the image

Check the [workflow selector](../../.github/workflows/stream-native-factory-owner.yml)
and [VM inputs](../../tools/host_stream_kernel_native_vm_inputs.py) before
running the [qualification program](../../tools/qualify_host_stream_kernel_native_vm.py).
The ordinary descriptor tests, the C wire probe and the Rust constructor can
run independently. Record which one actually ran.

A replay requires the exact protected image, firmware, configuration,
kernel inputs and selection records. If the pinned artifact has expired,
report replay as unavailable. Use the [fresh kernel check](kernel-native-return-vm.md)
to make a separate observation with a new image. Run the Rust constructor
inside the isolated VM only. Host checks can exercise the C record parser.

## What to verify

1. Compare the pool before and after the normal installer returns
   `Unsupported`. It must leave the baseline intact. A loopback configuration
   grants no application access.
2. Open the protected device through the qualification method. Use the
   actual pending operation and its monotonic deadline. At readiness check
   the device descriptor, one connection, one maintenance permit and at least
   one MiB of backing allocation.
3. Retire the provider. The extra close job must return and the device
   descriptor must disappear. Require the connection, permit and backing
   charge to remain quarantined. No native capacity may be refunded.
4. Check the Rust child's exit and the supervisor's bounded read of the
   kernel post-return record. Reject fragments, missing data, overruns and
   expired reads. Verify the UART marker separately from the order observed
   by the supervisor. Reading the kernel log does not synchronize console
   delivery across CPUs.

The kernel observation covers the selected root and actor references.
A closed descriptor, process exit or serial marker alone cannot establish
that the kernel freed every socket or that a live node may reuse its quota.
This check makes no guest, DNS, TLS or production network call.
