# Check a TypeScript Buffer dependency

Start with the [Buffer API and budgets](typescript-buffer-profile.md).
When a dependency fails, reproduce the smallest case that loads the module
and uses the affected operation. Check both the source the compiler retains
and the value returned by the guest.

## Pick the appropriate test

| Failure | Check |
| --- | --- |
| The compiler selected the wrong constructor or a codec behaves differently | [Module and storage controls](../../tools/tests/test_typescript_node_buffer.py) |
| The library uses an undeclared global or accesses it during initialization | [Global selection](../../tools/tests/test_typescript_buffer_globals.py) |
| A captured CommonJS dependency loads the wrong binding | [CommonJS resolution](../../tools/tests/test_typescript_buffer_commonjs.py) |
| A published library depends on aliasing, integer methods or binary framing | [Buffer qualification](../../tools/tests/test_typescript_buffer_qualification.py) |

## What to check in the signed guest

| Case | Required actual observation |
| --- | --- |
| Aliases | Same namespace and Buffer constructor through both builtin names |
| Views and copy | Real ArrayBuffer sharing, independent copies and overlapping copy |
| UTF8 boundaries | Whole-codepoint writes, BOM, invalid bytes and lone surrogates |
| Finite codecs | Hex/base64 tails, low-byte coercion, ASCII, Latin1 and UTF16 |
| Integer ranges | Endian fixed/variable/BigInt operations and refusal without mutation |
| Fill/concat/compare | Aliased fill snapshot, bounded copies and zero-filled tail |
| Profile ceilings | 1MiB Buffer/4Mi-code-unit string limits and unsupported API refusal |
| Relative fixture | Repository-owned ordinary relative import only |

For global selection, include a dependency initializer that reads the global,
a locally shadowed identifier, a reassignment and a fresh invocation. Check
that unselected applications do not acquire a Buffer asset or a new type
requirement. A TypeScript declaration establishes the static type only.
Use [guest runtime checks](../testing/guest-runtime-checks.md) for compiler
inputs, execution and cleanup.
