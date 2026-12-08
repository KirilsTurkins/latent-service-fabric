// This native callback is compiled only into the explicit heap observation engine.
#include "js/GCAPI.h"
#include "js/MemoryMetrics.h"
#include "jsapi.h"
#include <cstdint>
#include <malloc.h>

// WASI libc supplies the size of the original engine allocation.
// SpiderMonkey also passes null for absent allocations.
static size_t allocation_size(const void* ptr) {
  return ptr ? malloc_usable_size(const_cast<void*>(ptr)) : 0;
}

namespace {
class HeapStats final : public JS::RuntimeStats {
public:
  HeapStats() : RuntimeStats(allocation_size) {}
  void initExtraRealmStats(JS::Realm*, JS::RealmStats*, const JS::AutoRequireNoGC&) override {}
  void initExtraZoneStats(JS::Zone*, JS::ZoneStats*, const JS::AutoRequireNoGC&) override {}
};
}

extern "C" unsigned char __stack_low, __stack_high;

static bool measure_engine_heap(JSContext* cx, unsigned argc, JS::Value* vp) {
  auto args = JS::CallArgsFromVp(argc, vp);
  if (argc != 0) {
    JS_ReportErrorASCII(cx, "engine heap observation takes no arguments");
    return false;
  }
  HeapStats stats;
  if (!JS::CollectRuntimeStats(cx, &stats, nullptr, true)) {
    JS_ReportOutOfMemory(cx);
    return false;
  }
  JS::ServoSizes sizes;
  stats.addToServoSizes(&sizes);
  stats.zTotals.addToServoSizes(&sizes);
  stats.realmTotals.addToServoSizes(&sizes);

  const uintptr_t low = reinterpret_cast<uintptr_t>(&__stack_low);
  const uintptr_t high = reinterpret_cast<uintptr_t>(&__stack_high);
  const uintptr_t frame = reinterpret_cast<uintptr_t>(__builtin_frame_address(0));
  if (frame < low || frame > high) {
    JS_ReportErrorASCII(cx, "engine C stack is outside the linked stack");
    return false;
  }
  // Sample before allocating the JavaScript result. Linear memory and the C
  // stack contain other entries in this report and must not be added to them.
  const double pages = __builtin_wasm_memory_size(0);
  const uint32_t nursery = JS_GetGCParameter(cx, JSGC_NURSERY_BYTES);
  const size_t arena = stats.gcHeapChunkTotal;
  JS::RootedObject result(cx, JS_NewPlainObject(cx));
  if (!result) return false;
  auto property = [&](const char* name, double value) {
    JS::RootedValue number(cx, JS::DoubleValue(value));
    return JS_DefineProperty(cx, result, name, number, JSPROP_ENUMERATE);
  };
  if (!property("gcUsedBytes", sizes.gcHeapUsed) || !property("gcUnusedBytes", sizes.gcHeapUnused) ||
      !property("gcAdminBytes", sizes.gcHeapAdmin) || !property("gcDecommittedBytes", sizes.gcHeapDecommitted) ||
      !property("gcChunkBytes", arena) || !property("nurseryCapacityBytes", nursery) ||
      !property("engineMallocBytes", sizes.mallocHeap) || !property("engineNonHeapBytes", sizes.nonHeap) ||
      !property("linearBytes", pages * 65536.0) || !property("cStackCapacityBytes", high - low) ||
      !property("cStackFrameDepthBytes", high - frame)) return false;
  args.rval().setObject(*result);
  return true;
}
