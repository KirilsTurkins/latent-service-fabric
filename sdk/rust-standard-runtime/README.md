# Rust standard runtime source port

Select the owned thread profile for ordinary `std::thread`, supported
synchronization, `futures::executor::ThreadPool` and invocation-local
`futures_timer` calls. The compiler selects the platform implementations
for the captured graph. Libraries use their normal constructors. Clock-only,
HTTP and standard TCP projects have distinct build and admission requirements.
See the [runtime matrix](../../docs/component-development/runtime-capabilities.md#rust)
for the tested combinations.

The [signed worker and timer measurements](../../docs/testing/evidence/sdk-pr-2409-c11b41d/README.md#rust-worker-and-timer-measurements)
compare first, warm and no-worker calls, including native stack mappings.
The [two-pool HTTP run](../../docs/testing/rust-owned-thread-source.md#two-default-threadpools-with-wasi-http)
separately exercised sibling progress with pending headers. Compiler
checkpoints cover specific loop forms. Use the
[integration guide](../../docs/testing/rust-thread-development-integration.md)
and [earlier blocker review](../../docs/testing/rust-thread-integration-blockers.md)
to distinguish the tested compiler and component inputs from earlier
source-only trials.

Create a project with `python tools/rust_capsule.py new my-service --runtime-profile rust-standard-owned-thread-v1`
and build it with the matching prepared sysroot using `--standard-runtime`.
The ordinary Cargo compiler checks the application, selected dependencies and binding inputs.
After linking, the builder keeps the original module in `raw-core.wasm`,
the sysroot identity in `rust-standard-runtime.json` and the import counts
in `rust-thread-linked-core.json`. It checks the linked application against
the selected worker ABI before packaging it. A successful component build
records the transformation in `rust-thread-component.json`. For unsupported
combinations consult `compatibility-report.json` and the compiler log.

The 64-bit worker profile requires matching contracts and node builds with
`latent-component-threading/rust-thread-worker-u64-catalogue`. The node
selects `rust-context40-sync-cooperative-v1` and the deployment needs its
own activation and native thread grants. See the [build and execution
guide](../../docs/testing/rust-owned-thread-source.md) for the signed
controls, including the separate worker HTTP profile.

The original clock PAL implements the `std::time` platform
calls beneath ordinary `Instant::now` and `SystemTime::now`. It replaces
the pinned Rust 1.97.1 unsupported time selector with an LSF clock PAL for
`wasm32-unknown-unknown`. It preserves the upstream time representation,
checked arithmetic and epoch limits, and uses the exact synchronous canonical
clock imports. It creates no executor, task, timer, native thread or OS clock.

`tools/rust_standard_clock_profile.py` authenticates the official source archive,
retains the exact reviewed originals and emits a separate overlay and source
receipt. The checked-in original preimages come from Rust commit
`8bab26f4f68e0e26f0bb7960be334d5b520ea452` under MIT OR Apache-2.0; their hashes
are pinned in the helper. This source stage never alters an installed compiler
or sysroot. Application code does not inject an LSF executor or runtime patch.
The exact upstream [MIT](upstream/LICENSE-MIT) and
[Apache-2.0](upstream/LICENSE-APACHE) texts accompany the original preimages;
LSF overlays do not replace their attribution.

Source extraction alone does not qualify a profile. The rebuilt sysroot,
explicit builder selection and finite signed clock/stdio observations below
are separate from the early PAL reference tests. `no_std`/`alloc` sources remain
unchanged, and networking authority is separate. For selected ordinary HTTP,
use the [WASI HTTP runtime](../../docs/testing/rust-wasi-http-runtime.md).

Logical threads, TLS, synchronization and compiler checkpoints have additional
closed-profile experiments; use the [runtime matrix](../../docs/component-development/runtime-capabilities.md)
and [C/Rust continuation preparation](../../docs/runtime/wasmtime.md#selected-continuation-and-memory-profiles)
to find their exact boundaries. Neither a source overlay nor a successful
clock or stdio component qualifies general `std::thread`, default Tokio/Rayon,
CPU-loop fairness or a durable continuation.

The next source slice in `tls.rs` selects the unchanged pinned key-based std
TLS storage beneath ordinary `thread_local!`, including its alignment,
initializers, recursive initialization and destructor sentinel rules. The
backend uses canonical per-thread context slot 1; wit-bindgen's slot 0 stays
owned by its original implementation. A dynamically allocated context holds
its original activation Native owner; its first 32 bounded key entries are
embedded in that same allocation. The fixed root embeds the same entries
without manufacturing an allocation owner. Each overflow block is admitted
before its System allocation and keeps a separate Native owner, while all guest
bytes retain the original linear-memory limit. An accepted thread prepares its
context with the existing task continuation before start; closure does not
authorize new independent work. Physical overflow blocks/contexts free before
settlement. Bounded destructor cycles, destroying sentinels and nested
retirement stay fail closed.

`tools/rust_standard_tls_profile.py` preserves the exact official std originals
and stages only the target selector and TLS backend. The canonical register
and settle layouts come from an actual pinned wit-bindgen 0.62.0 generation;
`activation-abi.json` binds that public source observation to the original WIT.
No installed sysroot or thread implementation is selected by this source stage.
The runtime provider/grant, owned thread/export lifecycle, shadow-stack
save/restore on every suspension, engine resource admission and actual signed
std/thread/TLS proof are required before selection. Canonical thread primitives
alone do not establish those requirements or safe compiler preemption.

`tests/clock_native.rs` exercises this actual PAL source using explicit fake
host clock imports. Run that native reference harness with one test thread;
its evidence does not qualify a guest sysroot, component or runtime.

Run each `tests/tls_native.rs` reference case in its own native process with
one test thread and an aggregate bounded deadline. The deliberately retained
destructor-cycle/sentinel cases assert that owners remain charged on failure;
they are not reset, retried or reported as successful runtime retirement. The
native allocator trace delegates to the real `System` allocator and records
ordering, not guest allocator/RSS measurements or scheduling qualification.

## Outbound TCP through the standard library

Create a project with `python3 tools/rust_capsule.py new client --runtime-profile rust-standard-tcp-v1`.
The profile uses Rust 1.97.1 and applies a captured platform implementation to `std::net::TcpStream`.
Application and dependency code use ordinary numeric IPv4 socket addresses, blocking reads and writes,
read and write timeouts, send half-close, peer address reporting and EOF. `TcpStream::try_clone()`
returns a handle to the same connection. Read and write timeouts and send half-close apply to all its
handles. Each handle can read the remaining bytes, and dropping the last releases the connection.
A protected stream installation
and a grant for the exact destination, port and TCP transport are required. The installation sets the
lifetime transfer allowance on each connection. Individual WIT reads and writes carry up to 16 KiB.
The SDK gives the component a suspendable entry while keeping the dependency API synchronous.

`Read::read_vectored` scatters one response across nonempty `IoSliceMut`
buffers in order. `Write::write_vectored` gathers a prefix of the supplied
`IoSlice` buffers into one provider write. Each call transfers up to 16 KiB.
Advance the slices by the returned byte count before retrying. Empty vectors
transfer zero bytes. A pending nonblocking read leaves the buffers untouched.

`TcpStream::peek` returns the next available prefix. The first call uses the
normal provider read and charges those bytes immediately. The stream retains
up to 16 KiB in guest memory. Further peeks return the unread prefix without
requesting more bytes until an ordinary or vectored read consumes it. Clones
share the prefix, including after the original handle is dropped. A pending
nonblocking peek returns `WouldBlock`. The last handle releases the buffer.

`shutdown(Shutdown::Both)` requests a local abort through the granted
`shutdown` operation. After success all clones discard any peeked prefix,
return EOF on reads and reject nonempty writes with `BrokenPipe`. The last
handle still releases the connection resource. To keep receiving replies,
use `Shutdown::Write` to send FIN. Receive-only shutdown is unsupported.
Neither operation confirms remote delivery.

Stock Rust and both signed socket profiles exchanged 16,403 bytes across
unequal slices and a cloned handle. The signed clients each used two writes
and left the last three bytes of the receive buffer untouched at EOF.
[Stock and signed vectored I/O](../../docs/testing/evidence/rust-tcp-vectored-io-2026-12-06.json)

Run `tools/qualify_rust_standard_tcp.py` with the pinned Rust binary directory, the five native products
from the signed stream job and a fresh output directory. It captures an external Cargo dependency,
builds offline, and runs its original source on both stock Rust and the signed node. The signed cases
cover missing and revoked grants, an alternate endpoint, send half-close, fragmented reads, a 16,403-byte
echo, a read timeout and a fresh call. Linux returned `WouldBlock` at its receive timeout and the
component returned `TimedOut`. The open Rust work includes general hostname resolution, reactor readiness,
TLS and composition with the owned-thread profile. [Signed observations](../../docs/testing/evidence/rust-standard-tcp-2026-12-05.json)

The unchanged external crate also set socket options through cloned handles,
dropped the original and split its writes and reads across the remaining handles.
The stock and signed clients both received `pong`. A separate exchange closed
on the final drop. Each exchange used one connection, two writes and one close
in the signed provider journal.
[Stock and signed cloned-handle results](../../docs/testing/evidence/rust-tcp-cloned-handles-2026-12-05.json)

## Named IPv4 TCP

Select `rust-standard-tcp-named-ipv4-v1` with the matching rebuilt TCP sysroot
for one hostname lookup and one connection attempt per Store. Enable
`nonblocking` and `namedIpv4` on the installed provider and grant
`resolve-ipv4` and `connect` for the same hostname, port and TCP transport.
Ordinary `TcpStream::connect(("harbor.test", port))` performs both operations.
Budget two outbound requests. Each operation is subject to the original grant.

An application can also copy the IPv4 result of `ToSocketAddrs` and connect
to that exact endpoint. Rust's `SocketAddr` has no grant field. The bridge
retains a single immutable host reference, and all copies of the address
share the one attempt. A matching numeric value after resolution has the
same meaning as a copy. No numeric fallback, second mapping or retry exists.
The host validates the original reference at connect. A changed port or
address fails, and `connect_timeout` reports `Unsupported` because the named
operation cannot narrow the deadline. The numeric profiles still refuse
hostname resolution. WASI Preview 2's lookup omits the required port.

The only new Rust ABI symbol accepts a borrowed UTF-8 name and a port, and
returns an owned socket address or I/O error. The bridge never saves the
borrow. The std caller and bridge use the same pinned compiler. The new
WIT world includes the existing nonblocking world plus the address interface.

## Nonblocking TCP

Select `rust-standard-tcp-nonblocking-v2` at project creation to use
`TcpStream::set_nonblocking(true)` on an established IPv4 connection. Install
the optional nonblocking stream companion and grant access to the exact TCP
destination. The socket shares its mode with all handles from `try_clone()`.
A pending read or write returns `ErrorKind::WouldBlock`. Reading after the peer
finishes returns zero. Calling `set_nonblocking(false)` restores blocking I/O
and the configured socket timeouts. Connection establishment uses the ordinary
blocking connect path in both profiles.

Pass `--include-nonblocking` to the Rust TCP qualifier to run both profiles
from one prepared standard library. The stock and signed clients both observed
a pending read before a peer replied. They then switched modes through cloned
handles, transferred the reply and observed EOF. The signed journal recorded
one connection and one close for each exchange.
[Stock and signed socket results](../../docs/testing/evidence/rust-tcp-nonblocking-2026-12-06.json)

## Released Rust SMTP client

The optional `rust-wasi-p2-tcp-v1` profile uses the shipped Rust 1.97.1 `wasm32-wasip2` sysroot.
The SDK records the original compiler output and checks the public component interfaces after
internal composition. Policy binds the socket provider and composer digests to the dedicated
`https://latent.dev/build/rust-wasi-socket-capsule/v3` build predicate for new kits.
The provider observes a pending socket in intervals of up to ten seconds until the original
WASI deadline or a readiness event. Previously prepared v1 and v2 kits retain their original
provider digest and require their matching predicate.

Select `rust-wasi-p2-tcp-timers-v1` for a numeric TCP client that also uses
`std::thread::sleep` without a socket in its poll set. The compiler declares
`latent:runtime/activation@0.1.0` alongside the ordinary socket, monotonic clock
and random imports. Grant `wait-for` on the activation provider and configure
finite wait and timer limits. This profile uses the
`https://latent.dev/build/rust-wasi-socket-timers-capsule/v3` predicate.
The host can cancel the wait at the root deadline. A failed wait traps because
WASI poll cannot return an error. It cannot report early timer success.

Select `rust-wasi-p2-tcp-wall-entropy-timers-v1` for the same waits alongside
the wall clock and entropy grants used by STARTTLS. Use the same profile when
preparing the provider and generating the project. Its build predicate is
`https://latent.dev/build/rust-wasi-socket-wall-entropy-timers-capsule/v3`.
The encrypted mail example waits before opening a socket and checks that
omitting the activation grant prevents peer contact.

The Linux developer tool builder accepts `--build-rust-socket-runtimes` with
the Rust toolchain's `wasm32-wasip2` and `wasm32-unknown-unknown` targets installed.
It packages all four socket profiles using one Cargo fetch and checks each
provider against its own identity. The project selects a single provider.
The operator supplies separate grants and a supported node configuration.
The builder reuses the pinned WASI SDK 29 archive from the managed compiler
cache, or accepts an extracted copy through `--rust-socket-wasi-sdk`. It ships
the verified Clang, archiver and WASIp2 header subset with the SDK. Installed
socket builds unpack it privately when the dependency lock records executable
inputs. This supplies target tools for reviewed Cargo build scripts. Native
host FFI and unreviewed scripts remain unsupported.

Two independently captured Cargo libraries called the published lettre SMTP transport with a
numeric destination. Each signed component matched four stock client and peer outcomes. In the
lost-reply case the server accepted one message, the client returned an incomplete-response error,
and the next invocation established a fresh connection. All signed attempts retired their stream
owners. [Authoring instructions](../../docs/component-development/rust-authoring.md#numeric-smtp-with-the-wasi-socket-profile) · [Wire and admission observations](../../docs/testing/evidence/rust-lettre-standard-smtp-2026-12-06.json)

### Wall clock and system entropy for socket clients

Select `rust-wasi-p2-tcp-wall-entropy-v1` on both the generated project and its
prepared socket provider to use `std::time::SystemTime` and the stock WASIp2
`getrandom` backend. The wall provider supplies Unix milliseconds with one-millisecond
resolution. The random provider supplies the requested bytes or a secure 64-bit word
under the selected operation, per-call and activation limits. WASI exposes infallible
operations here. A refused secure request traps the invocation.

Authorize the `rust-wasi-socket-wall-entropy-capsule/v2` build type for a freshly prepared
wall-clock and entropy provider. Previously prepared v1 kits use their original builder policy.
Grant the publication the stream, nonblocking stream, monotonic clock, wall clock
and random interfaces. The getrandom 0.4.3 WASIp2 backend obtains each word through
`u64-value`. Code that calls the WASI random byte-list operation also needs `bytes`.
The original numeric socket profile keeps its own provider and signed build type.

Two signed invocations produced wall times within the host observation intervals and
independent random samples. A missing wall-clock or random grant was refused before
guest execution. An eight-byte operation ceiling admitted the stock word requests.
A four-byte ceiling stopped the invocation before it returned a value. All eight
cases finished with zero outbound contacts. [Signed observations](../../docs/testing/evidence/rust-wasi-granted-clock-entropy-2026-12-06.json)

### Required STARTTLS with lettre and rustls

Enable lettre's `smtp-transport` and `rustls-tls` features and configure `Tls::Required`.
The application connects to its granted numeric TCP endpoint. Its TLS parameters carry the
certificate name and trust root. The peer must complete certificate verification before the
client sends the envelope or message.

Build this profile with `tools/rust_capsule.py build` and pass `--wasi-sdk` the unpacked
WASI SDK 29 directory alongside `--standard-runtime`. The build binds the target C compiler,
archiver and headers to the executable-input approval for the captured Cargo graph. This lets
ring compile its C objects for WASIp2 inside the reviewed build environment.

Two independently named Cargo libraries used lettre 0.11.25, rustls 0.23.48 and ring 0.17.14.
Each signed client matched seven native SMTP exchanges, including TLS 1.2 and 1.3, a missing
or refused upgrade, a certificate name mismatch and a missing final reply. After the peer
accepted the message and disconnected, the next invocation delivered over a fresh connection.
[Signed and stock results](../../docs/testing/evidence/rust-lettre-rustls-required-starttls-2026-12-06.json)

## Owned std build and ordinary clock control

`tools/rust_standard_sysroot_build.py` now executes the clock-only overlay's
actual locked offline std build. The official authenticated source archive also
contains its vendor closure. The build owns a fresh source/target directory,
records the compiler distribution and each emitted library, and never changes
the installed compiler. Only libraries named by the successful Cargo artifact
graph are installed in the output: earlier failed-build libraries cannot enter
the new sysroot through a cache glob. The required
`-Zforce-unstable-if-unmarked` compiler flag preserves std's internal stability
checks on its dependency graph. TLS and thread overlays are not selected by this
clock-only build.

## Standard stdio profile

The owned clock/sysroot build now selects a pinned stdio PAL alongside clocks.
Its default PAL returns `io::ErrorKind::Unsupported` for nonempty stdin reads,
stdout/stderr writes and flush. Empty writes can complete with zero bytes. The
outer std wrapper no longer masks these errors as bad-file-descriptor success,
and this target's stdout buffer has zero capacity, so an ordinary buffered
`print!` cannot acknowledge bytes that will later be discarded.

The separately selected `rust-standard-logging-v1` authoring profile uses
`stdio_logging.rs` beneath unchanged `std::io`, `print!` and `eprint!` calls.
The compiler-owned `latent-standard-stdio` crate supplies one fixed intra-core
Rust-ABI symbol using the SDK's actual generated typed LOG binding; it registers
no application callback. Both sides require the same pinned compiler. Standard
output maps to info and standard error to error, with no guest-supplied identity
fields. Each synchronous call accepts at most 256 UTF-8 bytes and 16 vectors;
vectors are joined before decoding. Separate incomplete UTF-8 writes fail
explicitly. A false provider result, invalid field, unavailable provider, budget
exhaustion or reentrancy remains an error. No retry or hidden worker is added.
Flush has no buffered work and acknowledges only completed sink acceptance,
never remote delivery. Drop and failed panic reporting perform no hidden log.

`rust-standard-closed-v1` selects the same owned build with the concrete closed
stdio PAL. These explicit profiles require `build --standard-runtime` with the
current recipe/compiler/source/rlib-bound build receipt. Target-only Cargo
configuration leaves host build scripts and macros on their original sysroot;
captured builds mount the owned target sysroot read-only and retain its identity
in build materials. A prepared build receipt is a builder assertion, not a
publisher signature or an authorization. Declaring LOG installs no provider or
grant. The legacy stock profile still uses the unmodified prebuilt standard
library; no supported logging or concrete-Unsupported stdio claim is made for
that separate profile.

The eight host tests in `stdio_reference.rs` exercise the actual PAL files with
a synthetic bridge. `tools/run_rust_stdio_reference.py` also extracts the three
exact pinned upstream methods: the old write/write_all/flush Unsupported
assertions fail and the new reference passes. These controls do not qualify the
rebuilt std, generated binding, component or signed node. The later signed
observation below supplies the finite component evidence separately.

The new `Rebuilt Rust standard stdio and signed ordinary libraries` job is an
independent 20-minute child of the existing authoring job. It reuses only that
run's exact native five-product tuple and four original companion builds, then
builds closed and logging std from the authenticated Rust source archive. A
normal captured outside library calls only ordinary std APIs and a transitive
`include_str!` resource; original outside sources are removed before offline
component compilation. The existing signed runner retains all 27 original
outcomes and adds three closed-error/fresh calls, or two pre-admission denials
and fourteen logging/error/failure/fresh calls. Each new completed/fault call
requires process reaping and the original idle accounting samples. No original
job command, limit, signing rule or runtime budget is relaxed.

The first branch-native campaign at
[`c0814dbb`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39287224120/job/118189609658)
built both owned standard libraries. The closed profile compiled, signed and
completed all 30 required node outcomes with component
`sha256:573125eb56798d9f26a37800ca4989dacf1d7e21b81ca069a861ca549821baae`.
The logging application then failed compilation because its app-world macro
lacked the declared LOG interface mapping. Creators now reuse
`latent_guest::bindings::log`, preserving existing mappings and template bodies.
The normal compiler recipe excludes workspace Cargo metadata; explicitly prepared
standard-runtime profiles still capture and authenticate it. These corrections
required a fresh campaign. The later
[6ffab campaign](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39293312298/job/118210886706)
passed closed30 and logging43 with authenticated owned std, unchanged ordinary
library calls, all73 known/reaped outcomes and both clean shutdowns. All seven
jobs in that workflow passed. The historical compiler/helper ancestry remains
separate from the fixture source; later import/IDE repairs did not change the
exercised stdio implementation. This finite observation does not qualify all
APIs, concurrent logging callbacks or remote delivery.

`tools/qualify_rust_standard_clock.py` prepares an ordinary `SystemTime::now`
component using that emitted std graph and the pinned bindings/component tool.
Application code calls no SDK clock or executor. Its optional, explicitly hashed
`clock_admission` test executes this actual component through the production
broker, using the existing test fixture's cryptographic publisher/builder,
current grants, two fresh Stores, revocation and physical cleanup. The driver
captures the source, lock, tools, sysroot and actual component surface, and
retains failed attempts separately. Native policy/trust work stays on the
ordinary Linux temporary filesystem even when receipts are mounted elsewhere.

The maintained `Rebuilt Rust standard clocks and signed grants` job executes
both ordinary `SystemTime` and `Instant` controls through
`tools/qualify_rust_standard_clocks.py`. It authenticates the fixed official
Rust source archive, selects the exact signed clock harness from a successful
current Cargo artifact inventory, and runs separate locked offline sysroot and
component builds. Each component imports its own exact clock interface; each
case requires two fresh Stores, original-budget accounting, policy revocation
and complete sampled owner retirement. Bounded receipts retain component and
sysroot identities, command outcomes, fuel, peak Wasm memory and elapsed time.
This job's execution result is required evidence; adding the job does not itself
qualify a source revision. Its signed test publisher/builder does not establish
production builder authorization. Installed target selection, logical threads,
default executors and native-fiber retirement remain separate requirements.

For example, with the authenticated archive and tool executables already
provided by the maintainer:

```bash
python tools/qualify_rust_standard_clock.py \
  --source-archive /owned/rust-src-1.97.1.tar.xz \
  --rust-bin /owned/rust-1.97.1/bin \
  --wasm-tools /owned/wasm-tools \
  --clock-admission-test /owned/clock_admission \
  --clock-admission-test-sha256 sha256:<reviewed-executable-digest> \
  --output /owned/fresh-clock-attempt
```

This is a finite ordinary clock/component control. Its test signers do not
establish production builder trust, a distributed supported sysroot, default
builder selection or full #743/#689/#683 qualification. Logical threads,
per-canonical-thread native-stack admission, actual fiber retirement,
synchronization, timers, default executors/reactors, safe CPU-loop checkpoints
and unchanged HTTP-client execution remain separate unfinished requirements.

The separate `WasmtimeConfig::owned_native_stacks` profile admits one root
native stack through the original activation's Native ceiling and host-memory
ledger before the Store receives its fuel counter. It requires Linux x86_64,
on-demand allocation and explicit activation runtime limits. A poll-scoped
allocation context follows the invocation across executor threads. The host
allocates zero-filled guarded pages and retains the original reservation until
the actual `StackMemory` destructor successfully unmaps them. Unproven release
keeps the reservation charged and quarantines the execution cell. Additional
stack allocations fail before mapping; canonical thread creation remains closed
because its suspended metadata needs separate pre-start admission.

`tools/qualify_owned_native_stacks.py` reuses the exact current clock harness and
already qualified clock components. Its signed cases repeat the fresh Store
and revocation controls under this explicit profile. Native unit controls also
hold a real Wasmtime call pending, cancel it, and require physical stack release
before the original lease is reusable. The maintained clock job runs both
gates. Native execution is required before this source can be called qualified;
this foundation does not implement ordinary Rust threads, synchronization,
timers, reactors or default executors.

The separate staged native-thread profile reserves original Native and potential
stack capacity before every accepted start. Wasmtime 48 reuses worker fibers and
stacks across logical children, so this finite profile bounds total starts per
activation. A cached worker does not refund an unused reservation. Logical joins
and guest completion flags release no native capacity; unused reservations remain
charged until the actual Store destructor has completed. Actual mapped stacks
still retain their original lease through successful host unmapping. Unproven
physical release quarantines the cell.

Each accepted native child also requires a distinct original Task token. A
bounded host table records consumed tokens through Store destruction, including
after a mapping has actually retired. Copying a token or resetting a guest
context flag cannot bypass Task admission. Table capacity is charged before its
allocation under the same original host-memory budget.

The explicitly selected `owned_native_threads` profile recognizes the separately
authorized V6 support start operation and requires the guarded-stack profile and
original activation limits. It grants no authority; CURRENT stays V5 and frozen
activation WIT is unchanged. Only this explicit profile enables canonical thread
creation, and every executable component must first pass the shared final-byte
sole-consumer verifier. The ordinary Rust thread, futex and executor ports
remain required; this finite host mechanism is separate from those ports.

The staged post-link source transform now routes every linked-core call,
function reference, export and table/global initializer reference to raw
canonical creation through one exact stackless admission body. It validates
the prepared context, original Task token, canonical result and one-shot start
guard before invoking the actual primitive. The original ledger checks the
Task's live kind and admits Native support under the same registration lock.
No guest flag releases the resulting host reservation.

The separate root transform requires the linker's exact immutable
`__stack_low` and initial `__stack_pointer` range. It installs an admitted
Task/Native TLS context before the original Rust body, preserves numeric flat
return values, runs TLS cleanup on that live context, and detaches only after
the last translated frame. A final System-only postlude frees the logical
context before settling its owners. Bootstrap/reaper stack helpers accept the
original stack only while the lifecycle permits it and canonical context is
empty; active children retain their own checked stack. This logical cleanup
does not refund physical Wasmtime stack capacity.

The staged TLS/root lifecycle supports a compiler-owned lazy drain registry.
Pending accepted work prevents root TLS cleanup and owner settlement. Root
destructors and final std cleanup re-enter that drainer before entries retire;
the final detached System reaper releases registry bytes before its context and
Task leases settle. The ordinary thread PAL must install and implement this
registry; the hook and its 23 native source-reference controls alone do not
establish ordinary thread execution or accepted-work drain qualification.

The encoded-Wasm transform controls and separately executed native TLS source
reference cases exercise these source mechanisms. They do not establish a
rebuilt thread sysroot, accepted-work drain,
the std thread/futex API or actual signed child execution. Those requirements
remain open. The internal V2
context prefix is recorded in [thread-abi.json](thread-abi.json); CURRENT V5 and
the frozen activation interface remain unchanged.

The core transform uses `wasm-encoder` and `wasmparser` version 0.263.0.
Component assembly uses the separately pinned `wasm-tools` version 1.256.0,
whose encoded producer is `wit-component` version 0.256.0. A small explicit
WAT module-graph campaign uses that normal assembly and authenticates the actual
final main/private-thunk/fixup graph. It recomputes the fixed admission body,
requires the real imported Native start provider and a bounded original callback
table, and rejects raw-function lifts, mutable-table escape, duplicate creation,
parallel spawn, extra executable modules, dynamic code, repeated main/fixup
instances, guest admission substitutes and early component start. Normal nested
WIT interface export wrappers remain supported.

`tools/qualify_rust_thread_routing.py` runs two normally encoded positive
components and fifteen rejection controls within 180 seconds and 2 MiB of total
command output. Every changed component must pass the actual encoder's Wasm
validator before its verifier rejection can count as a control. Source and tool
identities are rechecked after the campaign, and failures retain a bounded
receipt. The maintained Rust clock job runs this additional campaign without
removing its previous sysroot, signed clock or physical stack controls.

This is a source-routing proof over transparent WAT controls, rather than a
rebuilt ordinary Rust thread program. The verifier emits no permission or
supported-profile claim. The explicit host profile consumes the same verifier
before ordinary `Component::new`, isolated-worker precompilation and native AOT
loading, including the sole authenticated native loader. Its closed compiler
bootstrap rejects unknown profile versions before allocating an Engine. A shared
factory Engine can exist before any component is known; no component is compiled,
loaded or instantiated until its final bytes are authenticated. The immutable
digest proof stays with `InstancePre`, is charged as retained metadata, and is
checked against the exact descriptor and selected profile on prepared-cache,
readiness, activation-start and immediate instantiation boundaries. Profile,
context ABI, one-Task-start policy and V6 interface identity enter ordinary and
native compatibility keys; default V5 identities retain their previous fields.

`tools/qualify_owned_native_threads.py` prepares a separate transparent WAT
mechanism fixture through the normal pinned encoder and the fixed transforms.
Its maintained signed node case exercises a real canonical child, per-context
stack accesses, the original protected Task/Native imports, fresh Stores and
prepared-cache reuse. It also requires child trap/fuel cleanup, copied-token and
total-start quota denial, wrong-kind denial, unstarted accepted work rejection,
a missing grant denied at binding publication before factory or Store creation,
and two correctly encoded but unauthenticated component rejections before
signing. Descriptive package inspection
opens threading syntax only after the same final-byte proof; it installs no
provider and changes no execution profile. All cases retain the existing finite 4 MiB
grant; the explicitly selected mechanism uses 256 KiB native stacks and three
Task/two Native slots. Actual native execution is required before claiming this
gate passed. This fixture executes no Rust/std source and establishes no ordinary
thread, TLS, mutex, condition variable or executor compatibility.

The [2026-10-16 mechanism evidence](../../docs/testing/evidence/rust-owned-canonical-children-2026-10-16.json)
binds the 48 recipe inputs to revision `21e24c85`, the actual native test binary,
three encoded components and nine signed executions. All sampled original owners
retired in each execution; 119 focused native controls also passed. Hosted CI and
the ordinary Rust standard-library port remain separate requirements.
