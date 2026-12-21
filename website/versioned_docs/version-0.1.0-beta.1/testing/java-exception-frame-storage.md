# Java exception-frame storage

Use `compact_exception_frames` in `tools/java_guest/enum_guard.py`
to compare native C exception handling with the pinned TeaVM fixture.
The [activation compiler](java-exception-slot-lifetimes.md) uses
`exception_slots.stage` and records `enumGuard.exceptionSlots`.
Never apply both transformations to the same generated tree.
## Why the lifetime matters

The pinned emitter declares a `TeaVM_LongjmpDesc` inside each try macro. In the
selected Wasm SJLJ lowering, the corresponding storage persists until its
containing function returns. A function with many sequential handlers can
therefore exhaust its linear C stack despite having few simultaneously active
handlers.

The native reference assigns storage within each function. Each function
gets a **separate automatic descriptor for each nesting level**. Sibling sites
reuse storage only after their lexical handler ends. Nested handlers never use
a live outer descriptor, and recursive calls have fresh automatic objects.
The descriptors are deliberately not members of one shared aggregate: writing
an inner descriptor must not change the outer automatic object across setjmp.

The original setjmp call sites, catch switches, handler IDs, parent links,
default rethrow and explicit jump-buffer restores on early exits remain.
Nothing is placed in global storage or a new heap/host owner. Suspension and
return still unwind the function's original frame; this is not persistent
continuation storage.

## Source and compiler boundary

The transformation requires the complete unchanged TeaVM 0.15 `exceptions.h`
resource, SHA-256
`024e4fafa0a2cd330911b5d84d1b929f928a88d74730cc265d08cbbb940eb368`.
The exact `org/teavm/backend/c/exceptions.h` resource from the pinned
`teavm-core-0.15.0.jar` is retained as a test fixture. See `NOTICE` for its
TeaVM source attribution and Apache-2.0 terms.
The original macros remain byte-for-byte intact; a distinct slot-taking try
macro supplies only the changed storage expression.

Only the selected emitter's closed function and handler grammar is accepted.
Strings and comments cannot affect the nesting map. Unscoped tokens, malformed
try/catch/end sequences, missing or duplicate shadow-stack roots, reserved-name
collisions, repeated adaptation, changed headers and over-bound inputs fail.
The full source inventory and every planned output are checked before writing.
All original enum/date checks and sealed compiler-input checks still run.

The reference reports source and header identities, handler counts and
slot counts. Keep these observations separate from the compiler receipt.

## Regression controls

Run from the checkout with Python and a native C compiler:

```sh
python3 -m unittest tools.tests.test_java_exception_frames tools.tests.test_java_enum_guard
```

The controls compile the original and adapted pinned exception macros at `-O2`
and compare sequential handlers, nested catches, catch reentry, default
rethrow, recursion, explicit restore/exit edges and fresh function frames.
Collapsing a live inner descriptor onto the outer slot makes the native control
fail. Mutation controls check input shape, pre-write failure and source drift.
These are native C semantic controls, not a substitute for signed Java guests.
