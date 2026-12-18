# Go file APIs without a filesystem provider

A closed Go guest has no preopened directory, writable storage or temporary
directory. For packaged read-only data, use
[`embed.FS`](../testing/go-resource-runtime.md). Neither the location of
the source file on the build host nor a file on the node participates in
guest lookup.

Ordinary `os.Open`, `os.OpenFile` and `os.CreateTemp` report unsupported
on the selected WASI path. Check `errors.Is` through the wrapping
`*os.PathError` before selecting an alternate code path.

```go
file, err := os.Open(path)
if errors.Is(err, errors.ErrUnsupported) {
    return defaults, nil
}
if err != nil {
    return nil, err
}
defer file.Close()
return io.ReadAll(file)
```

The example assumes `defaults` is a byte slice and the caller returns
`([]byte, error)`. Only use a fallback when a default is valid for that input.

The closed adapter returns `EBADF` for preopen discovery and `ENOSYS`
for `path_open`. The latter maps to `errors.ErrUnsupported` in the
selected Go runtime. The [fallback checks](../../.github/workflows/sdk-explicit-fallback.yml)
distinguish this refusal from a fabricated missing file, a trap or an
unexpected successful open.
