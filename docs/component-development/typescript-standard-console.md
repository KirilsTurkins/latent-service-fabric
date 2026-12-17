# Log from a TypeScript guest

Declare `latent:log/log@0.1.0` in the WIT world to select the
`lsf-console-strict-v1` implementation. Bind the LOG provider, grant the
published component permission to use it and set a finite `logBytes` budget.
The compiler rejects an altered contract or a replacement backend.

```ts
console.info("processed %d items for %s", count, publicLabel);
```

`console.log` maps to the info severity. `info`, `debug`, `warn` and `error`
keep their own severity. Calls synchronously invoke the typed write.
Success returns `undefined`. A refusal or a typed host failure throws.
An empty argument list performs no write. The adapter does not buffer,
retry or redact strings. Use only data suitable for the log's audience.

The finite printer accepts strings, numbers, booleans, null and undefined,
with at most 16 arguments and 256 encoded UTF-8 bytes per message. Arguments
are joined with spaces. `%s`, `%d`/`%i` and `%f` use the
[Console Standard formatter](https://console.spec.whatwg.org/#formatter)
string, base-10 integer and floating conversion respectively; `%%` is an
explicit escaped-percent convenience. `%d` therefore uses `parseInt`, unlike
Node's numeric `%d` extension for fractional strings, booleans or null.
Isolated UTF-16 surrogates become the replacement character before the byte
bound is checked. Objects, functions, symbols, bigint, object/CSS formatting,
trace/timing/group/table/count and other unsupported console methods fail
explicitly. No object getter, custom stringifier or JSON serialization is used.

## Initialization and failure

The compiler defers direct and transitive application initializers until
the first export call. Typed imports and compiler globals are available
before initialization. This keeps initializer logs inside the invocation
and out of the compiler snapshot. A failure is sticky for that instance.
A fresh instance starts uninitialized.

For this profile the compiler rejects top-level await, re-exports, default
and resource exports and unsupported export shapes. When diagnosing an
initializer error, check the deployed grant and budget as well as the
translated source-map location.
