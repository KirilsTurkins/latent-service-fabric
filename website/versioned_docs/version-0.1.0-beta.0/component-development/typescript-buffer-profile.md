# Use Buffer in a TypeScript guest

Import `Buffer` from `node:buffer` or `buffer`. Both names select the same
compiler-owned `lsf-node-buffer-v1` module in synchronous and asynchronous
projects. Buffer operations run inside the guest and need no I/O grant.

```ts
import { Buffer } from "node:buffer";

const packet = Buffer.alloc(4);
packet.writeUInt32BE(42, 0);
const tail = packet.subarray(2);
const copy = Buffer.from(tail);
packet[3] = 7;
// tail reads 7 from the shared packet. The copy still reads 42.
```

## Automatically selected global provision

The compiler selects `lsf-node-buffer-global-v1` when the retained bundle
refers to an unbound `Buffer` or directly to `globalThis.Buffer`. Local
bindings, eliminated code and reflection-only lookups do not select it.
The global and both module aliases share a constructor. When a library uses
dynamic aliases, prefer an explicit import in the code that uses the Buffer.

The compiler runs the selector over the bundled source. If the global is
needed, it links a private initializer before transitive ESM and CommonJS
initializers. The initializer rejects an existing global and installs a
writable, configurable, non-enumerable property. Reassignment is local to
that guest instance.

A capture with verified Node types uses those declarations. Other selected
captures get the SDK's specific Buffer declaration. An absent or stale
required declaration fails the build. Broad Node types alone cannot enable
a builtin.

## Storage and limits

Buffers are genuine `Uint8Array` subclasses backed by ordinary guest
`ArrayBuffer` storage. `from(ArrayBuffer, offset, length)` shares the specified
view; `from(Buffer)`, numeric arrays and numeric typed arrays copy. `slice` and
`subarray` share the original backing, including nonzero offsets. `copy` uses
the native overlap-safe typed-array copy operation. Fill snapshots an aliased
pattern before changing its destination. No finalizer or native owner is
invented for a JavaScript byte array.

The additional profile ceiling is **1 MiB per newly created Buffer/view** and
**4 Mi UTF-16 code units per input string**. Concat accepts at most 4096 inputs.
Sizes, encoded byte counts and destination ranges are checked before allocating
or encoding a copy. These limits neither replace nor increase the original
guest heap, fuel or activation budgets; overlapping copies retain their real
heap cost. `byteLength` is an observation and can report more than 1 MiB without
creating such a Buffer. Existing external ArrayBuffers can be larger, but a
new shared Buffer view still must meet the view ceiling.

`allocUnsafe`, `allocUnsafeSlow`, `SlowBuffer` and the numeric constructor use
the selected **zero-fill allocation profile**. They expose no uninitialized
native memory, pool or unsafe-storage guarantee. Fractional nonnegative
allocation sizes truncate as in the reference runtime; invalid/oversized sizes
refuse. ArrayBuffer offsets/counts retain the tested numeric coercion and bounds.
SharedArrayBuffer, arbitrary iterable/valueOf conversions and DataView inputs to
`from` are outside the first subset.

## Finite API

The named/default module exports `Buffer`, `SlowBuffer`, `constants`,
`kMaxLength` and `kStringMaxLength`. Supported static operations are `from`,
`alloc`, the zero-filled unsafe allocators, `isBuffer`, `isEncoding`,
`byteLength`, `concat` and `compare`.

Supported instance operations are shared `slice`/`subarray`, `copy`, `fill`,
`write`, `toString`, `equals`, `compare` and `toJSON`; ordinary typed-array byte
indexing and storage remain real. Fixed signed/unsigned 8/16/32-bit integer
reads/writes use the declared LE/BE order. Variable integer operations support
1 through 6 bytes; BigInt operations support signed/unsigned 64-bit LE/BE.
The `Uint` spelling aliases the corresponding `UInt` function. Offsets, widths
and value bounds refuse before changing bytes. Integer writes preserve the
tested numeric coercion, NaN and truncation behavior.

Encodings are UTF-8 (`utf8`, `utf-8`), ASCII, Latin1 (`latin1`, `binary`),
little-endian UTF-16 (`utf16le`, `utf-16le`, `ucs2`, `ucs-2`), hex, base64 and
base64url. UTF-8 replacement, BOM preservation and whole-code-point truncation
use the real TextEncoder/TextDecoder behavior. UTF-16 reads preserve code units,
including lone surrogates, and ignore an incomplete final byte. ASCII decoding
masks the high bit; ASCII/Latin1 encoding keeps the original low byte. Hex and
base64 preserve the reference's low-byte string parsing, partial/invalid input
and padding behavior. Base64 `byteLength` deliberately retains the reference's
estimate rather than substituting the permissive decoder's output length.

Unknown encodings consumed by a codec refuse with `ERR_UNKNOWN_ENCODING`; the profile does not
silently fall back to UTF-8. Floating-point operations, swaps and Buffer search
operations (`indexOf`, `lastIndexOf`, `includes`) explicitly refuse with
`ERR_BUFFER_UNSUPPORTED`. Other unadvertised Node buffer exports/methods have no
implementation or support claim. This is not the complete Node buffer module.

## Inspect the compiler selection

The bundle records the compiler profile, module and backend digest in
`typescript-buffer-selection.json`. Global selection also binds the selector,
initializer and declaration identities. The resolver accepts the maintained
backend only. See [Buffer checks](typescript-buffer-qualification.md) for the
module, global and published-library cases.
