# Java activation exception-buffer lifetimes

## Why limit the number of descriptors

TeaVM emits one exception descriptor per protected region. On the Wasm C
stack, storage for successive handlers in a large method can remain live
until the function returns. That can exhaust the stack even if very few
handlers are nested. The activation compiler assigns storage by nesting
depth. It keeps the original stack and linear memory limits.

## Storage repair

`tools/java_guest/exception_slots.py` validates the generated C before either
activation link route preprocesses and seals it. It recognizes the structured
whole-line `TEAVM_TRY`, `TEAVM_CATCH` and `TEAVM_END_TRY` regions in each generated
native function. When there are more regions than simultaneously nested levels,
it allocates one automatic `TeaVM_LongjmpDesc` per lexical nesting level and
reuses that object for later disjoint regions in the same native invocation.

The original TeaVM 0.15.0 `exceptions.h` must have SHA-256
`024e4fafa0a2cd330911b5d84d1b929f928a88d74730cc265d08cbbb940eb368`.
The repair appends an activation-only parameterized form of its exact TRY macro,
removing only that macro's per-region local declaration. The original header,
setjmp calls, catch/restore/rethrow macros, callbacks, spills, control transfers
and continuations remain unchanged. Every region still executes its own setjmp.

A descriptor is linked only during its active native handler. The original
restore unlinks it before a later disjoint region can reuse it. Nested handlers
have separate variables, and recursion creates a fresh set in every native
invocation. The objects are not an array, static storage, heap allocations or
cross-invocation state. No handler is removed or merged.

The adapter rejects an unexpected header, malformed region nesting, conflicting
macro definitions, reserved identifiers, line-spliced class source, unsupported
preprocessor control, symlinks, source drift and existing source-bound violations.
It validates every selected input before writing, records before/after hashes,
and enters the existing generated-source inventory before preprocessing. Both
the ordinary guarded link and Date-owned link consume the resulting sealed
bytes. The helper is included in the source-bound build recipe, so it cannot
reuse the old prepared-input identity.

This does not change FULL/O2 optimization, the 65,536-byte stack, 67,108,864-byte
maximum memory, compiler pins, ordinary non-activation compilation, guest source,
strict wire decoding, signed expected results, grants or host resource ceilings.

## Reproduce the native lifetime witness

From the repository root, with Python, Clang or GCC, and a native C standard
library available:

```sh
out="$(mktemp -d)"
export out
python3 - <<'PY'
import os
from pathlib import Path
import shutil
from tools.java_guest.exception_slots import stage
source = Path('tools/tests/fixtures/java-exception-slots')
for kind in ('baseline', 'shared'):
    target = Path(os.environ['out']) / kind
    target.mkdir()
    for path in source.iterdir():
        if path.suffix in ('.c', '.h'):
            shutil.copyfile(path, target / path.name)
    if kind == 'shared':
        print(stage(target))
PY
for kind in baseline shared; do
  reuse=0
  if [ "$kind" = shared ]; then reuse=1; fi
  cc -std=c11 -O2 -Wall -Wextra -Werror \
    -DLSF_JAVA_ACTIVATION_PROFILE=1 -DLSF_EXPECT_REUSE="$reuse" \
    -I "$out/$kind" "$out/$kind/probe.c" -o "$out/$kind/probe" || exit 1
  timeout 10s "$out/$kind/probe" || exit 1
done
```

These fixture headers model only the descriptor and shadow-stack fields used by
the original exception macros. They are not replacements for the SDK runtime.

## Compare both implementations

The compiler invokes the slot adapter once from `enum_guard.run` before
sealing the preprocessed inputs. The [native frame reference](java-exception-frame-storage.md)
is an independent comparison. Run each adapter against a fresh copy of the
original macros. Reusing the slot of a live outer handler must fail the
lifetime check.

Before publishing any adapted bytes, staging now revalidates the complete
bounded entry set as well as the original contents. Previously, re-reading only
known files could miss a new header or source introduced during planning. A
late entry now fails with `java-exception-slots-source-inventory-drift`, before
the adapter writes either transformed C or the header. The checks do not claim
atomic filesystem isolation against a concurrent writer after validation; the
existing sealed compiler and capture boundaries still apply.

```sh
python3 -m unittest tools.tests.test_runtime_merge_integration
```

These controls exercise the sealed build and native C exception macros.
Run the [Java guest workflow](../../.github/workflows/java-guest-feasibility.yml)
for the hosted compiler and signed component checks.
