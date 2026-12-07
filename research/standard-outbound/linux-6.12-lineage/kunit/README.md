# Socket allocation lifetimes in User-Mode Linux

Build and boot the repository's pinned Linux 6.12.113 release as an unprivileged x86-64 Linux process. The suite uses Linux TCP, SKBs, slab allocation, RCU and the normal TIME_WAIT timer. It registers individual allocations in the LSF lineage table and reads their charges between reference drops.

| Kernel case | What keeps the owner charged |
| --- | --- |
| `socket_and_packet_final_frees` | References to the socket, packet and data head survive socket close. Dropping the last references discharges their individual generations. |
| `last_clone_releases_shared_head_and_pair` | An SKB clone holds the shared data head and fast-clone slab pair until the last clone releases them. |
| `timewait_outlives_the_connected_socket` | A real loopback TCP connection enters TIME_WAIT through FIN processing. The successor remains charged after the connected socket is freed, until its kernel timer expires and its slab allocation is released. |
| `tcp_send_capacity_precedes_allocation` | Repeated TCP send-buffer allocations exhaust the socket's prepaid budget. An additional request never enters the allocator. Releasing a packet restores exactly one pair of allocations. |
| `loopback_send_uses_prepaid_buffers` | A real TCP send and receive transfer bytes on loopback. The send path prepays its fast-clone slab object and linear head. Both generations reach the final free hooks. |

The hooks are compiled under `CONFIG_LSF_STREAM_LIFETIME_KUNIT_TEST`. A pre-free hook captures the generation before the allocator releases storage. The completion hook uses that copied token. Unregistered sockets and buffers never enter the table. The test owns its loopback network and uses conservative per-kind charge sizes.

## Run the prebuilt kernel

Download the `stream-lifetime-uml` artifact from the **Linux socket allocation lifetimes** workflow or use the archive from a local build. Extract it on x86-64 Linux. UML needs permission to trace its own child process and a writable filesystem that allows executable mappings. The TCP timer case takes about a minute.

```sh
tar -xzf linux-6.12.113-stream-lifetime-uml.tar.gz
mkdir -p uml-tmp
TMPDIR="$PWD/uml-tmp" ./linux kunit.filter_glob=lsf-stream-lifetime \
  kunit.enable=1 mem=1G console=tty kunit_shutdown=halt
```

All five cases and their enclosing suite report `ok` in the kernel's KTAP output. The archive includes the kernel configuration, boot log, license and overlay used for the build.

## Rebuild from source

On Ubuntu install `build-essential flex bison bc libelf-dev libssl-dev patch python3`. Use Python 3.12 or later. Run the following from the LSF checkout with a new output directory on an executable filesystem.

```sh
curl --fail --location --output linux-6.12.113.tar.xz \
  https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.113.tar.xz
python3 tools/qualify_stream_linux_lifetime.py \
  --linux-archive linux-6.12.113.tar.xz --output "$PWD/uml-lifetime" --jobs 4
```

The builder checks the archive length and SHA-256 against the existing release manifest before extraction. It writes the bootable archive and keeps the full build and source under the output directory. Hosted runs also retain the exact upstream archive alongside the bootable artifact.

The suite tracks the socket, SKB and TIME_WAIT lifetimes above. Protected image identity, socket-factory provisioning and driver or resolver buffers have separate qualification paths under #738 and #739.
