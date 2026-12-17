# Rust standard runtime source port

Select the owned thread profile for ordinary `std::thread`, supported
synchronization, `futures::executor::ThreadPool` and invocation-local
`futures_timer` calls. The compiler selects the platform implementations
for the captured graph. Libraries use their normal constructors. Clock-only,
HTTP and standard TCP projects have distinct build and admission requirements.
See the [runtime matrix](../../docs/component-development/runtime-capabilities.md#rust)
for the tested combinations.

See [worker scheduling and timers](../../docs/testing/rust-owned-thread-source.md)
for compiler checkpoints and the two-pool HTTP example. Use the
[native checks](../../docs/testing/rust-owned-thread-native-source.md)
to diagnose catalogue, admission or retirement failures.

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
[Apache-2.0](upstream/LICENSE-APACHE) texts accompany the original preimages.
Original LSF code uses [Elastic License 2.0](../../LICENSE). The license
expressions in `clock.rs` and `futures_thread_pool.rs` distinguish LSF changes
from the upstream Rust and futures code that retains its original terms.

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

Run `tools/qualify_rust_standard_tcp.py` with the pinned Rust binary directory, the five native products
from the signed stream job and a fresh output directory. It captures an external Cargo dependency,
builds offline, and runs its original source on both stock Rust and the signed node. The signed cases
cover missing and revoked grants, an alternate endpoint, send half-close, fragmented reads, a 16,403-byte
echo, a read timeout and a fresh call. Linux returned `WouldBlock` at its receive timeout and the
component returned `TimedOut`. The open Rust work includes general hostname resolution, reactor readiness,
TLS and composition with the owned-thread profile.

The unchanged external crate also set socket options through cloned handles,
dropped the original and split its writes and reads across the remaining handles.
The stock and signed clients both received `pong`. A separate exchange closed
on the final drop. Each exchange used one connection, two writes and one close
in the signed provider journal.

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
owners. [Authoring instructions](../../docs/component-development/rust-authoring.md#numeric-smtp-with-the-wasi-socket-profile) · [Wire and admission observations](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/rust-lettre-standard-smtp-2026-12-06.json)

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
cases finished with zero outbound contacts.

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

Use `tools/run_rust_stdio_reference.py` to check the platform implementation
against a controlled bridge. Check the [stdio workflow](../../.github/workflows/rust-capsule-authoring.yml)
for the signed guest path. An ordinary write needs a scoped grant and enough
remaining byte budget.

## Test the standard clock

The clock fixture calls `SystemTime::now` against the prepared sysroot.
Use a fresh output directory and set `CLOCK_TEST_SHA256` to the independently
reviewed digest of the admission test, including the `sha256:` prefix.

```sh
python3 tools/qualify_rust_standard_clock.py \
  --source-archive /owned/rust-src-1.97.1.tar.xz \
  --rust-bin /owned/rust-1.97.1/bin \
  --wasm-tools /owned/wasm-tools \
  --clock-admission-test /owned/clock_admission \
  --clock-admission-test-sha256 "$CLOCK_TEST_SHA256" \
  --output /owned/fresh-clock-attempt
```

Add `--clock-kind monotonic` for the monotonic variant. The admission test
exercises the original broker, fresh Stores and revocation. Select the same
clock in the application and its deployment.

## Native stack and task ownership

The guarded stack profile admits the root mapping against the activation's
native and host memory limits. The worker profile also reserves capacity
before each accepted child starts. Wasmtime can reuse worker fibers and
stacks, so budget for total starts during the activation. A join or a guest
completion flag alone cannot return the native reservation. Unused capacity
remains charged until the Store destructor completes. A mapped stack keeps
its lease until successful unmapping. Uncertain release quarantines the cell.

Every native child needs a distinct admitted task token. A bounded host
table retains consumed identities through Store destruction. Resetting a
guest context cannot reuse a token. Check [component verification](../../docs/testing/rust-owned-thread-native-source.md)
for the host selection and [scheduling](../../docs/testing/rust-owned-thread-source.md)
for worker, timer and HTTP interactions.
