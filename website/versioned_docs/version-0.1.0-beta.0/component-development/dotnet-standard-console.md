# Ordinary .NET Console logging

The source profile routes the unchanged BCL `Console` implementation through
`wasi:cli/stdout` and `stderr` at **0.2.6** to the existing
`latent:log/log@0.1.0` capability. Declare that exact log import in the application's
WIT world. The compiler selects a logging primary only when the NativeAOT output
actually imports stdout or stderr. The declaration does not install a provider,
create a binding or grant authority. The operator must do those separately.

The ordinary closed, activation and HTTP primary adapters each have a logging
variant. Each variant retains its original WASI resource family, quota and
readiness implementation; it does not compose a second incompatible stream
resource beside the HTTP adapter. Without the declaration, stdout and stderr
keep their existing closed behavior. Stdin, filesystem and secure entropy remain
closed. There is no application `Console.SetOut` callback, BCL assembly rewrite,
ambient output descriptor or implicit operating-system logger.

| Operation | Finite mapping |
| --- | --- |
| `Console.Write`, `WriteLine`, `Console.Out` | Original BCL formatting and encoding; stdout writes at `info` level |
| `Console.Error.Write`, `WriteLine` | Original BCL formatting and encoding; stderr writes at `error` level |
| `Console.OpenStandardOutput`, `OpenStandardError` | The same bounded WASI output streams |
| Complete UTF-8 bytes | One synchronous typed log call per complete nonempty write prefix, at most 256 bytes |
| Split UTF-8 code point | At most three unfinished bytes retained on that stream |
| Malformed bytes, failed permit or oversized raw write | Stream failure before invalid text is dispatched |
| Provider `false`, budget, invalid-field or unavailable error | Sticky stream failure; no silent success or automatic retry |
| WASI `flush` / blocking flush | Success only after every complete prefix was accepted by the current host sink and no partial UTF-8 remains |
| Drop/dispose | Original resource destruction; no implicit output worker or queued retry |

The stream participates in the original **64-resource** guest quota; error
resources use the same quota and remain charged until their actual destruction.
Its memory remains on the activation's ordinary Wasm memory ledger. A raw write
must follow `check-write` and fit the returned permit. Larger BCL writes can be
split by the unchanged BCL stream implementation. Empty writes do not dispatch.
Formatting, newline and encoder replacement behavior before WASI follow the BCL;
the adapter validates the bytes it actually receives. Raw overlapping operations
on one handle fail closed; this is not a new .NET worker or synchronization port.

No guest fields are supplied to the log capability. The existing host derives
tenant, service, activation and trace context and charges the original policy
and invocation log budget. Text that resembles metadata is still message text.
Host sink acceptance is not durable delivery to a remote exporter. Flush makes
no remote acknowledgment claim. Dropping an unfinished UTF-8 tail does not
invent a successful flush or a late write after the activation ends.

The pinned BCL [Unix Console stream](https://github.com/dotnet/runtimelab/blob/8449ba666dd991e495d8363d9852f18eb86a1aa1/src/libraries/System.Console/src/System/ConsolePal.Unix.ConsoleStream.cs)
checks disposal in `Flush`, then calls its
[base no-op implementation](https://github.com/dotnet/runtimelab/blob/8449ba666dd991e495d8363d9852f18eb86a1aa1/src/libraries/System.Console/src/System/IO/ConsoleStream.cs).
This port preserves that behavior. Ordinary `Console.Out.Flush` can flush the
BCL text encoder, but does not by itself prove that the canonical WASI flush
was called. The signed malformed-continuation case requires a write failure;
only the port reference directly checks an unfinished tail at canonical flush.
There is no claim that the unchanged raw Console stream adds a final UTF-8
validation or remote delivery acknowledgment at `Flush` or disposal.

## Compiler and resource requirements

The installed compiler derives the closed and closed-logging adapters from
the authenticated `vendor/lsf/sdk/dotnet-guest/runtime/wit` in the selected
SDK. It checks the complete adapter graph against that WIT. Four private
WASI I/O operations complete synchronously. Only those types can lose their
async bit. The core-module bytes and synchronous BCL imports stay unchanged.
The compiler validates the derived component independently and records the
original adapter, WIT and resulting adapter identities. The HTTP and runtime
adapters keep their async interfaces.

The test library uses an embedded UTF-8 resource. Its string-hash
initialization requires a separate finite noncryptographic random grant.
That grant cannot authorize secure random APIs. The node checks clock,
random and log permissions independently.

## Check the logging path

Run the focused checks from the repository root.

```sh
python3 -m unittest tools.tests.test_dotnet_standard_console
```

For signed execution, the [.NET workflow](../../.github/workflows/dotnet-guest.yml)
runs [the Console test](../../tools/qualify_dotnet_standard_console.py) after
preparing the pinned compiler and native inputs. It captures the parent
NuGet package and its transitive dependency, removes the original library
and feed, and builds offline. It verifies the source inventory before
reusing the native tools and four companion builds.

The 45 outcomes include the original 27 node cases, three authorization
denials, three startup probes and twelve Console cases. The probes check
entry, resource lookup and a plain `Console.Write` separately. Only the
write can consume log bytes. The Console cases cover normal API calls,
malformed data, traps and recovery in a fresh Store. Check the physical
owners after each completed activation. A host-port test with a fake log
import cannot establish how the compiled BCL behaves.
