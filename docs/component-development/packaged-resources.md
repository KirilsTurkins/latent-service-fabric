# Immutable packaged resources

Declare immutable files in `capsule-resources.json`. The six maintained builders
use the same exact-byte package assembler. It reads captured project files and
selected dependency resources; it never reads a new host path during assembly.
Application declarations are validated at source capture, before language
resolution, contracts tools or compiler execution. The C builder performs the
same preflight immediately after its separate source capture. Missing bytes,
unsafe paths, collisions and count/aggregate exhaustion retain their distinct
static categories. Dependency-owned additions are still checked after their
reviewed closure is available, and full package/member verification still runs
before writing resource layers. Source capture may impose stricter file limits
than the resource profile's upper bounds.

```json
{
  "schemaVersion": "lsf.packaged-resources.v1",
  "resources": [
    {"path": "data/messages.txt", "source": "assets/messages.txt", "mediaType": "text/plain"}
  ]
}
```

Logical names must be NFC-normalized relative paths without traversal, encoded
separators, device names or trailing-dot/space aliases. Case aliases, ambiguous
directory prefixes and file/directory collisions are rejected. The profile
allows 256 resources, 256 UTF-8 bytes per logical name, 16 path segments, 8 MiB
per file and 32 MiB across declared logical resources. Media types contain no
parameters. Bytes are retained exactly; assembly does not decode text, repair
invalid text or infer an encoding.

The device-name restriction also covers COM/LPT names containing superscript
digits ¹, ² and ³, including names with extensions and directory segments.
[Windows reserves these aliases](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file)
even though they are normalized Unicode. Other valid Unicode resource names
remain supported. Undeclared files are not selected or packaged.

The package contains `resource-index.json` and digest-named objects under
`resources/objects/`. The index records each logical name, media type, size,
digest and application/dependency origin. Equal byte sequences share an object.
Its identity binds the source snapshot, declaration manifest, reviewed dependency
lock, component and selected resource inventory. The ordinary signed package
and build observation cover the index and objects as assets. Missing, changed,
unlisted or incorrectly attributed bytes fail verification. Index rows are in
logical-path order; verification rejects a rehashed index with a different order.
An application-origin row requires a bound declaration-manifest digest; a
dependency-origin row requires a bound dependency-lock digest. Rehashing an
index cannot replace either missing input binding by relabelling the origin.
Application-only, dependency-only and mixed selections retain the same exact
byte/object inventory rules.

Verification of an application selection requires the actual declaration bytes
through the explicit `manifest` input, including a declared-empty selection. The
bytes must match both the externally supplied manifest digest and the index
binding before decoding, within the existing 256 KiB document bound. The verifier
uses the capture schema, path, collision and count checks, then requires the exact
set of application logical names and their declared media types. Rehashing an
index cannot rename, omit or add an application resource, change its media type,
or replace declaration membership by changing its origin. The manifest is decoded
once; verification opens no host files. Dependency-only indexes without a bound
manifest keep their existing lock-only verification path.

Application selections also require the actual captured inventory bytes through
`source_inventory`. Before decoding, the bytes must match the external source
digest and index binding within the maintained source-inventory read limit of
4 MiB. The inventory is bounded at the existing 4096 captured-source entry limit.
Its manifest entry must contain the exact manifest digest and size. Every
declared source path must contain the exact digest and integer byte size of its
resource object; renamed inventory entries, changed bytes and malformed selected
metadata are refused. The inventory is decoded once, with no host path lookup.
Declared-empty selections still bind their manifest entry. Dependency-only
selections without a manifest do not need or parse an application inventory.

The shared six-language package assembler performs this verification before
writing resource layers. Changed source bytes at the same path cannot produce a
resource package against a stale captured inventory. Equal and empty bytes keep
their existing object and stream mappings; unselected source files stay absent
from the resource inventory.

These are membership proofs within externally bound captured inputs. The caller
still authenticates source, component and graph identities and signatures; the
ordinary compiler observation and signed package retain their roles. Verification
does not reconstruct original source files or establish that a component executes
a language's runtime resource API. Manifest source paths are never resolved
against a host filesystem by verification.

Verification of a dependency-origin row also requires the actual reviewed lock
bytes through the explicit `dependency_lock` input, bounded at 8 MiB. The bytes
must match the externally supplied lock digest and the index binding before the
lock is decoded. Each owner must occur exactly once, with the resource's exact
digest and size in its captured file inventory; the verifier and capture use the
same membership checks. A digest alone, substituted lock, rehashed foreign owner
or unobserved payload cannot supply that proof. The lock is parsed once per
verification, without reading a host path or fetching dependencies. Application
rows do not require dependency-lock bytes. This verifies membership within the
bound lock; the caller must still authenticate the captured graph and the source,
component and lock digests, and the ordinary signed package authenticates the
selected index. It does not qualify a language's runtime resource API.

A matching dependency file record must use an integer byte size. Boolean and
floating-point values cannot authenticate empty or one-byte resources merely
because their numeric equality matches the payload length. Capture and index
verification apply the same rule, including after a lock/index rehash. Valid
integer sizes and unselected records retain their existing behavior; this local
membership check does not replace validation or authentication of the full graph.

The developer workflow derives a `resourceInputs` manifest binding and includes
the manifest and its declared source files in trust/watch snapshots. Changing
resource selection invalidates approval; changing resource bytes changes the
source/build cache identity. Snapshot acceptance verifies presence, path rules,
collisions and byte limits before advancing accepted state. Excluding a required
resource input or omitting its trust binding fails. The developer controller's
source-transfer limits also apply.

Language ingestion can add a selected transitive resource by supplying its
logical name, staged source, media type, digest and captured artifact owner. Its
bytes and size must occur in that owner's reviewed dependency file inventory.
A package name alone cannot make an unobserved file a trusted resource.

## Choose the lookup API

| Guest | How to read a packaged resource | What to check |
| --- | --- | --- |
| Rust | Capture files used by `include_bytes!` or `include_str!`. Use `std::io::Cursor` for stream access. | Keep binary data as bytes. New cursors over the same bytes have independent positions. |
| C | Use captured constants or [C23 `#embed`](c-compiled-resources.md). | Preserve the declared object length, including embedded NULs and empty data. |
| TypeScript | Import static text or binary assets. A resource manifest on the activation runtime can enable [read-only Node file access](typescript-dependencies.md#read-a-packaged-file-from-node-code). | The manifest defines the file namespace. Mutating a returned copy cannot change another activation's input. |
| Go | Use [`//go:embed` and `embed.FS`](../testing/go-resource-runtime.md) with the captured module. | Exercise independent readers, EOF, empty data and a missing path through `io/fs`. |
| Java | Use [class and class-loader streams](java-resource-conformance.md). | Check the actual classpath name and close each stream. A missing resource differs from an empty stream. |
| .NET | Read [assembly resources](../testing/dotnet-resource-runtime.md) with `Assembly.GetManifestResourceStream`. | Look up the literal resource name and dispose each returned stream. Independent streams keep their own positions. |

## Check a transitive resource

Build the application outside the checkout. Capture the dependency and its
resource, inspect the lock, then build offline after the compiler can no
longer reach the original directory. Inspect `resource-index.json` for the
logical path, original owner and digest. Its
`runtimeLookup: language-profile-qualification-required` field directs the
runtime check to the language profile. It does not enable a host lookup.

Invoke the signed guest with a normal file, UTF-8 bytes containing a NUL,
non-text bytes, an empty file and a missing name. Open the same resource
twice and verify independent positions or copies. Release both, then repeat
in a fresh activation after a trap. Check the result values and provider
cleanup separately.

## Choose where mutable data belongs

A resource is immutable. It supplies no writable directory, temporary
file service or persistent application state. A missed lookup cannot fall
back to the host filesystem. For example, the
[Java filesystem controls](java-closed-filesystem.md) check the distinction
between invalid arguments, an unsupported operation and missing packaged data.
Check [standard facilities](standard-facilities.md) for logging, clocks and
entropy. For a state change that must survive a restart, use the
[transactional guest profile](transactional-authoring.md).
