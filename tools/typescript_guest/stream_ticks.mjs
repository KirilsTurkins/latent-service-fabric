// Private scheduler used by the reviewed Node stream implementation.
const capacity = 256;
const dispatchWindow = 64;
const enqueue = globalThis.queueMicrotask.bind(globalThis);
let records, head = 0, count = 0, scheduled = false, failure;

function dispatch() {
  try {
    for (let turn = 0; count && turn < dispatchWindow; ++turn) {
      const row = records[head];
      records[head] = undefined;
      head = (head + 1) % capacity;
      --count;
      Reflect.apply(row.callback, undefined, row.args);
    }
    if (count) enqueue(dispatch);
    else scheduled = false;
  } catch (error) {
    failure = {error};
    throw error;
  }
}

export function nextTick(callback, ...args) {
  if (__lsfSnapshotActive) throw new TypeError('snapshot-time-stream-tick-unsupported');
  if (failure) throw failure.error;
  if (typeof callback !== 'function') throw new TypeError('stream tick callback');
  if (count >= capacity || args.length > 8) throw new RangeError('guest-stream-tick-limit');
  records ??= new Array(capacity);
  records[(head + count) % capacity] = {callback, args};
  ++count;
  if (scheduled) return;
  scheduled = true;
  try { enqueue(dispatch); }
  catch (error) { failure = {error}; throw error; }
}
