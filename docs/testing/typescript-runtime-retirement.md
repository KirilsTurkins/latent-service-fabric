# Ordinary pending Promise retirement

The signed test checks cancellation, deadlines and the physical retirement of
accepted work. A request can end while a timer or callback still owns resources.

`tools/typescript_runtime_retirement_fixture.py` creates an ordinary async WIT
export and an outside local npm package. Normal native npm locking, resolution
and exact review capture that package. The original package directory is
removed before compilation. The package uses ordinary `Promise`, `setTimeout`
and `clearTimeout`; it does not call an SDK scheduler or shutdown bridge. This
is a local outside package, not a published npm-package claim.

The explicit compiler gate needs the maintained CLOCK engine and its exact
input envelope, pinned compiler tools, and normal contracts/packaging tools:

```sh
python3 -B tools/typescript_runtime_retirement_fixture.py \
  --output "$RUNNER_TEMP/typescript-retirement" --tools "$TS_TOOLS" \
  --contracts "$CONTRACTS" --packager "$PACKAGER" \
  --engine "$CLOCK_ENGINE" --envelope "$CLOCK_ENGINE_INPUT"
```

The generated caller and synchronous fixture companion retain actual build
observations. With `LSF_GUEST_SDK_LANGUAGE=typescript`, `LSF_GUEST_CAPSULES`
pointing to that output, and `LSF_TYPESCRIPT_ROOT_DRAIN_TIMER_OBSERVER=1`, the
existing native signed-node suite can select this ignored case explicitly:

```sh
cargo test --locked -p latent-wasmtime --test local_service -- \
  --ignored --exact \
  runtime::typescript::signed_pending_promise_cancellation_deadline_and_timer_failures_retire_before_fresh_state
```

## Run the signed test

Select `qualify-runtime-retirement` in the [TypeScript guest workflow](../../.github/workflows/typescript-guest.yml).
The [runner](../../tools/qualify_typescript_runtime_retirement.py) checks the
native tools, clock engine and matching source splicer from the same run,
compiles both components and builds the locked `latent-wasmtime` test target
`local_service`. It compares test discovery with the registry at the same
revision and requires the selected case to run exactly once.

The case signs and admits the actual products, waits for the original
Store/read-wait/broker pending-timer witness before root cancellation, and
checks `Cancelled`. The deadline invocation separately establishes the same
pending witness before its one-second original root deadline. A one-second
ordinary timer also establishes pending state before resolving its Promise
to 42. A third failure path observes the root-trap mode. A generic trap alone
does not prove callback execution or timer registration. Each outcome must retire the original
activation, Store, call and result owners before a fresh module returns 42.
The idle check covers six backend owner counters, broker
calls/sessions/handles/results/buffers, read waits, quota activations,
instance reservations and cancellation registrations at the idle boundary.
The original runtime ceilings, five-second pending witness and two-second
physical-idle bound remain unchanged.

The test also requires an accepted-work case and a subsequent fresh
invocation. The application returns 42 while scheduling a due timer. That
timer's Promise job alone starts a distinct one-second timer. The signed test
must observe the nested wait and then return 42 with all owners idle. An opt-in,
bounded host witness independently requires root admission, first timer
admission, root close, settlement of that same original root Task, and only
then the nested timer admission. It compares the token privately and records
only the match and owner-count reduction, never token values. The observer
does not grant admission or alter scheduling, and it is absent by default.

An accepted callback error has a distinct source and reference mode. A generic
trap cannot identify the callback that raised it. Check late wakes, exhaustion,
fairness and callback drain against the
[TypeScript runtime](../component-development/runtime-capabilities.md#typescript)
using the [signed runtime jobs](../../.github/workflows/typescript-guest.yml).
