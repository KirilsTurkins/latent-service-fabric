"""Apply individual and aggregate stack limits to the pinned Go Wasm runtime."""
import hashlib

from tools.go_guest.runtime import checked_sources, replace_once

PROFILE = 'go-component-activation-v7'
MAXIMUM_STACK_BYTES = 1_048_576
BRIDGE_SHA256 = 'bb058dd4008270d002ae27f55178c53ac56e6875f515408a1bace2e3545e7362'
PREIMAGES = {
    'runtime/stack.go': '0225942ade2eed1e4ec5a0e813c66b3ed06c142c33c987b2fd9e031a0b871d3d',
}


def span_budget(project, profile):
    if profile != PROFILE:
        if "managedStackBytes" in project:
            raise ValueError("Go-managed-stacks-require-activation-v7")
        return None
    maximum = project["limits"]["memoryBytes"]
    value = project.get("managedStackBytes", maximum)
    if type(value) is not int or not 0 < value <= maximum < 2**64:
        raise ValueError("Go-managed-stack-bytes-exceed-invocation-budget")
    return value


def stack_source(text: str) -> str:
    if hashlib.sha256(text.encode('utf-8')).hexdigest() != PREIMAGES['runtime/stack.go']:
        raise ValueError('go-runtime-source-drift:runtime/stack.go')
    text = replace_once(text,
        '\tif n&(n-1) != 0 {\n\t\tthrow("stack size not a power of 2")\n\t}\n',
        '\tif n&(n-1) != 0 {\n\t\tthrow("stack size not a power of 2")\n\t}\n'
        '\tif uintptr(n) > lsfMaximumStackBytes { lsfStackLimitExceeded() }\n')
    # Guard before both the GC delta and uint32 narrowing, including direct
    # GC-forced copies. No original stack is freed when this refuses.
    text = replace_once(text,
        'func copystack(gp *g, newsize uintptr) {\n',
        'func copystack(gp *g, newsize uintptr) {\n'
        '\tif newsize > lsfMaximumStackBytes { lsfStackLimitExceeded() }\n')
    text = replace_once(text,
        '\tif newsize > maxstacksize || newsize > maxstackceiling {\n',
        '\tif newsize > lsfMaximumStackBytes { lsfStackLimitExceeded() }\n'
        '\tif newsize > maxstacksize || newsize > maxstackceiling {\n')
    return text


def bound_spans(text, maximum):
    if type(maximum) is not int or not 0 < maximum < 2**64:
        raise ValueError("Go-managed-stack-invalid-byte-limit")
    for pages in ("_StackCacheSize>>gc.PageShift", "npage"):
        text = replace_once(text, f"mheap_.allocManual({pages}, spanAllocStack)",
                            f"lsfAllocStackSpan({pages})")
    release = "mheap_.freeManual(s, spanAllocStack)"
    if text.count(release) != 4 or text.count("spanAllocStack") != 4:
        raise ValueError("go-runtime-stack-span-ownership-drift")
    # Retain Go's ordinary cache and GC behavior. A span in either pool still
    # consumes physical stack pages; only the four original frees release it.
    text = text.replace(release, "lsfFreeStackSpan(s)")
    return text + """
// All stack-span operations run on the system stack of this single-threaded
// Wasm Store. No guest code or host call can interleave with admission.
var lsfStackSpanBytes uint64

//go:systemstack
func lsfAllocStackSpan(npages uintptr) *mspan {
    const maximum uint64 = MAXIMUM_BYTES
    if lsfStackSpanBytes > maximum || uint64(npages) > (maximum-lsfStackSpanBytes)/pageSize {
        lsfStackSpanLimitExceeded()
    }
    bytes := uint64(npages) * pageSize
    lsfStackSpanBytes += bytes
    s := mheap_.allocManual(npages, spanAllocStack)
    if s == nil {
        lsfStackSpanBytes -= bytes
    }
    return s
}

//go:systemstack
func lsfFreeStackSpan(s *mspan) {
    bytes := uint64(s.npages) * pageSize
    if bytes > lsfStackSpanBytes {
        throw("stack span accounting underflow")
    }
    mheap_.freeManual(s, spanAllocStack)
    lsfStackSpanBytes -= bytes
}

//go:noinline
//go:nosplit
func lsfStackSpanLimitExceeded() { abort() }
""".replace("MAXIMUM_BYTES", str(maximum))


def runtime_sources(goroot, sources, sdk, *, managed_stack_bytes=None):
    original = checked_sources(goroot, PREIMAGES)['runtime/stack.go']
    bridge = (sdk / 'runtime/stack_bridge.go.in').read_bytes()
    if hashlib.sha256(bridge).hexdigest() != BRIDGE_SHA256:
        raise ValueError('go-bounded-stack-bridge-source-drift')
    text = stack_source(original)
    if managed_stack_bytes is not None:
        text = bound_spans(text, managed_stack_bytes)
    sources['runtime/stack.go'] = text
    sources['runtime/os_wasip1.go'] += '\n' + bridge.decode('utf-8')
