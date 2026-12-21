# Isolated local service calls

Use an unprivileged Linux test account with the installed Rust guest kit, a
verified runtime installation, the normal `optimization-client` load driver and
the delegated measurement cgroup described in [performance](../performance/README.md).
Keep the build and results outside the checkout. The fixture accepts only the
reviewed Rust recipe and makes short-lived demo signatures for a disposable
loopback node. Never use these credentials or publications on a shared node.

```bash
umask 077
python3 -m tools.performance.local_build --kit "$RUST_KIT" \
  --installation "$INSTALL" --work "$RUN/build"
python3 -m tools.performance.local --kit "$RUST_KIT" --work "$RUN/build" \
  --installation "$INSTALL" --node "$NODE" --driver "$DRIVER" \
  --output "$RUN/pair"
python3 -m tools.performance.local --kit "$RUST_KIT" --work "$RUN/build" \
  --installation "$INSTALL" --node "$NODE" --driver "$DRIVER" \
  --chain --output "$RUN/chain"
```

The pair uses one installed target, which also works with beta.1. The chain
needs `additionalLocalServices`. It includes a separately signed intermediary
with its own grant for the leaf. The intermediary can answer directly or
forward to the leaf. The caller never receives a grant for the leaf.

Every case starts a real authenticated client and checks the caller digest,
the response and child consumption. Each guest checks that its instance is
fresh. Compare the cold direct call, first cold target and warm distributions
separately. The 16-byte and 48 KiB cases compute the same wrapping checksum
at each depth. Siblings execute sequentially within the single live-child
ceiling. Declared errors, traps and an unbound target have distinct expected
answers. A final successful call checks recovery.

`summary.jsonl` reports client latency, useful calls per second, server CPU
and memory, root fuel, elapsed activation time, child counts and cache
inventory after each window. Edge payload bytes count the useful string at
each crossing. They exclude JSON framing and internal copies. Subtract the
inline latency from the equivalent isolated call to estimate total hop cost.
For the capacity control, repeat either invocation with `--short-pool` and
a fresh output directory. This retains one fewer cell than the call tree
requires. The CLI must observe the guest's mapped capacity refusal twice,
then a correct independent reply. Compare `wall_us` with `command_ns` to
separate the service from process startup. A refusal is never useful work.

The result directory also contains private operator material and server data.
Only export the numeric summary.
