# .NET closed filesystem boundary

The .NET guest has no ambient filesystem or writable scratch area. For a valid
path, `File.OpenRead`, `File.Open` and `Path.GetTempFileName` report
`PlatformNotSupportedException`. Validate arguments separately. A malformed
path or incompatible mode can fail before the call reaches that boundary.

The compiler-owned `dotnet-closed-filesystem-v1` derivation replaces only the
managed `Interop.Sys.Open` and `Interop.Sys.MksTemps` bodies in the exact pinned
WASI CoreLib. They throw `PlatformNotSupportedException`. The application and
public BCL methods are unchanged. Ordinary `FileStream` enum/access/share/buffer
checks and `Path.GetFullPath` remain ahead of `Open`. No filesystem import,
provider, handle or application shim is added. This is a boundary for the named
open/create/temporary-file operations, not a claim that every filesystem query
returns Unsupported.

Selection does not require CLOCK, HTTP or ACTIVATION declarations. A pure
closed component derives the original CoreLib directly. When the explicit
TaskWait profile is selected, its original derived assembly remains immutable
and rechecked; a second private copy applies the two filesystem changes.
Separate MSBuild targets bind that final copy after TaskWait selection. The
TaskWait, HTTP and filesystem observations verify the same actual ILC response
and final CoreLib reference, while retaining the intermediate TaskWait digest.
Unknown, missing, duplicated or original/intermediate final references fail
closed. Existing entropy and other assembly transformations remain separate.

The compiler checks the pinned CoreLib member and its Mono.Cecil rewrite,
then reopens the serialized assembly before it records the final reference.
The [signed component checks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39376610797/job/118476056909)
cover both selections.

| Selection | What to verify |
| --- | --- |
| Pure | Run without an ACTIVATION grant. The 39 outcomes include the three unsupported operations and six invalid argument cases. |
| With TaskWait | Keep the same 39 checks. Before granting ACTIVATION, require one additional denial with zero guest consumption. |

Pass a null, empty or NUL-containing path, an invalid mode, an invalid access
value and an incompatible mode/access pair. Check the expected
`ArgumentNullException`, `ArgumentException` or `ArgumentOutOfRangeException`
for each case. A trap cannot satisfy these checks. Both components must retire
all owners and shut down cleanly.
