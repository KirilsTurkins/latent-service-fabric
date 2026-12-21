# How the C guest runtime owns a worker

See [C thread preparation](c-thread-preparation.md) for the project, host
and grant selections. This page describes how a cooperative worker can
suspend, resume and return without giving a sibling its stack or thread-local
values.

## Ordinary creation and guarded bootstrap source

Each running C context has a 144-byte record with a 32-byte stack and
thread-local storage prefix. It holds the activation's task, native and
result tokens, a creation state and typed pthread or C11 start and result
fields. Root ownership is lazy.

1. Reserve a slot in the 32-record registry. The registry cannot raise a
   smaller operator limit. Admit the child task, native and result owners
   before allocating its context, 64 KiB C stack and thread-local image.
2. Pass the original task token to the native broker before the canonical
   child creation instruction. A confirmed failure before creation can
   release the unstarted allocations and settle their owners. A trap or
   uncertain start keeps ownership until cleanup can prove retirement.
3. Switch stack and thread-local pointers together on suspension and resume.
   Each child starts from the original initialization template. A child
   cannot inherit another worker's current values by reusing its slot.

## Wait, wake and reacquire a lock

The runtime supports normal, recursive and error-checking pthread mutexes,
plain and recursive C11 mutexes and condition waits. A contended call
acquires a wait owner before publishing its record on the admitted C stack.
Suspension parks the caller and lets an eligible sibling run. Notification
schedules a continuation. A condition waiter keeps its wait owner through
mutex reacquisition, including after a timeout.

For timed locks, condition waits, `nanosleep` and `thrd_sleep`, select
compatible clock facilities alongside the thread profile. Check the
[ordinary timed calls](../../.github/workflows/c-timed-runtime.yml) and
[guest runtime checks](../testing/guest-runtime-checks.md).

## Once initialization across an owned wait

The maintained [synchronization source](../../sdk/c-guest/runtime/synchronization.c)
implements ordinary `pthread_once`/C11 `call_once` on the pinned common memory32
once-word ABI. While initialization is in progress, that word identifies the
original initializer's live stack/context. Contenders validate that owner and
park through the existing owned-wait path. Completion publishes the initialized
state before waking them; it cannot run a second initializer or transfer the
original wait/task authority.

A recursive call cannot report successful initialization. Use the
[once controls](../../.github/workflows/c-once-runtime.yml) to check a
competing caller while the initializer is waiting.

## Keys and destructors

The [key registry](../../sdk/c-guest/runtime/tls-keys.c) supplies pthread
keys and C11 `tss_*` through one set of 128 slots per Store. Each context
has its own values. Deleting a key does not call its destructor. Generation
checks prevent reuse from exposing a stale value. Exhausted generations
retire the slot. The selected `errno` follows the current context.

Closing clears a value before invoking its destructor. A destructor can
reinstall a value, with at most four passes in total. Recursive closing
returns `EDEADLK`. If a value remains after the fourth pass, closing returns
`EBUSY` and the owner stays charged.

## Result and retirement

A join checks the actual thread-local destructors and final frame exit
before releasing the worker backing. The root wrapper keeps the canonical
result in Wasm locals through the C finish function and destructor calls.
It checks the stack and frame state, marks the frames exited and settles
the root's logical native and task tokens. Missing lazy tokens must be a
zero pair. A malformed pair or settlement failure traps. Detachment follows
both settlements. Physical stack and metadata owners last through Store
destruction.
