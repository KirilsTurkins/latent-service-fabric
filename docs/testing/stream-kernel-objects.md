# Maintained kernel object check

Use this check when changing the maintained Linux source for outbound
stream accounting. It compiles selected x86-64 objects against the pinned
Linux 6.12.113 archive. It never links, installs or boots a kernel. An
object check alone cannot establish that an ordinary Linux host exposes
the required socket ownership events.

## Choose a check

The [maintained source manifest](../../research/standard-outbound/linux-6.12-lineage/maintained-source-6.12.113.json)
and [source reader](../../tools/host_stream_kernel_maintained.py) define
the upstream inputs. Use the [object workflow](../../.github/workflows/stream-kernel-objects.yml)
for the approved archive source, digest, toolchain and resource limits.
Start with a clean output directory. Select one supported profile for a
run. The selector determines the source set and its prerequisites.

| Change | Selector on the [object checker](../../tools/qualify_host_stream_kernel_objects.py) |
| --- | --- |
| Network security labels and ports | `--netlabel` or `--netport` |
| SID or access vector caches and mandatory audit | `--sidcache`, `--avc` or `--audit` |
| Bind bucket, route references and cached parents | `--bind`, `--route` or `--route-cache` |
| Linear copied TCP packet backing | `--packet` |
| PCI device creation and cached ACPI companions | `--device` or `--firmware` |
| Registration, uevent delivery and security recipients | `--registration` or `--recipient` |

Use the [stream object checker](../../tools/qualify_host_stream_kernel_stream_objects.py)
for class-directory ownership, kernfs, NETDEV layout or post-initialization,
device construction, transport and interrupt geometry. Its modes have
different object lists. A translation unit that emits layout data cannot
substitute for the code that uses the allocation at runtime.

## Read the result

1. Verify the archive and all selected source files before applying the
   maintained changes. Use the original default configuration as the
   comparison point. Inspect the permitted factory configuration change
   and generated headers.
2. Check the selected Kbuild commands and every expected object. Preserve
   the actual compiler, target, configuration and source identity with the
   result. A failed, missing or timed-out compilation leaves that set open.
3. For an allocation change, follow the original owner through replacement,
   transfer and error cleanup. Keep copied names, aliases, reference
   counts and parent objects alive until their last consumer retires.
   Exercises of one selected layout do not measure other allocation paths.
4. For runtime claims, use the corresponding protected-machine tests.
   Check the allocation generation, retained ownership and final free on
   the running image. An unavailable observation must remain unavailable.

The [factory owner](kernel-native-factory-owner-source.md),
[late descriptor](kernel-late-fd-root-source.md),
[cleanup lifecycle](kernel-cleanup-lifecycle-source.md) and
[final free](kernel-no-begin-root-final-free-source.md) guides describe
the separate paths to check. Keep intermediate compilation logs and
per-attempt product lists with their CI runs.
