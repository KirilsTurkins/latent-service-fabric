# TypeScript standard clock boundary

The maintained compiler supplies ordinary `Date` and `performance` calls beneath
unchanged application and captured dependency code. The explicitly selected
`spidermonkey-activation-promises-clocks-v1` and
`spidermonkey-activation-promises-clocks-imports-v1` profiles use the existing
typed wall and monotonic clock backend. Both exact clock imports must be
declared. Operators must install their provider bindings, policies and grants.
Selecting a profile grants no clock or timer authority.

| Ordinary API | Selected behavior |
| --- | --- |
| `Date.now()` | Current authorized Unix milliseconds |
| `Date()` as a function, with any arguments | Current authorized wall-time string. Date ignores those arguments |
| `new Date()` | Current authorized wall time |
| `performance.now()` | Activation-relative monotonic milliseconds. The first sample is zero |
| `performance.timeOrigin` | Authorized wall-time origin from the existing engine backend |
| `new Date(explicit arguments)`, `Date.parse`, `Date.UTC` | Ordinary deterministic Date behavior, including invalid `new Date(undefined)` |

Application clock reads without an approved profile throw
`unsupported:standard-clock-without-approved-profile`. They do not return a
frozen build timestamp. Explicit Date arguments and static parsing remain
available without clock authority. Provider errors preserve their original
identity. The wrapper does not retry or synthesize a timestamp.

The application-realm guard is installed after compiler/engine bootstrap. It
refuses snapshot-time direct or captured-reference clock observations before
accessing a provider. Existing Console-selected activation initialization stays
separate. This does not defer every top-level clock-using library initializer or
permit mutable request identity in a shared snapshot. Engine core bytes and
their original source/input receipt are not rewritten by this compiler guard.

## Check clock access

Run the [TypeScript guest workflow](../../.github/workflows/typescript-guest.yml)
on the revision under test.

```sh
gh workflow run typescript-guest.yml --ref YOUR_REVIEWED_BRANCH \
  -f qualify-standard-clocks=true
```

The [clock checks](../../tools/qualify_typescript_standard_clocks.py) verify
the engine against the current SDK files and activation interface. The job
pairs the engine with the source-built compiler splicer from the same run.
Both use the same private memory and allocation bindings. The default
synchronous compiler has a different binding layout. The job compiles a
clock greeting, a word-count probe without clock imports and the companion
applications.
The greeting captures an outside library and transitive resources through
normal npm authoring. Its original source directory is removed before compilation.

The job checks 47 signed outcomes, including three missing-grant denials,
selected and unselected clock calls, traps, fuel exhaustion and fresh
calls after failure. Two compiler probes must refuse both a direct clock
read and a captured clock function during snapshot creation.

The encoder may prune unused readiness imports. For the clock profile,
the parser permits omission of `observe`, `wait-for`, `wait-until` and their
exclusive `phase` and `observation` types. The activation ABI digest still
covers those declarations. Retained activation functions, types, clock
interfaces and application exports must match.

Install the bounded activation runtime alongside the clocks. The native
engine also needs the same eight-operation runtime support grant as Fetch
for its asynchronous cancellation builtin. Without that owner, admission
fails before a missing-clock case reaches the guest. Keep that grant fixed
while testing the three clock denials.

These calls test clock access only. See the [entropy boundary](typescript-standard-entropy.md)
for `Math.random()` and the [runtime semantics](../testing/typescript-runtime-semantics.md)
for timers.
