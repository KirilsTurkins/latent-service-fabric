# Embed and read Go resources

Use [dependency capture](../component-development/go-dependencies.md) to
include the actual bytes of every file selected by `//go:embed`. A package
name or an unresolved pattern cannot supply the bytes in an offline build.
Use [packaged resources](../component-development/packaged-resources.md)
for resource names, ownership and the package index.

```go
package labels

import "embed"

//go:embed data/*.txt
var labels embed.FS

func Default() ([]byte, error) {
    return labels.ReadFile("data/default.txt")
}
```

Create `data/default.txt` under the package before resolving the module.
The path passed to `ReadFile` is relative to that package. Import the package
from the capsule in the ordinary way. To open a stream, call `labels.Open`
and close the returned file. The data is immutable. General host file calls
stay [closed](../development/go-closed-filesystem.md).

## Check a captured dependency

Capture a direct module and a transitive resource module. Include text with
an embedded NUL, binary data and an empty file. After review, move the
original directories out of reach and build offline. Invoke the signed
guest with two independent readers, a separate copy and a missing name.
Check EOF and the empty file separately. Repeat on another tenant and
in a fresh activation after a trap.

## Already-entered late callback

The [late callback fixture](../../.github/workflows/go-resource-late.yml)
uses `time.AfterFunc` with an entry signal. Once the callback is running,
`Timer.Stop()` should return false. Allow the root to return while the
accepted callback still holds its two readers. The callback reads the binary
data, obtains entropy, checks both clocks, logs completion and closes both
readers. Verify the callback's log record in addition to the root result.
See [timer ownership](../development/go-managed-timers.md) for Stop and Reset.
