# Owned Rust thread source checkpoint

The ordinary offline Rust SDK CLI can package an application that uses the
captured thread sysroot and the authenticated default ThreadPool ABI. A project
selects `rust-standard-owned-thread-v1` and supplies its usual captured Cargo
dependencies. The contracts tool and node for the 64-bit worker generation use
the same `latent-component-threading/rust-thread-worker-u64-catalogue` Cargo
feature. The operator selects `rust-context40-sync-cooperative-v1` on the node.
The builder retains the project's own memory, time and capability limits.

An outside library uses `std::thread::Builder::spawn_scoped` with an explicit
join and `Scope::spawn` with an implicit join. The workers borrow disjoint
mutable slices from the caller and rendezvous over a zero-capacity channel.
The library verifies its thread-local destructor has run when the explicit
join returns. Two independently captured packages produced the same values
on stock Rust and on two fresh signed calls per package. Each of the fourteen
signed calls in the two runs physically retired under the original project
limits. [Scoped worker results](evidence/rust-scoped-worker-borrows-2026-12-06.json)

Ordinary `Mutex` and `RwLock` guards now provide a cooperative scheduling
point after Rust has updated poison state, released the lock, and woken its
waiters. The owned-thread runtime checks its published child records every 64
guard releases. A private dependency alternated 32 mutex turns and 32 write-lock
turns between two scoped threads. Its spin loops have no explicit yield. Stock
Rust and the signed capsule returned the same result. All eight signed calls
retired their physical owners. A separate signed application used the same standard library
with two default HTTP worker pools, completed four requests to a real peer, and shut down cleanly.
[Lock progress results](evidence/rust-standard-lock-guard-progress-2026-12-08.json)

A failed public `Mutex::try_lock`, `RwLock::try_read` or `RwLock::try_write`
now counts toward the same 64-operation turn. The checkpoint runs after the
platform probe has returned. In each stock and signed workload, a worker
repeated the ordinary nonblocking call while its sibling held a conflicting
guard. The sibling resumed after at least 128 busy results, released the guard
and let the worker acquire it. The standalone node retired all eleven
invocations and returned its cell to service.
[Contended probe results](evidence/rust-contended-probes-2026-12-08.json)

The owned-thread build counts an incomplete public `Once::is_completed`,
`OnceLock::get` or `LazyLock::get` toward that same turn. Rust still checks
completion and performs the acquire fence before exposing an initialized value.
The scheduling point follows a negative observation, before accessing any
payload. Internal state checks during mutation and destruction bypass the
public hook. In the waits project the initializer holds publication open
while its sibling observes 128 incomplete reads. The sibling releases the
initializer and polls through completion before joining it. Neither side
uses spin hints or explicit yields. This covers those standard operations
and does not provide preemption for arbitrary atomic or computation loops.

The owned-thread Cargo profile also lowers a finite set of synchronized
loops in application dependencies. A complete leaf module must consist of
standard atomic imports and safe free functions containing a supported
scalar fold or one wait on a borrowed atomic. The test may load a flag or
compare an integer to a scalar parameter. A successful comparison exits
without a turn. A taken back edge reaches the same 64-probe scheduling
point as the standard spin hint. Acquire, relaxed and sequentially consistent
loads retain their original ordering. A boolean or zero/one integer lock using
`compare_exchange` or `compare_exchange_weak` may also loop on `is_err()`.
The turn follows a failed exchange. Acquiring the lock exits immediately.
For a boolean `swap`, a turn is allowed only if the previous value equals
the busy value just written. A contended swap or exchange can also contain
one empty read loop on the same flag with the same busy polarity. Both
loops get a scheduling point so a worker can release the lock while its
sibling is reading. All other accepted bodies are empty. The pass never
splits a read-modify-write.

A `loop` may also contain a single `if` that exits via `break` or `return`.
The condition can test a load or the success of a compare-exchange. The
checkpoint follows the entire conditional, so the successful path exits
before the turn. The ticket-lock example uses two scoped workers queued
behind a caller. The ticket counter wraps from `usize::MAX` to zero, and
each worker must observe the previous holder's update before releasing
its own ticket. A separate integer lock uses weak compare-exchange.

The [signed run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49096854975)
executed 45 worker calls and 43 polling and buffered-output calls. It repeated
each new lock under a different tenant and again under the original one.
All six lock results matched the native executable.

The [compiler pass](../../tools/rust_atomic_loops.py) records the source byte
offset, atomic type, ordering and recipe digest for each insertion. Capture
retains the original source and any vendor checksum alongside the derived
input. The offline build repeats the pass and checks the resulting files
before compiling. The pass skips packages with unsafe or no-std source,
build scripts as executable inputs, and modules with guards, callbacks,
macros or other work. Each source module is limited to 64 KiB and each
dependency to 64 sites. Other loops retain their original implementation.

The waits application builds two separately signed components from the same
captured crate and sysroot to stay within the callback verifier's function
limit. Its polling component runs an eight-round release/acquire handshake
in both directions. The original dependency has no yields, spin hints or
runtime references in either wait function. Native Rust runs the original
source. The signed case checks the published data on every round and waits
for the worker to join before the node checks physical retirement. The
exchange cases hold a lock while a sibling starts its acquisition loop.
After release the worker reads the published value and writes its reply.
All five atomic cases repeat under a foreign tenant and again under the
original tenant on the same node.

The owned-thread build also recognizes `std::hint::spin_loop` and completed
empty or full public channel probes. A captured crate alternated 16 turns per
thread using only atomic loads, stores and the standard processor hint. Separate
workers observed at least 128 empty `try_recv` or `try_iter` results, or 128 full
`try_send` results, before their sibling advanced. A full bounded channel returned
the original boxed value at the same address each time. The checkpoint runs after
the channel has released its private guards. The pinned core hint stays in the
allocator, thread-ID generator and internal channel backoff. All four cases
matched stock Rust and all 23 signed calls retired.
[Signed spin and channel results](evidence/rust-spin-and-channel-progress-2026-12-08.json)

The same scheduling counter covers unsuccessful `JoinHandle::is_finished`
and `ScopedJoinHandle::is_finished` probes. The public wrapper first reads the
original completion state. Only an unfinished handle contributes to the turn.
The worker receives a value after 128 unsuccessful checks. The caller then
polls without a spin hint until it can join. One worker returns a boxed value
and the other modifies a borrowed local. The join still establishes completion
and transfers the original result.

A worker kept a 2,097,152-byte vector across a channel rendezvous and read it
after its sibling released it. The stock and signed programs returned the same
capacity and checksum. The original activation recorded a 5,689,238-byte peak for the
empty vector, 7,851,911 bytes for the retained vector, and 5,689,238 bytes in
a fresh invocation. Each call returned the execution cell to service.
[Parked capture measurements](evidence/rust-parked-capture-2026-12-08.json)

The compiler's original core, derived public core, normal encoder output and
wrapped component each have a digest in `rust-thread-component.json`. The
native contracts tool validates the original executor graph and the actual
encoded component. It derives the packaged async WIT from that component.
Applications outside the verified ABI retain their ordinary linked core and a
compatibility report.

The owned-thread compiler also recognizes scalar reductions in captured
leaf modules. A function takes an unsigned accumulator and either a borrowed
slice of unsigned integers or a count. Each iteration copies the item and
performs up to sixteen bitwise or wrapping operations on the accumulator.
After the last assignment the same 64-turn check used by atomic waits lets
a runnable sibling proceed. Empty inputs execute no checks. Custom iterators,
mutable slices, callbacks and functions with other local state stay unchanged.

The signed scalar test publishes a request immediately before hashing 8,192
bytes and a second one before summing a weighted range. Each reply must be
visible when the computation returns, before the next wait or join. The
stock build checks the same two results without assuming a fixed operating
system scheduling interval. The [signed scalar trial](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49093701475)
exercised both reductions. The [subsequent lock trial](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49096854975)
also covered the wrapped ticket counter and the integer lock in captured
code. Other CPU loops still need a separate progress mechanism.

The outside project `neighbourhood-quantities` builds through the published
`futures-executor` thread-pool API. Two default pools exchange 83 over a
standard channel and return 84. Cold, warm and post-error calls each returned
`outside-quantities:84` on the signed standalone node. The same package
returned its declared application error and then greeted Ada. Each of the five
calls retired its measured runtime owners. [Signed observations](evidence/rust-normal-thread-package-2026-12-03.json)

## Optional futures-timer preparation

Prepare the owned Rust standard library with `--threads --timers` to compile the captured
`futures-timer` 3.0.4 backend. The ordinary `--threads` preparation keeps the ThreadPool
runtime used by existing applications. Two independently named dependencies exercised the
same create, reset, drop and await sequence. A third polled two delays, dropped the pending
one, then reset and awaited the completed one. Each returned 42 on stock Rust.

Normal authoring writes `rust-timer-object-origin.json` for the Cargo archives and
`rust-timer-native-source.json` when the installed worker host verifies the linked core.
Across all three applications, the host matched 516 functions, 931 data definitions and
6,492 relocated references. It found both typed callback addresses in the original timer
constructor. The existing thread-only component retained its digest and passed all five
signed activations with the same contracts tool. Signed timer execution still requires
verification of callback dispatch and wake ownership.
[Compiler, stock, native and signed results](evidence/rust-futures-timer-standard-library-2026-12-06.json)

## Two default ThreadPools with WASI HTTP

The ordinary Cargo builder also supports the selected async greeting ABI with
two independent default pools and the maintained WASI HTTP adapter. Prepare
the owned thread sysroot and HTTP runtime using their existing installers, then
install the worker-capable composer alongside the adapter.

~~~sh
python3 -B tools/rust_wasi_http_worker_composer.py --runtime "$HTTP_RUNTIME"
python3 -B tools/rust_capsule.py build "$PROJECT" --offline \
  --repository "$PROJECT_REPOSITORY" --output "$OUTPUT" \
  --standard-runtime "$THREAD_SYSROOT" --http-runtime "$HTTP_RUNTIME" \
  --contracts-tool "$CONTRACTS" --packager "$PACKAGER" \
  --executable-approval "$REVIEWED_CARGO_INPUT_IDENTITY"
~~~

The source world declares the async public API, activation, native threads,
monotonic and wall clocks, and streaming HTTP. The final package records the
four interfaces retained by the composed graph. WAC 0.11.0 wires the original
application to the prepared adapter and forwarding root. The host checks both
component envelopes and recomputes the original Cargo code and data proof.

Build the node with the Cargo feature `latentd/development-rust-worker-http`
and the package tools with `latent-packaging/development-rust-worker-http`.
On Linux x86-64 select `local-experimental-v1` and the engine threading profile
`rust-context40-worker-http-v1`. The operator supplies four independent
grants and ten Native owners for this programme. The node prepays the 96 MiB
experimental verification reservation from its source cache. Qualification of
the verifier's physical peak across all admitted inputs remains open.

The signed project used Waki 0.5.1 and golem-wasi-http 0.2.0. While its first
pool waited for response headers, the second consumed a partial body, decoded
JSON, and issued a second request. The peer observed four requests. The call
used 1,235,858 fuel and peaked at 12,577,726 bytes under the project's original
16 MiB ceiling. The missing-grant call spent zero fuel, the foreign peer
received zero connections, and all 18 active owner counters returned to zero.
[Signed observations](evidence/rust-worker-http-normal-sdk-2026-12-03.json)

The [12 December worker run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48970157030)
prepared the admitted publication before checking the missing native grant.
Preparation granted no execution authority. The refused call reached neither
peer. The next two calls used the same signed component and five-second budget.

| Root behavior | Peer requests | Fuel | Peak guest bytes |
| --- | ---: | ---: | ---: |
| Wait for both results | 4 | 1,257,215 | 12,574,775 |
| Return `queued` without joining either pool | 4 | 1,338,401 | 12,574,744 |

In the second call, the submitting function held the only sender of a channel
until its return. The second worker waited for disconnection before sending
its first request. The peer withheld the first pool's response headers until
the second pool had decoded a response and issued its next request. The
[signed report](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48970157030/artifacts/16614884865)
records the pending owners and their retirement for each call.

The selected target is Rust 1.97.1, commit
`8bab26f4f68e0e26f0bb7960be334d5b520ea452`,
`wasm32-unknown-unknown`, without shared memory or the `atomics` feature.
`tools/rust_standard_thread_profile.py` checks original std selector and Packet
preimages, preserves all other target branches, and composes activation-local
TLS, actual canonical child creation, logical identity, join/detach,
mutex/condition/channel waits, Parker, Once, RwLock and bounded timer waits.
The original ThreadInit, `rust_start`, Packet destructor and result consumption
remain unchanged apart from the selected Packet's final logical Result owner.

The runtime admits each original Task, Native, Result, Wait, Timer, Executor and
queue owner before the corresponding work or infrastructure publication.
System backing stays owned through its actual destructor and deallocation.
User values and the original mpsc/Arc allocations remain paid by the original
Wasm linear-memory limit. A logical Result or Task does not claim ownership of
an entire physical Arc allocation. The fixed tables are finite implementation
bounds, not replacement resource grants. Pure root calls and uncontended sync
do not bootstrap a concurrency runtime.

The bounded Wait registry also owns 32 fixed intrusive node slots in the
component's original linear memory. A slot is reserved before Wait/Timer
admission, initialized only after admission, removed before logical settlement,
and reused only after the node is no longer registered. This avoids inventing a
separate Native owner and System allocation for every temporary wait while
retaining the original Wait/Timer limits, identities and admission failures.
The compiler programme runs the 11 wait-driver controls and eight synchronization
controls, in addition to the ten TLS controls, before producing any sysroot.

Join waits for actual TLS completion and the separately authenticated final
frame/stack boundary, rather than a filled Packet alone. Ordinary waits use the
engine's eligible queue; only the known newly created Ready child uses explicit
promotion during initialization. A thread in an engine host wait is never
manually promoted. No Runtime/state borrow crosses a host admission, allocation,
wait, callback or user destructor.

The captured `futures-executor` 0.3.31 source overlay preserves the ordinary
ThreadPool constructors, original mpsc queue separation, original UnparkMutex
and enter protocol. It authenticates the package archive and four upstream
source files. Target selection does not enable a feature or replace host-side
build dependencies. Each real worker transfers one retained pool Arc into its
exact canonical PAL child. TLS and frame notifications are separate; release
follows actual context retirement on another live stack. Root drain never polls
user futures as a substitute worker. Accepted futures remain live through
their real future destructor and final wake-handle drop. Closing workers cannot
silently accept work: a continuation requires a separately admitted successor
generation, and old Close messages cannot close that successor.

Normal capture embeds the selected modules into the original authenticated
`src/lib.rs`. Only that existing file and its Cargo vendor checksum change;
generic dependency transformations remain replacement-only. The normal builder
reproduces the port from original CAS bytes and rejects a stale recipe, changed
output, unknown runtime version or changed archive. Local packages with the same
name do not acquire a registry runtime patch. The ordinary creator declares the
runtime and clock dependencies and includes them in normal binding generation.
Only the macro's `generate_all` option changes: application function bodies,
Cargo features, requested limits and grants stay intact. This source route has four focused
capture/Prepared/creator controls. Those source controls alone establish no
compilation; actual compiler observations follow below.

The first selected ThreadPool profile explicitly refuses `after_start` and
`before_stop` hooks with `io::ErrorKind::Unsupported` before pool owner admission,
channel or Arc allocation. Keeping a hook as a successor recipe would change
the original observable capture-Drop lifetime; dropping it would skip requested
successor callbacks. The original upstream hook test is retained as original
source and is not claimed to pass for this finite selected profile.

`rust_standard_sysroot_build.py --threads` prepares the jointly selected std
sources in an owned temporary tree and uses the existing locked offline build
route. It has a distinct build profile and conditional recipe, refuses combined
logging/entropy selection in this first profile, and never changes an installed
compiler. [Run 39833272771](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39833272771)
compiled this sysroot and the original context utility at source
`64effa838840fb50b95ee11f4dda64b883f1a3a3`. All 86 source identities and
27 manifest files were verified; the complete 29-file artifact is 76,683,777
bytes. Sysroot identity is
`sha256:e1aee58616abccac3a53516684c71210ac85e69979d598a49299efd9b40b5a72`.
The earlier nine std diagnostics remain failed historical observations. This
establishes compiler inputs only, with every runtime qualification flag false.

The explicit `rust-context` compiler utility composes the existing stack/entry,
root and original Native-admission transforms, preserving each intermediate
digest. Its separate final-component command verifies the existing native
admission routing. Both receipts keep runtime enablement, private executor graph
authentication and checkpoint qualification false.

The later source-only `--ordinary-core` route prepares the actual public WIT
core export and missing typed Native import without an application marker. It
attaches the context before canonical allocation, preserves each allocator
caller's actual stack pointer, and retains the installed root and logical
owners until the real post-return cleanup returns. Async drain and TLS finish
remain in the public export; the final detached postlude is still System-only.
Original allocator/post-return bodies are retained, not replaced with models.
Their complete private graph and callback behavior are not yet authenticated.
Run `39845781774` at `e54b298b241050f5ce3badc63d39b30a968b4df7`
compiled this new utility and passed all 70 source mechanism controls, including
the four new encoded cases. It rebuilt the selected std and completed normal
capture, then refused the original source/CAS archive's 32MiB expanded bound
before application compilation. It did not execute an application or guest.

The workflow's explicit default-false `application-diagnostic` input compiles
one ordinary captured `futures-executor 0.3.31` application using its default
ThreadPool constructors. The successful original diagnostic used `lto=true`.
The selected THREAD compiler boundary now records `profile.release.lto=false`
as an explicit Cargo configuration, preserving original application Cargo/CAS
bytes and other profiles while retaining compiler object boundaries for the
private graph. It reuses normal
source capture, Prepared checks, isolated compilation and exact executable
approval, retaining the actual core or first compiler/transform failure. It
does not open the production component selector, write BUILD-COMPLETE, package,
sign, invoke a guest or claim progress semantics. New source identities retain
the existing 256-file/16MiB bound; logs, 180-second command bounds, 600-second
diagnostic deadline and 128MiB aggregate artifact cap are unchanged. Full
compiler-distribution guards remain: cross-job installation metadata can differ,
so this joint job builds the selected sysroot with its actual compiler rather
than claiming automatic artifact reuse.

The THREAD `Prepared` boundary also checks the sysroot receipt's recorded
`compilerDistributionDigest` against the existing bounded inventory of the
actual compiler distribution. It repeats that check with the existing prepared
input rechecks. The inventory binds relative file paths and bytes for companion
executables, target/sysroot files and installation metadata; it does not bind
the installation root name, timestamps, file modes or empty directories. It
does not normalize installation metadata. Independently installed compilers can
therefore be refused despite identical `rustc` executables. The owner must use
the exact recorded distribution or rebuild the sysroot with its actual compiler.
The receipt remains a local builder assertion, not a publisher signature, and
this check does not open the private-graph, signed-component or runtime gates.

The original normal capture includes the complete native dependency closure,
including host packages. Its unique source/CAS exceeds 32MiB expanded even
though the observed partial archive compresses to 6,658,554 bytes. The diagnostic
therefore explicitly permits at most 128MiB expanded source/CAS in its one
32MiB gzip archive; the 4MiB individual-file and 32,768-entry bounds remain.
It retains the complete accepted lock and source/CAS byte inventory before
compression or an expanded-size refusal, and full digests before compression.
This preserves every original captured path and leaves the outer 128MiB cap
unchanged. It does not authorize larger compiler products or runtime enablement.

Run `39849348413` compiled and validated the original 207,732-byte application
core with ordinary `lto=true`, then refused `rust-root-linker-stack-range`.
The pinned linker placed its real stack at `[0, 1,048,576)`, while both the
selected runtime and context transform require non-null stack bounds. The
selected THREAD compiler boundary therefore explicitly passes the supported
`--no-stack-first` linker flag, placing the real stack after static data. It
keeps the original null, alignment, range and minimum-size guards and consumes
the actual linker-exported bounds; it does not manufacture post-link addresses.
Other profiles keep their original flags.

Run `39850836555` at `728f3b9715e6b763912e820124604db793436952`
passed the complete bounded compiler diagnostic and all final source, compiler,
isolation and Prepared checks. It compiled the authentic captured ordinary
application with `lto=true`, validated its 207,731-byte original core, derived
the 194,957-byte owned core and validated that output. Its actual linker stack
is `[25,664, 1,074,240)`, exactly 1MiB, within 17 initial memory pages. Static
data ends at 24,968; the derived core retains the original memory/data and
exported stack bounds. The complete retained artifact is 108,293,674 bytes.
All 169 Git source identities, 62 artifact rows and 7,094 archived source/CAS
entries were independently checked. This establishes the actual compiler
boundary, with every private-graph, canonical-body, checkpoint and runtime
qualification gate still false. No component or guest was signed or executed.

Run `39858644814` at `cfede0b2d663ea824102745882925efca39a95ca`
passed the selected `lto=false` compiler observation and all final original-source,
compiler-distribution, isolation and Prepared checks, including all 70 source
mechanism cases. Its authentic captured executor rlib is 301,772 bytes,
`sha256:00ef3bef5558e844bf12ccfa91906e15bea1ffd4e6dcedfb49e6dfb3c9f04b41`.
The original core is 262,563 bytes,
`sha256:425f6fbedf2835ce7ab5a2e126fbbd7564998c03703f9b360f04f859158ff203`;
the validated derived core is 247,965 bytes,
`sha256:051f03dfd7d98774a7b2a482a52bec86306e26d13ab556385f8d958806325ca3`.
The sole retained ZIP is 52,035,991 bytes,
`sha256:db72eff1f6e73ed5cb53a24c9ed5bc1876247299b8267b400efe126684b4c7ea`.
Its 66 closed files total 108,798,949 expanded bytes. All 64 artifact rows,
169 exact Git inputs and 7,094 original source/CAS paths (102,991,172 bytes)
were independently hash-checked. The same job rebuilt its strict sysroot;
this is no automatic cache/distribution reuse permission. The effective Cargo
configuration, actual rustc command output and authentic compiler-artifact row
are retained. This supplies original object inputs, not whole private-body,
canonical ABI, checkpoint or runtime qualification. Every such gate remains
false; no component or guest was signed or executed.

Run [39877020838](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39877020838)
at `28059f343bbd954e3e6614c5a24593897cc0c294` passed the rebuilt context
utility, all 72 source mechanism cases, all 12 actual Rust-emitted wrapper
engine outcomes, strict same-job std and the original captured application.
Its explicit std/application source-prefix remaps remove temporary source-path
bytes from the observed original private graph. Complete original-body and
relocation observations cover 469 function and 756 data definitions; five
private callback targets leave the ordinary table, and six checked owner
dispatches preserve the genuine Source fallback. These observations remain
source evidence until the immutable native catalogue and final component graph
independently authenticate them.

The original core is 262,436 bytes,
`sha256:583e2353a8405db569e61cb3269b3643aff39374c1e2d83cc970cc033604edec`;
the validated guarded core is 248,043 bytes,
`sha256:ba2014e3f4d14c428b93c100a011afbb2f7995436e858108292dbbd70a720519`.
Actual original linker memory reserves Root `[26,256, 1,074,832)` and a distinct
64KiB System stack `[1,074,832, 1,140,368)` within 1,179,648 initial bytes.
The original static result area is 25,544, disjoint from all 756 observed
private data ranges. Result tag/pointer/length are captured before accepted-work
drain and checked afterward; nonempty results must remain in original heap
memory. Canonical allocation failure reaches the source-bound `panic_fmt`
function 531, mapped to 532 by public preparation. Its installed System-only
trap precedes the original prologue/TLS/hook path; normal Root instructions
remain under the existing reencoder. The emitted controls prove that System
panic invokes no hook/context lookup and that normal Root panic retains its
hook. Failure/trap establishes no successful cleanup or refund.

The sole retained ZIP is 52,246,859 bytes,
`sha256:76e11dc5d099d353d027b5e946ec7624f5c7bc90110f4844fc9aff387f2afdc6`.
All 87 files (109,770,851 expanded bytes), 85 manifest rows, 217 exact Git
inputs (2,338,817 bytes), 7,094 source/CAS paths (102,991,172 bytes) and 8,977
accepted file references were independently checked. The compiler-distribution
identity is `sha256:16017bec70a8df1c23e841a42b08f8719f18d59f5f18310647bb61ed0d4201ca`;
its same-job sysroot identity is
`sha256:8b2b96e015168624bb2fd0b5f26eebf7b06496ba60d8f3d2968a32f2687086b4`.
The prior `ec11ecf` run's canonical indirect-path refusal remains recorded;
its distribution receipt is not reused. Normal builder, native catalogue,
canonical-body, checkpoint and runtime qualification flags remain false.
No normal component, signed Rust guest or runtime ThreadPool was executed.

The preceding retained compiler origin is
[run 41058624633](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41058624633)
at exact source `9106147f83a2e19c8b1be16b9eb5d55e39512bde`. Its job
`124073347987` passed and produced sole artifact `12978203439`, 55,102,784
compressed bytes with SHA-256
`6570db47d0c9657b3375d66c0ddd720cbc2c05fcce61b48d3d2b9ae7ff47dbf2`.
The retained four-member reader verified the 262,760-byte original core
(`sha256:32d45c689b53d41e6a4797e4a293c3a41ad5a3e7219407632101cf3858a18468`)
and 514,214-byte wrapped component
(`sha256:ad791f7486361d73f69b4b4a7b0bc57f5b5094d63cc3d5d2beddef560f9003dd`).
No executable from that compiler artifact is invoked during retrieval, and the
compiler observation alone still establishes no signed runtime result.

The current retained compiler origin is exact-head
[run 41094795688](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41094795688)
at source `79911762b366381d7dc61da12d1b5e9aba2b3222`. Job `124197667917`
passed the 29 native controls, 76 source controls, ordinary application compile,
Linux component proof and fixed retained-evidence bound. Its sole artifact
`12996890774` is 53,110,361 compressed bytes with SHA-256
`1adc79551de5dfd54255c9fba50346a18161eeec3d01c2c097f06e69b8251e86`.
Independent download verified all 125 archive members and the four selected
preimages, including the 262,561-byte repaired core
(`sha256:1016bc74d96585be6943d2b1396cf79ebd8f1fa66828a321d2ee251827431bcc`).
That core and the reviewed Linux envelope produce the 513,900-byte wrapped
component (`sha256:c6d1156c12cc8464682e49ccc1763c1c68a5347266d1e71efa2b7b786f2cefc5`).
The earlier artifacts and member identities remain recorded separately. This
compiler success still establishes no signed runtime result.

Signed run `41101952346` reached that unchanged application/library path at
component `sha256:c6d1156c12cc8464682e49ccc1763c1c68a5347266d1e71efa2b7b786f2cefc5`,
but the first `pools-cold` call trapped before producing a typed result. The
earlier stack-overflow label and per-key TLS hypothesis are retained as failed
historical diagnoses; neither establishes the current cause.

The bounded follow-up in
[run 41106326690](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41106326690)
at exact diagnostic source `48a6198bd31f88a4a3bd735dce03042de3a72918`
reproduced the same component, fuel (`422285`), peak memory (`5692098`) and
zero-effect trap. Its eight numeric frames put `Lease::acquire` at the panic
format branch for `TLS owner admission rejected`; panic bookkeeping then entered
`panic_count` TLS and the top frame reached the private stack-lower-bound guard.
The guard is therefore secondary, not evidence that a larger stack is needed.

Source reconciliation found the accounting defect below the unchanged library:
each context was already allocated under its own Native owner (or was the fixed
root record), yet its first bounded TLS entries required a second allocation and
owner. The repair embeds the first 32 entries in that context. Fixed-root entries
manufacture no owner; overflow blocks still require continuation-backed Native
admission before each actual System allocation, remain under the unchanged
linear-memory and owner limits, free before settlement and must leave a null TLS
table. The ten focused controls now cover fixed-root entries, dynamically owned
contexts, a 64-key inline-plus-overflow case and refusal of the 65th key under
the original two-owner bound.

Hosted compiler run
[41109207452](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41109207452)
at exact source `a9809cab6aa3021b29014bd8b80dd15922c93265` passed the
10 TLS, 11 wait, 8 synchronization and 76 source-mechanism controls, built the
owned sysroot and compiled the unchanged application. Its sole artifact
`13003202462` is bound by ZIP SHA-256
`22d2c3ab01c98d422159effe2ced1ae4b2dc3d62cdff67e734cdb8fab8a59d53`.
The native verifier then refused the stale immutable catalogue before component
encoding or guest execution. The retained original graph has the same 1,222
definitions and exactly three additional real relocation referents (5,312
total). The refreshed catalogue borrows 177,210 original body bytes with digest
`sha256:979aefc58089be437b59c6879431d86017332097c5e8ea55e5e9d8a673540bc3`.
It grants no runtime authority. A fresh normal-component proof and signed hosted
result are still required before runtime acceptance.

Hosted compiler run
[41111550257](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41111550257)
at exact source `07919b3e50adda76cc4bab551fa470d0b9b10379` retained artifact
`13003802395` with ZIP digest
`sha256:bf30a5c3cbec28efd4232713de07c77b6bf96ff0916f05ebf5ce5b00dbce64f6`.
All 29 native controls passed and 75 of 76 source-mechanism controls passed;
the final control refused before compilation and guest execution because its
fixed callback-isolated-core identity still named the previous catalogue. The
independent Python production emission already retained by artifact 13003202462
is `sha256:34eb2f704cae5a3f480a8975b3ca4e66b59311b65716118041c3cb1d72dfa182`.
The Rust verifier now binds that exact emission and the separately retained
complete source-derived core
`sha256:a1fd0ce4d9f557c88b2ff0df9ac0e7b99b25586bd6ddb2529f368339183faa27`;
the original synchronous pre-component core remains
`sha256:e7d643d2b2593158ba1a40fdd4fc9f4613123064d056f9bf39fa3adbaeb324d7`.
These are identity corrections, not runtime results or expansions of a limit.

Replacement compiler run
[`41113065282`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41113065282)
at exact source `9d9b4001bdefa57b6938c613d0fea13f8e638f83` passed all 29 native controls,
all 76 source-mechanism controls, owned-sysroot construction, the unchanged
application compile, independent source/native derivation and normal-component
proof. Its sole artifact `13004447135` is 53,113,028 compressed bytes with
ZIP SHA-256
`b7df73bbe827a016e45b1681db7304054a6d941c7d1844ebde87063417a58c37`.
The exact original core is 262,853 bytes with digest
`sha256:ae5b68cec5fa2d68cdd65eb669844e0d2dd75d8a3fc7563d8fc0a272866b9c7b`;
the 251,586-byte normal component is
`sha256:1f49c19d412b36f9a28c6e867298f5f149df40452a2b179fad7eee46578f3a8f`.
Those two exact hosted members are now the reviewed runtime preimages. Their
framed authenticated pair is 514,484 bytes with digest
`sha256:c88f911cf1304ae9daba6e738bd4fc5128fb4e0b491d7143558905a70f04cdcf`.
This run performed no signed invocation and grants no runtime success; the next
hosted gate must execute all five signed calls against this exact pair.

The first such gate, signed run
[`41115657241`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41115657241),
refused before guest entry because its older native executable still embedded
the original-object catalogue from `79911762b366381d7dc61da12d1b5e9aba2b3222`.
It could not authenticate this repaired component pair and reported
`corrupt-artifact` with zero fuel, zero peak memory and zero effects. Current-head
native producer run
[`41116286833`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41116286833)
then passed all 200 source-bound controls at
`9c0097fc4dee24c57e0cffbdf1963e47772b2ffc`; that producer result is not guest
execution, but binds the next signed gate to an executable compiled with the
same repaired catalogue.

The bounded diagnostic at exact head
`fb0e126a357468afd6538da2e5ee7a80e4f0a513` then reached guest execution with
the repaired component and trapped at function 279 offset 79. That byte is the
`unreachable` in the unchanged `ThreadInit::init` failure branch. Its compiled
predecessor shows the selected logical context's `CURRENT` handle was empty,
but Rust's persistent `ThreadId` still came from the target-native
`#[thread_local]` branch and held the root ID. On this no-atomics wasm target,
canonical threads share linear-memory statics, so that native TLS selection is
not a logical-thread boundary; `set_current` correctly rejected changing the
already-set root ID.

Exact-head diagnostic
[run 41123607091](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41123607091)
at `e2c83dd6c40f00db467016c975a84f1d9a97e54f` independently reproduced that
route after authenticating both the current native producer and the historical
failed component. Its sole artifact `13010052349` has ZIP SHA-256
`16fd6e9fa0e4bafb940cf0653d1a708c4c824d1158736f70df99a40eb21a5248`.
The exact 514,484-byte component remained
`sha256:c88f911cf1304ae9daba6e738bd4fc5128fb4e0b491d7143558905a70f04cdcf`.
The first call consumed 47,412 fuel, peaked at 5,692,082 bytes and produced
zero effects before `unreachable`. Its four numeric frames map to
`ThreadInit::init` (function 279, +79),
`std::sys::thread::lsf::runtime::entered` (248, +402), the component adapter
(561, +3), and `__lsf_rust_owned_thread_entry` (429, +39). The run is retained
as failed historical execution, not ThreadPool qualification.

The diagnostic consumer now accepts only that exact signed `guest_trap` /
`unreachable-code` terminal shape when a bounded numeric frame file was
actually retained. It reports `completed-with-fault`, keeps runtime
qualification false and does not reinterpret the trap as application success.
Ordinary runtime matching and every capability, fuel, memory, effect and
retirement requirement remain unchanged.

Exact-head diagnostic
[`41126387395`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41126387395)
at `e839a0c37191560167ca63968e63e26f4626653f` passed that bounded fault
contract. Artifact `13012450422` is 42,055,564 bytes with GitHub artifact
digest `sha256:3e105389ee152a2b6840039fc347dafd32d15c095507742eacde252fa6b0214c`.
The retained component is still
`sha256:c88f911cf1304ae9daba6e738bd4fc5128fb4e0b491d7143558905a70f04cdcf`;
the first call again consumed 47,412 fuel, peaked at 5,692,098 bytes, produced
zero effects and ended at `unreachable-code`. The programme result is
`completed-with-fault`, the node result is `diagnostic-fault-observed`, and the
same four numeric frames are retained. Runtime qualification, default
ThreadPool progress and ordinary ThreadPool qualification all remain false.

The source-matched compiler repair keeps `ThreadInit::init`, `set_current`, the
application and the executor unchanged. Only this explicit
`rust-context40-sync-cooperative-v1` sysroot selects the existing 32-bit
`local_pointer!` ThreadId storage, which routes both halves through the same
context-owned TLS table as `CURRENT`. Every other target retains the exact
upstream native-TLS condition. The upstream `current.rs` preimage is pinned as
10,501 bytes with SHA-256
`1084535565799fa30c42320309fa2cf4d95aacdfb022ce301b17b0a299e52109`;
focused selector/capture controls prove the transform is one reversible cfg
edit. A hosted sysroot/application/component build and real signed execution
are still required; this source diagnosis is not a passing ThreadPool result.

Hosted compiler run
[`41125356593`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41125356593)
at exact source `3f7f88abb1907234c8e2da3eb52570fd76cde878` passed all 29
native controls and 75 of 76 source-mechanism controls. It stopped before the
sysroot/application build, component encoding and guest execution because the
remaining complete source-derived-core assertion still named the former
catalogue graph. Artifact `13010103530` retains the exact current derivation as
`sha256:31712d97ca16f65283b8d535d38f19a64c3ad048fdd8e774bd652c9b589b8fe7`.
That identity now matches the separately retained catalogue origin; this is an
identity correction, not a runtime result.

Other validation includes source/preimage controls and metadata typechecks
with explicit public-wrapper/ABI ports. Earlier native source controls exercise
the actual registry, wait, TLS and lifecycle bodies with explicit reference
boundaries; they do not execute an actual canonical Rust child, rebuilt std,
published ThreadPool or signed component. Six current source-selection cases
cover exact inverse selectors, runtime closure, legacy recipe preservation and
captured executor refusal paths. Metadata typechecking supplements those cases.

The [signed Linux run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49051538730)
measured the following reservation peaks after each root retired. The cold,
warm and post-error pool calls had the same counts.

| Call | Tasks | Executors | Queued work | Waits | Timers | Results | Native owners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Plain greeting after error | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| Two pools | 5 | 2 | 4 | 4 | 1 | 2 | 8 |
| Sequential starts, bounded or fresh | 2 | 0 | 0 | 1 | 0 | 1 | 8 |
| Fresh park after pressure | 2 | 0 | 0 | 3 | 1 | 1 | 4 |

Each row returned one reusable Store. The parked call with two queued
invocations returned three. For that group the counters sum three separate
per-root maxima and cannot measure simultaneous occupancy or resident bytes.

The [guarded stack run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49054138857)
observed one mapping for the plain greeting (2,101,248 bytes), three for
each two-pool call (6,303,744 bytes) and two for sequential bounded starts
(4,202,496 bytes). While the read was parked the broker still held two
mappings. Each isolated interval ended with equal mapped and unmapped byte
totals. The sizes include guard pages and measure virtual address space.
The node's RSS sample covers the whole process.

The October compiler investigation identified five delivery requirements.
The signed December results above and the
[installed watch measurements](../development/packaged-developer-qualification.md#run-a-dependency-with-active-workers)
record the subsequent coverage for the selected profiles.

1. Bind the immutable host-owned original-object catalogue and recompute the
   complete normal component graph, including the distinct Rust40 cooperative
   ABI and exact ready handoffs.
2. Execute the normal captured target-side executor/std route with its complete
   original capture/patch identities; source integration alone is insufficient.
3. Authenticate the final private pool bridge callsites, table/callback targets,
   original Arc origin and all post-TLS/frame destructor paths. A private symbol
   or opaque serial alone is not authority to transfer or retire a pool.
4. Assemble and sign actual ordinary thread/default ThreadPool workloads and
   execute independent queues, eligible sibling progress, join/TLS/sync/timer,
   cancellation/panic/trap, limits, root-closing continuations and fresh-tenant
   cleanup under the original ledger.
5. Implement and qualify safe compiler checkpoints in reachable dependency CPU
   loops. Fuel termination does not establish fairness. Approved networking and
   reactor integration retain their separate gates.

The selected profiles cover the listed synchronization points. Arbitrary CPU
loops without a supported checkpoint, Tokio, Rayon and multicore execution
remain outside these measurements.

Rust panic locations include the path to compiled registry sources. The SDK
remaps those paths, the source checkout and the build directory when compiling
the trusted HTTP adapter. Two checkouts with separate Cargo caches produced
the same 293,637-byte adapter. The native verifier checks the complete routing
graph for that build and retains the previously signed graph. Seven changed or
unrelated inputs were refused.

A newly captured outside project ran on three fresh nodes with this adapter.
On each node the second pool completed both requests before the first pool
received its original response. The peer saw four requests and the foreign
endpoint saw zero. During an earlier cold run the five-second admission
deadline expired before guest entry. Each subsequent fresh node returned
permission denied for the missing grant and then ran the authorized package.
[Compiler, signed peer and deadline observations](evidence/rust-worker-http-reproducible-adapter-2026-12-03.json)

## 31 October: matched repaired compiler and ordinary native origin

Compiler [41189829966](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41189829966)
and native producer [41190176305](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41190176305)
both passed at exact source `e3f0edf822c10e84bbeede276174ac3217542afc`.
The compiler passed its original 29 native controls and all 76 library controls,
including current original-source derivation and normal-component proof. Its
actual framed component is 511,683 bytes,
`3948e0fc6d64dbf40914915ba0618f14cdd4a45e6e4762ecf6e0e801fac4f4c6`.
The ordinary native producer passed all 200 named controls and 91 exact command
stages for the same five source-bound products. Compiler/native authority and
runtime qualification remain separate; the immutable body catalogue origin
stays `f401e388a7542b8f9cd9bbd987dbcc65814262d6`.

The normal signed consumer now selects only those actual successful origins,
the exact four retained compiler members and that framed component. Previous
origin tuples and receipts remain historical. Its five original public calls,
32 MiB/5-second envelope, eight Native owners, grants, assertions and physical
retirement requirements stay unchanged. No diagnostic build is selected. The
five signed calls must still run successfully before guest progress is proved.


## Current-component bounded diagnostic after the first normal call failed

Normal signed owner [41191812242](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41191812242)
authenticated and signed the current 511,683-byte component
`3948e0fc6d64dbf40914915ba0618f14cdd4a45e6e4762ecf6e0e801fac4f4c6`.
Its first `pools-cold` invocation was dispatched and reaped but trapped with the
closed public label `guest-fault`: 298,549 fuel, 7,795,224-byte peak and
1,369,273 microseconds. All effect counters were zero; no call result or
five-call qualification passed. Retained audit shows completed register/settle
callbacks, but does not prove a private worker result or Native-owner peak.

This preserved diagnostic branch now uses the same repaired SDK/catalogue and
actual successful compiler/native tuples as that normal attempt. The original
bounded diagnostic feature, eight-frame numeric observer, exact node-source
identity and four reused source-authenticated native helpers remain distinct
from ordinary qualification. Only its diagnostic consumer's exact expected
public trap label changes to the actual current `guest-fault`; there is no
old/new fallback, normal assertion change, new frame type or observer expansion.
The underlying Trap and numeric location remain unknown until this existing
bounded owner captures the current component. Prior observations and full
provenance remain historical; no runtime qualification is claimed.
