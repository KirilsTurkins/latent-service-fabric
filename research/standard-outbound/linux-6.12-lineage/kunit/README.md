# Socket allocation lifetimes on QEMU and UML

Build and boot the pinned Linux 6.12.113 release as an unprivileged process on x86-64 Linux. The x86 build uses a fixed QEMU CPU for the userspace cases. UML runs the same suite on hosts that support tracing the guest processes and restoring their registers. A separate Q35 build uses three virtio-net PCI interfaces on a private Ethernet hub. The tests register individual allocations in the LSF lineage table and read their charges between reference drops.

| Kernel case | What keeps the owner charged |
| --- | --- |
| `userspace_tcp_fd_outlives_close` (x86 and UML) | An unprivileged process uses a prepaid socket for a loopback TCP exchange. It duplicates the descriptor, closes the original, sends a request and receives the reply and EOF. A kernel reference retains the socket charge across the final descriptor close. |
| `userspace_tcp_fd_outlives_close` observer (x86 and UML) | A second unprivileged process reads the original owner and socket generations through an inherited read-only descriptor. Its `poll` wakes on final release. After the next owner starts, the old descriptor returns `ESTALE` and `POLLERR`. [Userspace results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/linux-userspace-socket-observation-2026-12-08.json) |
| `userspace_tcp_active_close_waits_for_timewait` (x86 and UML) | A client shuts down its write side, reads the reply, and closes all descriptors. Its observer still sees the 2,048-byte TIME_WAIT successor until the original kernel timer releases the allocation. [Userspace results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/linux-tcp-timewait-admission-2026-12-08.json) |
| `userspace_tcp_inode_outlives_file` | The socket file and dentry retire while an independent inode reference still holds the charge. The final inode free wakes the observer. |
| `userspace_tcp_refuses_partial_file_budget` | A reservation that could cover all but the file is refused before entering any of the four allocators. |
| `userspace_dns_reply_outlives_file` | An unprivileged client receives a 1,232-byte EDNS reply. Its packet header and data remain charged after the UDP socket and file objects retire. The observer sees zero after both final frees. |
| `tcp_timewait_capacity_precedes_allocation` | A tracked socket with exhausted credit cannot enter the TIME_WAIT slab allocator. Its original charge retires normally. |
| `socket_and_packet_final_frees` | References to the socket, packet and data head survive socket close. Dropping the last references discharges their individual generations. |
| `last_clone_releases_shared_head_and_pair` | An SKB clone holds the shared data head and fast-clone slab pair until the last clone releases them. |
| `timewait_outlives_the_connected_socket` | A real loopback TCP connection enters TIME_WAIT through FIN processing. The successor remains charged after the connected socket is freed, until its kernel timer expires and its slab allocation is released. |
| `tcp_send_capacity_precedes_allocation` | Repeated TCP send-buffer allocations exhaust the socket's prepaid budget. An additional request never enters the allocator. Releasing a packet restores exactly one pair of allocations. |
| `loopback_send_uses_prepaid_buffers` | A real TCP send and receive transfer bytes on loopback. The send path prepays its fast-clone slab object and linear head. Both generations reach the final free hooks. |
| `virtio_xmit_releases_tracked_frame` (Q35) | One interface sends a charged fast-clone SKB and data head. The second interface receives the original payload. Both charges retire at their allocator free hooks after the virtio transmit descriptor completes. |
| `virtio_receive_page_survives_driver_removal` (Q35) | The third NIC opens with an empty receive ring. Its mergeable-buffer path prepays a page before allocation and posts descriptors backed by it. A separate reference holds the page across driver removal. The physical allocator return releases its charge. |
| `packet_list_releases_full_and_partial_bulk` | Linux frees a 17-packet list in two slab batches. The observer retains each generation across the allocator call and discharges both packet headers and data heads. |
| `napi_cache_retains_header_until_slab_bulk_free` | A real NAPI poll consumes a tracked packet. Its head is freed immediately. The header stays charged in the per-CPU cache until Linux returns the upper half to the slab allocator. |
| Two `fragment_page_outlives_*` cases | Two independent SKBs use different fragments of one page. A clone shares the first fragment. The page stays charged until both the packet data and the fragment cache have dropped their references. Both possible last owners run through the upstream page allocator. |
| `dns_reply_outlives_resolver_socket` | An IPv4 UDP resolver reads a 1,232-byte EDNS reply on loopback. A retained packet reference keeps the header and data charged after the resolver socket closes. |

The hooks are compiled under `CONFIG_LSF_STREAM_LIFETIME_KUNIT_TEST`. A pre-free hook captures the generation before the allocator releases storage. The completion hook uses that copied token. Unregistered sockets and buffers never enter the table. The test owns its loopback network and uses conservative per-kind charge sizes.

## Provider exchanges in the test kernel

The broker case runs the statically linked stream test binary under UID 65534.
It publishes the test service, opens a sealed session and uses its activation
budget and provider pool for a loopback connection. The kernel admits the
session's original scope before socket allocation. The first tenant cancels
a pending read after a partial response. Its loan must be returned before
the second tenant can reuse the same slot with a fresh scope and generation.
The second peer sends a split response followed by EOF. The encrypted case
repeats both sessions with the host TLS accounting implementation, a fresh
test root, hostname verification and a separate handshake for each tenant.
It checks the TLS reservation in addition to the socket lifetime.
The kernel holds a reference until the first
pending retirement response. Maintenance must return the activation and pool
to their starting values for each session. The test reports the activation
reservation and the kernel's outstanding bytes separately.

The node maintenance task drives both retirements. After the last slot is
free the test retires the lifecycle and requests driver shutdown. This
kernel accepts the bank handoff but has no final root observer. The broker
must report `LSFBANK 1 1` with zero occupied connection slots, one retained
bank and one maintenance owner. Reporting a fully drained node would refund
an unproved reservation. The driver exits once the test drops the lifecycle.
The installed node still refuses this experimental kernel profile.

The boot harness supplies the factory descriptor and bootstrap state. It
does not attest the image or qualify reclamation of the whole factory bank.
The same session test on a regular host uses the development TCP transport.

The provider cases compile `crates/latent-streams/src/kernel/native/stream_protocol.rs`
as a static library for the unprivileged client. It uses the same vectored file I/O and
reply decoder as the provider. The kernel builds `factory-stream-operations.c` with
`stream-operation-deadlines.patch` and a loopback test consumer. The archive retains
both inputs and the patched file under `compiled/net/core/`. Dated object checks
continue to bind their original sources. The child receives only the factory descriptor for the
client side. It opens its own loopback peer.

The client and the native provider share the socket state transitions for
pending connect, DNS fallback, half-close, close and final retirement.
After a successful send shutdown the client checks that reads remain possible
and writes are refused. Once closing starts, a concurrent readiness check
cannot dispatch. The test deliberately sends a separate stale lookup after
retirement to check the kernel response independently of the local state.

* `userspace_provider_retires_after_final_free` checks a foreign scope refusal,
  a nonblocking connection, a pending read, split replies, EOF and send shutdown.
  An attempted extension of the original deadline consumes no sequence number.
  A shorter expired deadline consumes exactly one authenticated exchange without
  sending bytes or consuming a queued reply. Close and retirement still work after expiry.
  An independent reference keeps retirement pending after close. The registry can
  recycle the original generation only after its allocation table drains.
* `userspace_provider_dns_fallback_shares_owner` returns a truncated UDP reply,
  then sends a length-prefixed answer over TCP. Both sockets overlap in one
  65,536-byte resolver context. A different TCP port must be refused.
* Three more exchanges run the platform resolver and its pinned Hickory
  parser against that loopback peer. A truncated UDP reply exercises the
  provider's shared TCP framing code with writes capped at 11 bytes and
  reads capped at 13 bytes. The resolver constructs A and AAAA
  questions with kernel-generated identifiers, follows a CNAME, checks
  address policy and serves a cache hit
  without another network exchange. Only one documentation address is
  explicitly permitted. A different address in the same range must fail
  without populating the cache. The test allocator serves resolver heap
  requests from a fixed 64 KiB arena, separately from the kernel owner,
  peer buffers and Tokio runtime. Both owners must drain. The static guest
  selects the locked getrandom library's Linux syscall backend because its
  initramfs contains no dynamic loader or device nodes.
* The named TLS cases start with a UDP query for `lookup.sdk.test`, follow
  the truncated reply over TCP and resolve a CNAME to `edge.sdk.test`.
  The original hostname stays in the TLS verifier. The application opens
  a separate connection to the selected address under the original scope
  and absolute expiry. A new lease requires the DNS context to have returned
  its prepaid allocation and completed the final retirement poll. Both
  TLS versions exchange application data. A trusted certificate valid only
  for the alias must fail. An answer for a different loopback address must
  leave the application listener untouched and allocate no TLS context.
  Only the controlled peer at `127.0.0.1` is permitted in these four tests.
* `userspace_provider_tls12_retires` and `userspace_provider_tls13_retires`
  negotiate the specified version over the provider connection, transfer 5,000
  application bytes across the client's 4,096-byte fragment boundary, read the
  authenticated reply and exchange close notifications before TCP shutdown.
* `userspace_provider_tls_name_denied` supplies the trusted certificate with a
  different requested name. The client must reject the hostname during the
  handshake and retire the original connection without sending application data.
* The issuer denial case uses an unrelated root. The maximum chain cases run
  both versions with eight certificates, a 32 KiB trust input and stapled OCSP.
* After one authenticated reply the TLS 1.2 peer omits its closure alert. The
  TLS 1.3 peer sends a second record missing its last byte. The client reads
  through the provider file in chunks of at most 13 bytes. No partial plaintext
  can escape. On physical EOF the provider's plaintext reader must return
  `UnexpectedEof` and the connection must still retire through the final free.

The test client uses separate static arenas for trust roots (64 KiB), TLS
connections (256 KiB) and DNS (64 KiB). Each total includes alignment, the
allocation bitmap and its lock and counters. The allocator refuses requests
that cannot fit a contiguous extent. During growth it keeps both extents in
the original arena until the copy completes, including across scope changes.
Each case checks every bitmap word after the actual operation and then tests
a cross-scope resize and a refused growth with the old contents intact.
This bounds the tagged Rust allocations in the test client. The loopback peer,
kernel, process stack and untagged runtime allocations have separate lifetimes.

The x86 and UML helpers run each exchange on a fresh 2 MiB stack mapping with
inaccessible guard pages at both ends. The same thread returns to its original
stack before sampling resident pages and unmapping the exchange stack. The
test checks an empty mapping before use and verifies unmapping afterwards.
The kernel log records one `LSFMEM` row per exchange. The four byte counts
cover resident stack pages and peak live payload in the root, TLS and DNS
arenas. Stack residency includes the loopback peer and context setup. It is
a sample after return, not an isolated measurement of client frames. The
write-only test report has no role in retiring the original socket.

The TLS client uses the provider's pinned Rustls implementation and the same
client configuration, fragment size and output queue limit. The unprivileged
test process writes fresh DER roots in a private directory on the booted
filesystem. The provider's protected file reader must reject a mismatched pin
before loading the correct roots. The process unlinks the files before the
handshake. The root arena includes loading and parsing the trust store.
The build obtains the libraries from the locked `latent-streams` test graph.
The boot test covers kernel object lifetime and the local trust files. It
does not establish the provenance of a deployed node's trust configuration.

The two maximum-chain cases retain all but the first byte of a 16 KiB
peer record while accepting a full 16 KiB application write. A partial
ciphertext flush leaves this write pending. The shared provider refuses
to enqueue another prefix until the original flight drains. Both sides
compare their full byte patterns before continuing to a smaller exchange
and closing the TLS connection.

The [first TCP run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48966161239)
observed eight final frees. Its [boot log and source](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48966161239/artifacts/16612824158)
cover the original single-part reply. The test consumer supplies the scope and
loopback device state. It exercises the native wire path without installing a
production factory or authenticating a node image.

The [18-case x86 run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48967126173)
passed both split exchanges with no skips. The TCP case recorded eight final frees.
The DNS case recorded twelve, including both socket files. The UDP and TCP
objects occupied 24,576 bytes together at handoff. One reservation stayed
in force until the retained UDP reference and the TCP transport had both retired.
[Kernel, source and logs](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48967126173/artifacts/16613672924)

## Run the prebuilt x86 kernel

Extract the `stream-lifetime-x86` artifact on Linux and install `qemu-system-x86`.
The guest runs the userspace cases with UID and GID 65534 over loopback.
No hypervisor, external network interface or host kernel changes are needed.

```sh
tar -xzf linux-6.12.113-stream-lifetime-x86.tar.gz
qemu-system-x86_64 -machine pc,accel=tcg -cpu qemu64 -nic none -m 1024 \
  -kernel bzImage -no-reboot -nographic \
  -append 'console=ttyS0 kunit.enable=1 kunit.filter_glob=lsf-stream-lifetime kunit_shutdown=reboot'
```

The [16-case run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48964508621)
passed with zero skips. Inspect `boot.log` in the archive for the KTAP results.
The [artifact](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48964508621/artifacts/16612189821)
also includes the kernel config, source overlay and the unmodified Linux archive.

## Run the prebuilt UML kernel

Download the `stream-lifetime-uml` artifact from the **Linux socket allocation lifetimes** workflow or use the archive from a local build. Extract it on x86-64 Linux. UML needs permission to trace its own child process and a writable filesystem that allows executable mappings. The two TCP timer cases each take about a minute.

```sh
tar -xzf linux-6.12.113-stream-lifetime-uml.tar.gz
mkdir -p uml-tmp
TMPDIR="$PWD/uml-tmp" ./linux kunit.filter_glob=lsf-stream-lifetime \
  kunit.enable=1 mem=1G console=tty kunit_shutdown=halt
```

In the original UML run, all thirteen cases and their enclosing suite reported `ok` in the kernel's KTAP output. The kernel embeds the userspace client. It runs under UID and GID 65534 during the exchange. This run observed two prepaid transmit allocations and an 8,192-byte socket charge after all file references closed. The final kernel reference released the charge. The archive includes the kernel configuration, boot log, license and source overlay. [Userspace results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/linux-userspace-socket-lifetime-2026-12-08.json)

## Run the prebuilt Q35 kernel

Extract the `stream-lifetime-q35` workflow artifact and its kernel archive on Linux. With `qemu-system-x86` installed, run the following command in the extracted directory. The three emulated NICs share an in-process Ethernet hub. Software emulation works on ordinary hosted runners.

```sh
qemu-system-x86_64 -machine q35,accel=tcg -nodefaults -m 1024 \
  -kernel bzImage -append 'console=ttyS0 kunit.enable=1 kunit.filter_glob=lsf-stream-lifetime kunit_shutdown=reboot' \
  -no-reboot -nographic -serial stdio -bios qboot.rom \
  -netdev hubport,id=isolated,hubid=0 \
  -device virtio-net-pci,netdev=isolated,disable-legacy=on,romfile=,mac=52:54:00:12:34:56 \
  -netdev hubport,id=peer,hubid=0 \
  -device virtio-net-pci,netdev=peer,disable-legacy=on,romfile=,mac=52:54:00:12:34:57 \
  -netdev hubport,id=rx,hubid=0 \
  -device virtio-net-pci,netdev=rx,disable-legacy=on,romfile=,mac=52:54:00:12:34:58
```

The serial console reports thirteen cases. One Q35 case sends a frame to the second NIC. Another opens and unbinds the third NIC while observing an outstanding receive-page reference.

## Rebuild from source

On Ubuntu install `build-essential flex bison bc libelf-dev libssl-dev patch python3`. Use Python 3.12 or later. The x86 and UML builds use the Rust 1.97.1 toolchain selected by the repository. Run the following from the LSF checkout with a new output directory on an executable filesystem.

```sh
curl --fail --location --output linux-6.12.113.tar.xz \
  https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.113.tar.xz
python3 tools/qualify_stream_linux_lifetime.py \
  --linux-archive linux-6.12.113.tar.xz --output "$PWD/uml-lifetime" --jobs 4
```

Use `--machine x86` or `--machine q35` and a fresh output directory to build either QEMU image.

The builder checks the archive length and SHA-256 against the existing release manifest before extraction. It writes the bootable archive and keeps the full build and source under the output directory. Hosted runs also retain the exact upstream archive alongside the bootable artifact.

The suite tracks the socket, SKB and TIME_WAIT lifetimes above. Protected image identity, production socket-factory provisioning, full device queue coverage and resolver allocations have separate qualification paths under #738 and #739.
