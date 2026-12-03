"""Bound GC-managed Go span capacity before the single-threaded Wasm allocator admits pages."""
from tools.go_guest.runtime import checked_sources, replace_once

PROFILE = 'go-component-activation-v7'
PREIMAGES = {'runtime/mheap.go': '848cedd74ae1d10af65eb3beed88ddd7d22d184a64a5a7477251c4886e8a459d'}


def budget(project, runtime_profile):
    maximum = project["limits"]["memoryBytes"]
    if "managedHeapBytes" in project:
        value = project["managedHeapBytes"]
        if runtime_profile != PROFILE:
            raise ValueError("Go-managed-heap-requires-activation-v7")
        if type(value) is not int or not 0 < value <= maximum:
            raise ValueError("Go-managed-heap-exceeds-invocation-budget")
        return value
    return maximum if runtime_profile == PROFILE else None


def runtime_sources(goroot, sources, maximum):
    if type(maximum) is not int or not 0 < maximum < 2**64:
        raise ValueError("Go-managed-heap-invalid-byte-limit")
    original = checked_sources(goroot, PREIMAGES)["runtime/mheap.go"]
    entry = "func (h *mheap) allocSpan(npages uintptr, typ spanAllocType, spanclass spanClass) (s *mspan) {\n"
    guard = f"""\tif typ == spanAllocHeap {{
\t\tconst maximum uint64 = {maximum}
\t\tused := gcController.heapInUse.load()
\t\tif used > maximum || uint64(npages) > (maximum - used) / pageSize {{
\t\t\tlsfManagedHeapLimitExceeded()
\t\t}}
\t}}
"""
    # allocSpan runs on g0. The selected Wasm runtime has one physical thread
    # and makes no suspension or host call between this check and admission.
    # Go's original heapInUse charge and sweep release remain the only counter.
    sources["runtime/mheap.go"] = replace_once(original, entry, entry + guard)
    sources["runtime/os_wasip1.go"] += """
//go:noinline
//go:nosplit
func lsfManagedHeapLimitExceeded() { lsfFail("LSF managed Go heap span budget exhausted") }
"""
