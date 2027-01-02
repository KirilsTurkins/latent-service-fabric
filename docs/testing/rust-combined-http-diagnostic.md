# Fixed Rust HTTP/thread diagnostic

Use this opt-in `local-experimental-v1` host to examine one byte-exact
Rust HTTP/ThreadPool component from `rust_catalogue/combined-corrected-v1`.
Ordinary binaries refuse this diagnostic profile. To build an application,
follow the [supported worker configuration](rust-owned-thread-source.md)
and [HTTP qualification](sdk-http-qualification.md#reading-the-rust-worker-results).

## Check a fixed component

The host admits only the selected final graph. To repeat this diagnostic,
you need the exact original compiler inputs for the selected catalogue.
The public compiler artifact has expired. If you have a retained copy,
check its raw core, composition, framed component and compiler recipe
against the catalogue before packaging. The host independently verifies
the transformed core and final graph. A new component needs its own review.

Run the retained-input check on Linux from a clean checkout. Set
`materials` to the directory holding the nine original files listed in
`crates/latent-component-threading/src/rust_catalogue/combined-corrected-v1/origin.json`. Choose an unused directory for `out`.
The command checks each member against the catalogue and fails on a
changed source, compiler recipe or component.

```sh
python3 -B tools/qualify_rust_thread_http_combined.py \
    --compiler-materials "$materials" --source-commit "$(git rev-parse HEAD)" \
    --output "$out"
```

The [worker HTTP check](../../.github/workflows/rust-worker-http-sdk.yml)
tests the fixed graph with the default and opt-in inspectors. Its signed
application comes from the current SDK. This check needs no archived input.

For a manual run of the retained component, build with
`latentd/development-rust-http-combined,latent-packaging/development-rust-http-combined`,
sign the fixed component, and start a
`rust-context40-combined-http-diagnostic-v1` node. First omit the native
thread grant. Expect a permission refusal with zero guest consumption and
no peer contact. Then grant all four capabilities and run the two-pool
HTTP program.

Keep the guest budget at 5,000 ms, 16 MiB, 1,000,000,000 fuel and eight
outbound requests. Expect four requests. A longer controller RPC wait
can accommodate cold compilation and delivery of the terminal result.
It cannot extend the guest deadline. Treat an unknown outcome as a
failure and avoid replaying the invocation.

Set `nativeOwners` to ten for this diagnostic. The fixed graph uses eight
PAL and stack owners plus capacity for two concurrent HTTP completion
fibers. The ordinary HTTP fixture keeps its own eight-owner ceiling.

All actual owners still share the same runtime Native ceiling and 16 MiB
activation ledger. Child admission still requires its separate native grant
and a distinct original Task; accepted child-start capacity is not recycled
on logical completion. Every actual mapping and its metadata remain charged
until physical drop, and cached child permits remain charged until Store
destruction. Other native-thread profiles keep refusing unadmitted stack
creation; a configuration name or package inspection cannot select this
combined path without the immutable final-graph proof.

HTTP invocation connection setup may wait behind the same client's one active
dial. This waits before allocating a socket or attempting protocol work, using
the already accepted request's original deadline, cancellation, authority, and
running-request ownership. The dial slot releases after setup, not after the
first response, so withheld response headers do not serialize independent
requests. Capacity exhaustion, backoff, poisoned ownership, and revocation still
refuse; an attempted dial or HTTP request is never replayed. Other callers of
the ordinary connection-admission API retain their immediate active-dial
refusal. The regression controls live in
`crates/latent-capabilities/src/broker/pools/client/admission/http_tests.rs`.

The original HTTP response headers stay withheld until the independent
sibling has consumed its partial body, parsed its first JSON response, and
issued the next ordinary request. Physical guest owners and real provider work
must be observed while the original request is held. A pass also requires
exact results, zero active provider counters, retired physical guest owners,
no foreign peer contact, deployment removal and clean node shutdown.

## Stack-boundary review

Check the component proof before creating the execution context. Both
admission paths share an activation budget and ledger. Each child start
requires its own Task and counts toward the start limit. Mappings retain
a live parent and prepay the memory and metadata charges. Verify that
failed unmapping keeps the charges in quarantine and cached permits
remain charged through Store destruction.

`tools/native_loader_boundary.py` records these reviewed source identities,
including the combined selector, without adding an unsafe allowance. Its mutation
controls reject removed or substituted proofs, substituted ledgers, expanded
limits, and added unsafe code. Native regressions separately execute proof
refusals, shared-limit admission, allocation rollback, duplicate child starts,
actual nested engine fibers, and physical retirement. The source tripwire is
not a replacement for these behavioral tests or the signed witness.

## Read failures without treating them as passes

`FAILED.json` records the failing stage. The `controls` directory retains the
actual CLI result, including uncertain outcomes. `rust-thread-http-peer-refusal.json`
retains the bounded controlled-peer observation when the causal gate refuses;
`rust-thread-http-terminal.json` retains a completed invocation before its
causal-order assertions are evaluated. Neither file is a success receipt.
The retained peer data excludes credential values; do not add raw request
headers or credential files to the artifact.

Check the source proof, fixed-byte refusal, engine compilation and node
selection separately. Process RSS describes the observed run. The 96 MiB
verification-work reservation applies only to this diagnostic profile.
