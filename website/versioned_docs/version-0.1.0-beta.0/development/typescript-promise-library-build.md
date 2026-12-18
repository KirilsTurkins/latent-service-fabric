# Intrinsic Promise library source build

`tools/build_typescript_promise_library.py` builds a candidate SpiderMonkey
static library through the pinned Firefox tree's normal `mach build`. This
checks the maintained intrinsic Promise hooks and normal public-header export
in the actual upstream build. It does not qualify a ComponentizeJS engine,
compiler splicer, Promise lifecycle, Fetch API or default client library.

The builder streams exact SHA-256/length-pinned Firefox, WASI SDK 30 and
cbindgen 0.29.2 upstream inputs into a fresh outside-checkout directory. All
archive members are validated before extraction, including path, link, device,
duplicate, count, byte and deadline boundaries. Original archives remain
retained and are rechecked after compilation. The existing complete source
preimages select the only three modified upstream files; the normal public
header export installs the exact captured SDK header. Recipe sources and the
selected derived files are checked again after the build.

Use Linux x86-64, pinned Rust 1.97.1 with wasm32-wasip1, Node 24.22.3,
Python 3.13.17, Clang/LLVM 18, autoconf 2.13, m4 and the ordinary build prerequisites.
The existing TypeScript workflow installs those host tools and runs:

```bash
python3 -m unittest tools.tests.test_typescript_promise_library -v
python3 tools/build_typescript_promise_library.py --output "$RUNNER_TEMP/typescript-promise-library"
```

The 60-minute Promise library job covers the source build and engine link.
The upstream include-order check runs during `mach build`. After compilation,
check the acquired inputs, installed headers, SDK hook and
`obj/js/src/build/libjs_static.a` against the generated receipt. Header links
must resolve inside the owned build. An installed alias cannot select a
different library.

## Link the engine

Install the job's pinned Wasm tools and use a fresh directory for each
stage. Keep the original receipt with the library.

```bash
python3 tools/install_guest_bindgen.py "$RUNNER_TEMP/typescript-promise-tools"
python3 tools/build_typescript_native_engine.py \
  --library "$RUNNER_TEMP/typescript-promise-library" \
  --output "$RUNNER_TEMP/typescript-native-engine" \
  --wit-bindgen "$RUNNER_TEMP/typescript-promise-tools/wit-bindgen"
```

The engine builder authenticates the library, recipe and installed headers.
It captures the ComponentizeJS and StarlingMonkey source archives, generates
the jobs and clocks C ABI and applies the reviewed activation and clock
changes. It combines the library with the exact supporting object list from
the pinned upstream CMake source. Headers go into private staging. The original
library keeps its 512 MiB input cap. The separate combined archive
has separate limits for supporting objects and archive-index growth. Recheck
the combined archive after CMake. Preserve the Cargo lock used by Corrosion
and the Release build's disabled debugger and Weval settings.

## Check the runnable result

The [TypeScript guest workflow](../../.github/workflows/typescript-guest.yml)
links the Promise and clock engine, combines the selected async imports with
the source-built splicer and packages the verified products for offline use.
Inspect the library and engine receipts independently. A completed link
alone cannot verify an application's callback behavior.

Run [pending Promise retirement](../testing/typescript-runtime-retirement.md)
and [published Fetch clients](../testing/typescript-published-fetch.md) on
the selected source. Check admission before the network effect, cancellation,
result ownership and clean shutdown. For an unsuccessful build retain the
failed stage and its input identities. Remove only the work directories you
created when the comparison is complete.
