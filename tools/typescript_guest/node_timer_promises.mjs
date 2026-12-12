const later = globalThis.setTimeout, stop = globalThis.clearTimeout;
const immediate = globalThis.setImmediate, discard = globalThis.clearImmediate;
const repeat = globalThis.setInterval, cancel = globalThis.clearInterval;

function optionsFor(options) {
  if (__lsfSnapshotActive) throw new TypeError('snapshot-time-promise-timer-unsupported');
  if (options === undefined) return;
  if (!options || typeof options !== 'object' || Array.isArray(options)) throw new TypeError('timer options');
  if (options.ref !== undefined && options.ref !== true) throw new TypeError('guest-timer-ref-required');
  const signal = options.signal;
  if (signal !== undefined && !(signal instanceof AbortSignal)) throw new TypeError('timer AbortSignal');
  return signal;
}

function delay(ms) {
  if (typeof ms !== 'number') throw new TypeError('timer delay');
  return ms >= 1 && ms <= 2147483647 ? Math.trunc(ms) : 1;
}

function aborted(signal) {
  const err = new Error('The operation was aborted', {cause: signal.reason});
  err.name = 'AbortError';
  err.code = 'ABORT_ERR';
  return err;
}

function once(ms, value, options) {
  return new Promise((resolve, reject) => {
    const signal = optionsFor(options);
    if (signal?.aborted) throw aborted(signal);
    let handle;
    function done() {
      signal?.removeEventListener('abort', abort);
      resolve(value);
    }
    function abort() {
      signal.removeEventListener('abort', abort);
      try {
        if (ms === undefined) discard(handle);
        else stop(handle);
      } catch (error) {
        reject(error);
        return;
      }
      reject(aborted(signal));
    }
    handle = ms === undefined ? immediate(done) : later(done, delay(ms));
    try {
      signal?.addEventListener('abort', abort, {once: true});
    } catch (error) {
      if (ms === undefined) discard(handle);
      else stop(handle);
      throw error;
    }
  });
}

export function setTimeout(ms = 1, value, options) {
  return once(ms, value, options);
}

export function setImmediate(value, options) {
  return once(undefined, value, options);
}

export function setInterval(ms = 1, value, options) {
  let signal, handle, pending, failure, closed = false, ticks = 0;
  function end(error) {
    if (closed) return;
    closed = true;
    ticks = 0;
    try {
      if (handle !== undefined) cancel(handle);
      signal?.removeEventListener('abort', abort);
    } catch (cause) {
      error = cause;
    }
    if (!pending) failure = error;
    else if (error) pending.reject(error);
    else pending.resolve({done: true, value: undefined});
    pending = signal = handle = undefined;
  }
  function abort() { end(aborted(signal)); }
  function tick() {
    if (closed) return;
    if (pending) {
      const current = pending;
      pending = undefined;
      current.resolve({done: false, value});
    } else if (ticks < 64) ++ticks;
    else end(new RangeError('guest-timer-backlog-limit'));
  }
  return {
    [Symbol.asyncIterator]() { return this; },
    next() {
      if (pending) return Promise.reject(new TypeError('guest-interval-read-pending'));
      if (!closed && handle === undefined) {
        try {
          signal = optionsFor(options);
          if (signal?.aborted) throw aborted(signal);
          handle = repeat(tick, delay(ms));
          signal?.addEventListener('abort', abort, {once: true});
        } catch (error) { end(error); }
      }
      if (failure) {
        const cause = failure;
        failure = undefined;
        return Promise.reject(cause);
      }
      if (closed) return Promise.resolve({done: true, value: undefined});
      if (ticks) {
        --ticks;
        return Promise.resolve({done: false, value});
      }
      return new Promise((resolve, reject) => { pending = {resolve, reject}; });
    },
    async return(result) {
      end();
      if (failure) throw failure;
      return {done: true, value: result};
    },
    async throw(error) {
      end(error);
      failure = undefined;
      throw error;
    },
  };
}

export const scheduler = Object.freeze({
  wait(ms, options) { return setTimeout(ms, undefined, options); },
  yield() { return setImmediate(); },
});
export default {setTimeout, setImmediate, setInterval, scheduler};
