import promises from 'node:timers/promises';

const schedule = globalThis.setTimeout, repeat = globalThis.setInterval;
const stop = globalThis.clearTimeout, cancel = globalThis.clearInterval;
const setImmediate = globalThis.setImmediate, clearImmediate = globalThis.clearImmediate;
const apply = Reflect.apply;
const entries = new WeakMap();

class Timeout {
  hasRef() { return entries.has(this); }
  ref() { return this; }
  unref() {
    const error = new Error('Unreferenced background work is unavailable in this activation');
    error.code = 'ERR_LSF_UNSUPPORTED';
    throw error;
  }
  refresh() {
    const record = entries.get(this);
    if (record) {
      disarm(record);
      arm(this, record);
    }
    return this;
  }
  close() {
    clearTimeout(this);
    return this;
  }
}

function disarm(record) {
  if (record.ticket !== undefined) {
    (record.interval ? cancel : stop)(record.ticket.id);
    record.ticket = undefined;
  }
}

function arm(handle, record) {
  const ticket = {};
  function fire() {
    if (record.ticket !== ticket) return;
    if (!record.interval) record.ticket = undefined;
    apply(record.callback, handle, record.args);
  }
  ticket.id = (record.interval ? repeat : schedule)(fire, record.ms);
  record.ticket = ticket;
}

function create(callback, ms, args, interval) {
  if (__lsfSnapshotActive) throw new TypeError('snapshot-time-callback-timer-unsupported');
  if (typeof callback !== 'function') throw new TypeError('timer callback');
  if (args.length > 16) throw new RangeError('guest-timer-argument-limit');
  if (typeof ms !== 'number') throw new TypeError('timer delay');
  const handle = new Timeout();
  const record = {callback, args, interval, ms: ms >= 1 && ms <= 2147483647 ? Math.trunc(ms) : 1};
  arm(handle, record);
  entries.set(handle, record);
  return handle;
}

export function setTimeout(callback, ms = 1, ...args) {
  return create(callback, ms, args, false);
}

export function setInterval(callback, ms = 1, ...args) {
  return create(callback, ms, args, true);
}

export function clearTimeout(handle) {
  const record = entries.get(handle);
  if (!record) return;
  disarm(record);
  entries.set(handle, null);
}

export function clearInterval(handle) { clearTimeout(handle); }
export {promises, setImmediate, clearImmediate};
export default {setTimeout, setInterval, setImmediate, clearTimeout, clearInterval, clearImmediate, promises};
