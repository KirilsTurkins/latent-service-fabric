# Use an npm timer dependency

The [delay fixture](../../tools/typescript_published_delay_fixture.py) captures
`delay@7.0.0`, `unlimited-timeout@0.1.0` and `random-int@3.1.0` through the
[ordinary npm workflow](typescript-dependencies.md). Select a runtime with
activation clocks and timers. The default `delay` uses `performance.now()`
and the guest's `setTimeout` and `clearTimeout`. The timer and callback
remain owned by the invocation.

```ts
import delay, { clearDelay } from "delay";

export async function skipWait(): Promise<number> {
  const wait = delay(1000, { value: 42 });
  clearDelay(wait);
  return await wait;
}
```

Pass the exact Promise returned by `delay` to `clearDelay`. Clearing resolves
that Promise with its configured value. To reject a wait instead, pass an
AbortSignal and attach the rejection handler before aborting. Preserve the
reason, which may be an object. Promise settlement and physical retirement
of the timer are separate events.

## Check the selected paths

The [published delay workflow](../../.github/workflows/typescript-published-delay.yml)
exercises the following cases.

1. An ordinary delay resolves its original value.
2. A real timer, an independent microtask and a returned nested Promise preserve
   the exact `before,after,micro,timer,nested` progression.
3. `clearDelay` clears the exact returned Promise's long timeout and settles its
   original value.
4. A pre-aborted signal rejects with the identical object reason.
5. A pending delay has its rejection observer attached in the creation turn;
   another original short delay crosses a real timer turn before abort, and
   rejection preserves the identical object reason.
6. A fresh invocation after clearing/rejection resolves another ordinary delay
   with its module counter starting fresh.

The selected paths use the original declarations without a Node type provider.
The presence of `random-int` in the captured graph does not itself require an
entropy call. The separate `rangeDelay` path uses `Math.random` and needs
its own runtime selection and grant.

These timers stop with the activation. To deliver a durable operation after
a successful command, use a supported [intent](transactional-authoring.md).
