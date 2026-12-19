# Deterministic timing and cancellation tests

Use committed state and explicitly owned futures to establish when work
is ready. A sleep, a yield count or a cancellation request cannot tell you
whether a task is still queued, executing or retired. The helpers in this
guide are for tests only.

## Choose a coordination mechanism

| Situation | Test mechanism |
| --- | --- |
| Admission after a policy lookup | Set the budget to 50 ms, advance the test clock by 0, 39, 50 and 75 ms and repeat with a different wall clock. Check the permit or refusal at each boundary. |
| Fixed pool with an explicit cancellation or task abort | Observe a committed wait. Exercise both orders of release and cancellation. Check capacity and owner retirement on single-thread and multithreaded runtimes. |
| Activation runner or native backend | Use its entry and proceed barriers and observe unfinished work at the execution boundary. A manual clock cannot force a native transition. |

The [local measurement script](../../tools/measure_deterministic_tests.py)
uses `admission.policy-deadline` and `scheduler.fixed-pool-races`. Compare
the exact package, selector, test names, source revision and counts before
interpreting the timings. Use [the test selector](../../tools/test.py) and
its suite inventory for CI coverage. The local timing labels do not change
which tests a pull request runs.

## Clock domains

`TestClock::new(wall_unix_millis, monotonic, maximum_waiters)` implements the
existing `latent_core::ActivationClock` interface. Clones share one coherent
sample. `advance` moves only monotonic time forward with checked arithmetic;
`set_wall_unix_millis` independently changes wall observations. Convert an incoming
wall deadline once through the existing production admission seam; never restart
an already granted monotonic deadline when wall time changes.

`sleep_until` registers on its first poll, not construction. At the exact deadline,
`advance` removes due registrations and wakes them outside the clock lock. Dropping
a pending sleep removes its registration. Capacity is fixed, stale dropped timers
do not consume reused capacity, and counter arithmetic never wraps.

Advancing this clock wakes **only its own manual sleeps**. An `ActivationClock`
consumer's existing production wait mechanism is unchanged. Tokio `start_paused`
and `advance` affect Tokio's timer driver, not this clock or `std::time::Instant`.
Neither clock controls a native backend or child process. Use the real execution
and process supervision boundaries for those. The helper tests retain a real
`SystemActivationClock`/Tokio timer integration check and verify the separation
between all three host clock domains.

The executable [deadline example](../../crates/latent-testkit/examples/deadline.rs)
registers a timer, jumps wall time backwards, advances to just before expiry, and
then asserts the exact wake and zero remaining registrations:

```sh
cargo run -p latent-testkit --no-default-features --example deadline --locked
```

## Current readiness and owner retirement

`Rendezvous::new(capacity)` retains fixed-size metadata, never work or buffers.
`track(owner)` returns an opaque registration and a `Tracked<T>` owner. Record
`Requested -> Queued -> Entered -> CancellationObserved` only after the relevant
subsystem action commits. Legal bypasses include immediate entry and cancellation
before entry. `Retired` cannot be manually committed: it is published only after
the tracked value is dropped, including unwinding.

`Tracked::pause` registers a live gate on poll. `blocked(registration, stage)`
checks the current stage and pause and issues a generation-bound ticket. Release,
dropped pauses, recycled slots and tickets from another fixture cannot establish
readiness for a later pause. A release clears the blocked witness immediately,
not when the task happens to be scheduled again. Observers retain no owner.

`PollProbe::pending` performs one poll without executor luck. Also check the
**actual** subsystem queue, reservation or lease state: an arbitrary pending
future is not proof of queue registration. The scheduler migration deliberately
keeps a queued acquisition unpolled after grant delivery so task abort tests cover
both queued cleanup and delivery-before-acceptance cleanup exactly.

An abort request is not retirement. Join the task that actually owns the resource,
then check both retirement and actual quota/cell/buffer accounting. Cancelling a
client waiting on independently owned native work must not refund the worker's
lease or buffer. The migrated scheduler test keeps that worker at a live gate,
asserts charged ownership after client cancellation, and only permits retirement
after the worker drops its buffer and cell owner.

The executable [cancellation example](../../crates/latent-testkit/examples/cancellation.rs)
uses a weak buffer reference to verify actual destruction, not only an observer
counter:

```sh
cargo run -p latent-testkit --no-default-features --example cancellation --locked
```

Every new asynchronous wait uses `with_watchdog` or the watchdog inside `pause`.
These finite **real-clock** guards detect deadlocks even with paused Tokio time;
they are not readiness mechanisms or performance gates. The guard owns and joins
its watchdog thread on success, cancellation and panic. A watchdog cannot preempt
a blocking `Future::poll`; retain a finite outer process/job timeout for native
or blocking code. Do not retry a failed test until it passes.

## Dependency isolation and validation

Low-level admission/scheduler tests select the neutral implementation directly:

```toml
[dev-dependencies]
latent-core = { path = "../latent-core", features = ["test-support"] }
```

Use `latent_core::test_support::{TestClock, DeterministicIds}` and
`latent_core::test_support::coordination::{Rendezvous, PollProbe, Stage}` there.
The standard-library-only helpers and their 21 unit tests live together under
`latent-core/src/test_support/`. The feature is opt-in. Tokio and tempfile are
**dev-dependencies only** of core, used to run the relocated tests; core has no
production dependencies and no back edge into a workspace crate. Production
clock hooks and scheduling semantics remain unchanged.

`latent-testkit` re-exports those exact modules and types, including its existing
root-level exports. Existing harness users and the executable examples retain
their import paths. Its default `runtime` feature still gates the optional
activation/executor/node/telemetry harness dependencies, but **feature gating is
not an exception to the workspace acyclicity rule**. Upstream crates must not add
a testkit dependency, even with `default-features = false`.

Storage tests requiring an actual child or Linux resource observation depend on
the neutral [latent-test-process crate](../../crates/latent-test-process/Cargo.toml).
It owns the bounded `OwnedProcess` pipe readers, watchdog, explicit termination
and reap, plus identity-bound current/child probes. It has only external Tokio
and serde dependencies and no edge to a node, runtime harness, or provider. The
testkit `process` and `resources` modules re-export these same types. The
process/probe regression cases run in the new crate rather than disappearing
from the suite inventory; API type identity is checked separately in testkit.

```sh
python3 tools/validate_foundation.py
python3 tools/check_testkit_dependencies.py
python3 -m unittest tools.tests.test_deterministic_tests tools.tests.test_testkit_dependencies
cargo test -p latent-core --features test-support --lib --locked test_support:: -- --test-threads=1
cargo test -p latent-core --features test-support --lib --locked test_support:: -- --test-threads=4
cargo test -p latent-admission -p latent-scheduler --lib --locked
cargo test -p latent-test-process --all-targets --locked
cargo test -p latent-testkit --no-default-features --lib --test test_support_compatibility --locked
cargo test -p latent-testkit --lib --test test_support_compatibility --locked
```

The guard first invokes the existing foundation validator over **all** workspace
manifest edges, including optional, development, build and target-specific edges.
Only then does it inspect independently selected Cargo graphs, including their
test dependencies. The Python regressions exercise admission, scheduler and
capability cycles through the testkit. They also cover aliases, optional,
target-specific and build edges, feature selection, empty graphs and
heavyweight dependencies.

The tests cover fixed IDs, explicit wakeups, missing readiness,
stale/recycled/foreign tickets, premature retirement, buffer ownership, capacity
limits, abort, panic and real watchdog expiry. Both current-thread and
multi-thread Tokio runtimes exercise the controlled scripts. Re-export tests
ensure both import surfaces use identical types and shared clock state. Existing
ignored resource/qualification tests keep their separate explicit entrypoints.

## Measure the selected tests

To compare the controlled tests with the original sleep and barrier tests,
use a clean checkout of each revision on the same host. The original source
commit must be available locally. Choose a new worktree directory.

```sh
git worktree add --detach ../timing-baseline 50f003dd006e0786494936c49e55dc683cf26fd6
python3 tools/measure_deterministic_tests.py \
  --baseline ../timing-baseline --output target/deterministic-tests.json
```

The runner builds before timing and checks the exact test selectors and
counts. Admission selects one test with eight controlled cases in the current
tree. The scheduler selects seven tests here and three on the baseline.
Each group runs five times with one and four libtest threads. Execution
includes process startup and teardown. A failed or partial run cannot be
used for a timing comparison. The timings apply to these tests only.
