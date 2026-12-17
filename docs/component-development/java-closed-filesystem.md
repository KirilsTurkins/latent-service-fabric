# Java closed filesystem boundary

The maintained TeaVM C/WASI compiler has no filesystem provider. Ordinary
`java.io.FileInputStream`, `FileOutputStream` and `File.createTempFile` calls
must fail with a caught `UnsupportedOperationException`; an uncaught native
trap or a fabricated missing file is not the supported refusal contract.
The fresh signed programme for this port is pending.

The compiler authenticates both exact TeaVM 0.15.0 core and class-library JARs.
An SDK-owned model transformer changes only three methods on the existing
`CFileSystem` owner. `getUserDir` and `getFile` throw the standard unchecked
Unsupported exception. `isWindows` supplies the maintained WASI target's POSIX
path syntax, so ordinary `File` class initialization and argument validation do
not first enter the closed native filesystem. This value is target metadata;
it does not claim any directory or file exists.

The original `File`, input/output stream and temporary-file factory bodies
remain unchanged, including their null, prefix-length and empty-output-name
checks. All 31 other backend method bodies, the lower native refusal traps and
the separate immutable classpath/byte-array resource implementations remain
unchanged. Unknown model layouts, altered pinned JAR identities and repeated
application of the transformer fail before publishing a partial port. No
application shim, writable scratch, filesystem import or grant is added.

Run the scratch-refusal checks in the
[Java workflow](../../.github/workflows/java-guest-feasibility.yml).
Exercise file open, new output and temporary file creation, then repeat
with invalid arguments. Check that normal argument validation still occurs
and that no call creates a host file. For immutable data see
[packaged resources](packaged-resources.md).
