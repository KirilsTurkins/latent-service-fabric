# Verify a Java guest build and deployment

Start with the [authoring guide](../component-development/java-authoring.md)
to create a capsule. Use the [stateful walkthrough](../learn/create-a-stateful-capsule.mdx)
and [transaction checks](java-transaction-qualification.md) when the
component reads state or commits a change.

## Run the authoring checks

On Linux, use the [pinned tools](../../tools/toolchain.toml) and a fresh
output directory outside the checkout. Point `WASI_SDK_PATH` at the
unpacked SDK and `RUNNER_TEMP` at a private temporary directory.

```bash
python3 -B tools/qualify_java_capsules.py \
  --output "$RUNNER_TEMP/java-capsule-authoring" --wasi-sdk "$WASI_SDK_PATH"
```

The [runner](../../tools/qualify_java_capsules.py) builds the native tools
including a development test node. It generates projects outside the
checkout and compiles actual Java source. Review the
`https://latent.dev/build/java-capsule/v1` recipe separately when
authorizing a Java builder. A builder approved for another language
has no Java authority.

| Check | What to look for |
| --- | --- |
| Source and binaries | The SDK, WIT, schema, helpers, printed guide and selected native products have the same identities before and after the run. |
| Ownership | JVM controls exercise handle and response validation. The SDK components exercise capability access on the runtime. |
| Outbound HTTP | Test the [ordinary client and published library](java-standard-http.md) against the held peer. Inspect missing grants, early close and the outcome of a lost reply. |
| Signed node | Check valid and invalid greeting, word-count and shipping calls. A clock import still needs a grant. After each exception, exhaustion, cancellation, deadline or disconnect, verify idle owners and a fresh successful call. |
| Printed guide and servers | Verify both typed answers and a clean stop. Exercise both application and helper server variants on the shared listener. |

Open `QUALIFICATION-FAILED.json` first on failure. Use the recorded stage
to find the relevant build marker or command diagnostic. If the caller
disconnected it may have no terminal receipt. Check the held peer, idle
counters and next invocation before inferring cleanup. On success
`qualification.json` identifies the individual checks and the digest of
`node/workflow.json`.
## Runtime accounting

`engine.javaGuest` enables a profile distinct in compiler, prepared-cache and AOT
compatibility identity. Wasm GC instructions remain disabled. Wasm exception
support uses a fixed 4 MiB non-moving exception GC reservation, fully charged
before Store creation. Linear memory consumes the remainder of the same budget.
TeaVM's fixed 4 MiB managed heap, C allocations and canonical buffers are inside
linear memory. No per-service JVM or guest host thread is installed. The default
engine does not gain Java features or larger operator limits. Pooling and mixed
renderer installation are rejected for this profile.

Distinguish a reservation from resident memory. Check invocation memory,
fuel, provider ownership and cache counters alongside process-tree RSS,
high-water RSS and thread counts. Compare cold and warm invocations,
then compare dormant deployments. A shared cache and allocator may
retain memory after the last invocation. Check ownership counters to
establish retirement independently of RSS.

## Public contracts
The maintained TeaVM 0.15.0 C/WASI-SDK 29 path compiles actual Java sources.
Its supported language/class-library/dependency profile and explicit ownership
rules are documented in the SDK reference. Application JARs/build scripts,
reflection-based dynamic loading, JNI and host threads are not admitted inputs.
Native Rust tests also cover explicit engine policy, aggregate exception
reservation plus linear-memory accounting, separate Java source-bound builder
authorization and native/ledger clock-fuel synchronization.

Check the public signature before compiling Java. Empty records are
invalid component values. An owned or borrowed resource, even inside
another type, cannot cross the node's public JSON RPC boundary.
Imported capabilities can still use resources.

For specific runtime questions, use the [timer tests](java-standard-timers.md),
[compiler checkpoints](java-dependency-checkpoints.md) and
[collection checks](java-checkpoint-gc.md).
