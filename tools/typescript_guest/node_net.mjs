// Finite ordinary TCP Socket API. The compiler supplies this factory's backend;
// applications select normal imports, never a transport/caller id/resource.
import {socketWriteSize, copySocketWrite} from './node_buffer.mjs';

// Address classification is guest-local. The numeric part has at most 45
// characters, including an IPv4 tail. A zone identifier can be longer.
function ipv4Text(text) {
  if (text.length < 7 || text.length > 15) return false;
  const octets = text.split('.');
  return octets.length === 4 && octets.every(octet =>
    /^(?:0|[1-9][0-9]{0,2})$/.test(octet) && Number(octet) <= 255);
}

function isIPv4(value) {
  return ipv4Text(`${value}`);
}

function isIPv6(value) {
  const text = `${value}`;
  const zone = text.indexOf('%');
  const end = zone < 0 ? text.length : zone;
  if (end < 2 || end > 45 || zone === text.length - 1) return false;
  if (zone >= 0) {
    for (let i = zone + 1; i < text.length; i++) {
      const code = text.charCodeAt(i);
      if (!(code >= 48 && code <= 57 || code >= 65 && code <= 90 ||
            code >= 97 && code <= 122 || code === 45 || code === 46 || code === 58)) return false;
    }
  }

  let address = zone < 0 ? text : text.slice(0, end);
  if (address.includes('.')) {
    const colon = address.lastIndexOf(':');
    if (colon < 0 || !ipv4Text(address.slice(colon + 1))) return false;
    address = address.slice(0, colon + 1) + '0:0';
  }
  const halves = address.split('::');
  if (halves.length > 2) return false;
  let groups = 0;
  for (const half of halves) {
    if (!half) continue;
    const words = half.split(':');
    if (!words.every(word => /^[0-9a-fA-F]{1,4}$/.test(word))) return false;
    groups += words.length;
  }
  return halves.length === 2 ? groups < 8 : groups === 8;
}

function isIP(value) {
  // Node coerces independently on each attempted address family.
  if (isIPv4(value)) return 4;
  return isIPv6(value) ? 6 : 0;
}

// Adopted read buffers belong to the guest. Keep only the unfinished bytes
// between callbacks so a three-byte UTF-8 suffix cannot retain a whole window.
function socketDecoder(Buffer, requested) {
  const name = requested == null || requested === '' ? 'utf8' : requested;
  if (!Buffer.isEncoding(name))
    throw Object.assign(new TypeError('Unknown socket encoding'), {code: 'ERR_UNKNOWN_ENCODING'});
  const aliases = {'utf-8': 'utf8', 'utf-16le': 'utf16le', ucs2: 'utf16le', 'ucs-2': 'utf16le', binary: 'latin1'};
  const lower = name.toLowerCase(), encoding = aliases[lower] ?? lower;
  let tail, utf16Missing = 0;
  function utf8End(bytes) {
    const end = bytes.length;
    let at = end - 1;
    while (at >= 0 && end - at <= 4 && (bytes[at] & 0xc0) === 0x80) --at;
    if (at < 0 || end - at > 3) return end;
    const byte = bytes[at];
    const width = byte >= 0xf0 && byte < 0xf8 ? 4 : byte >= 0xe0 && byte < 0xf0 ? 3 :
      byte >= 0xc0 && byte < 0xe0 ? 2 : 0;
    return end - at < width ? at : end;
  }
  return {
    encoding, ended: false,
    write(bytes) {
      let prefix = '';
      if (tail !== undefined) {
        // Node finishes a previously started UTF-16 code unit or surrogate
        // pair before looking for a new boundary in the rest of this chunk.
        if (utf16Missing) {
          const take = Math.min(utf16Missing, bytes.length);
          tail = Buffer.concat([tail, bytes.subarray(0, take)]);
          utf16Missing -= take;
          if (utf16Missing) return '';
          prefix = tail.toString(encoding);
          bytes = bytes.subarray(take);
        } else {
          bytes = Buffer.concat([tail, bytes]);
        }
        tail = undefined;
      }
      let end = bytes.length;
      if (encoding === 'utf8') end = utf8End(bytes);
      else if (encoding === 'base64' || encoding === 'base64url') end -= end % 3;
      else if (encoding === 'utf16le') {
        if (end % 2) { --end; utf16Missing = 1; }
        else if (end && (bytes[end - 1] & 0xfc) === 0xd8) { end -= 2; utf16Missing = 2; }
      }
      if (end < bytes.length) tail = Buffer.from(bytes.subarray(end));
      if (end === 0) return prefix;
      if (encoding === 'utf8' && end === 1 && bytes[0] < 128) return prefix + String.fromCharCode(bytes[0]);
      return prefix + bytes.toString(encoding, 0, end);
    },
    end() {
      const remaining = tail;
      tail = undefined; utf16Missing = 0;
      return remaining === undefined ? '' : remaining.toString(encoding);
    },
  };
}

export function createNodeNetModule(transport, Buffer, snapshotActive, target = globalThis) {
  const queue = target.queueMicrotask.bind(target);
  const sameValue = Object.is;
  const setTimer = target.setTimeout.bind(target), clearTimer = target.clearTimeout.bind(target);
  let queuedBytes = 0, queuedRecords = 0, readableCalls = 0, pipeRegistrations = 0;
  const ReadPromise = target.Promise ?? Promise;
  const observedReadError = () => {};
  const maxQueuedBytes = 65536, maxQueuedRecords = 16, windowBytes = 16384;
  const codes = Object.freeze({
    'invalid-input': 'EINVAL', 'invalid-state': 'ERR_INVALID_STATE', unsupported: 'ENOTSUP',
    denied: 'EACCES', revoked: 'EACCES', exhausted: 'ERR_LSF_RESOURCE_EXHAUSTED',
    'dns-failed': 'ERR_LSF_DNS_FAILED', 'tls-failed': 'ERR_LSF_TLS_FAILED',
    'connect-failed': 'ERR_LSF_CONNECT_FAILED', timeout: 'ETIMEDOUT', cancelled: 'ABORT_ERR',
    'io-failed': 'EIO', uncertain: 'ERR_LSF_UNCERTAIN',
  });
  function error(code, syscall, original, accepted = 0, possible = false) {
    const value = new target.Error('lsf-node-net:' + code);
    value.code = code; value.syscall = syscall;
    value.acceptedPrefixBytes = accepted;
    value.mayHaveApplied = possible || original !== undefined && syscall === 'write';
    const payload = original?.payload;
    if (payload && Object.hasOwn(codes, payload.code) &&
        Number.isInteger(payload.acceptedPrefixBytes) && payload.acceptedPrefixBytes >= 0 &&
        payload.acceptedPrefixBytes <= windowBytes && typeof payload.mayHaveApplied === 'boolean') {
      value.code = codes[payload.code]; value.streamCode = payload.code;
      value.acceptedPrefixBytes += payload.acceptedPrefixBytes;
      value.nativeAcceptedPrefixBytes = payload.acceptedPrefixBytes;
      value.nativeMayHaveApplied = payload.mayHaveApplied;
      value.mayHaveApplied = payload.mayHaveApplied || accepted > 0 || payload.acceptedPrefixBytes > 0;
    }
    if (original !== undefined) value.cause = original;
    return value;
  }
  const unsupported = (name, possible = false) => error('ERR_LSF_UNSUPPORTED_OPERATION', name, undefined, 0, possible);
  function abortRead() {
    const cause = error('ABORT_ERR', 'read');
    cause.name = 'AbortError';
    return cause;
  }
  function object(value, allowed) {
    if (value === null || typeof value !== 'object' || Array.isArray(value) ||
        Object.keys(value).some(name => !allowed.includes(name))) throw error('ERR_INVALID_ARG_VALUE', 'options');
    return value;
  }
  function destination(args) {
    let options, listener;
    if (args[0] !== null && typeof args[0] === 'object') {
      options = object(args[0], ['host', 'port']); listener = args[1];
      if (args.length > 2) throw error('ERR_INVALID_ARG_VALUE', 'connect');
    } else {
      if (args.length > 3) throw error('ERR_INVALID_ARG_VALUE', 'connect');
      options = {port: args[0], host: typeof args[1] === 'string' ? args[1] : undefined};
      listener = typeof args[1] === 'function' ? args[1] : args[2];
    }
    let port = options.port;
    if (typeof port === 'string' && /^[1-9][0-9]{0,4}$/.test(port)) port = Number(port);
    if (!Number.isInteger(port) || port < 1 || port > 65535 ||
        listener !== undefined && typeof listener !== 'function') throw error('ERR_INVALID_ARG_VALUE', 'connect');
    const host = options.host === undefined ? 'localhost' : options.host;
    if (typeof host !== 'string' || !host.length || host.length > 253 ||
        /[^a-zA-Z0-9.:-]/.test(host)) throw error('ERR_INVALID_ARG_VALUE', 'connect');
    return [{host: host.toLowerCase(), port, transport: 'tcp', timeoutMillis: undefined}, listener];
  }
  function writeSize(data, encoding) {
    if (typeof data === 'string') {
      if (data.length > windowBytes) throw error('ERR_OUT_OF_RANGE', 'write');
      return socketWriteSize(data, encoding);
    }
    if (!(data instanceof target.Uint8Array) || encoding !== undefined)
      throw error('ERR_INVALID_ARG_TYPE', 'write');
    const length = socketWriteSize(data);
    if (length > maxQueuedBytes) throw error('ERR_INVALID_ARG_TYPE', 'write');
    return length;
  }
  // A socket-enabled realm exposes the same non-registry key to every dependency.
  if (Symbol.asyncDispose === undefined)
    Object.defineProperty(Symbol, 'asyncDispose', {value: Symbol('Symbol.asyncDispose')});

  let createConnection;
  class Socket {
    #token; #listeners = new Map(); #writes = []; #dataAdmission;
    #endCallbacks; #nextEndCallback = 0; #endFailureQueued = false; #endWriteGate;
    #invalidEndCallbacks; #nextInvalidEndCallback = 0; #invalidEndError;
    #invalidEndQueued = false; #invalidEndAdmitted = false;
    #readBusy = false; #writeBusy = false; #connectBusy = false; #chunk;
    #readWaiters; #observesReadErrors = false; #decoder; #pipes;
    #progressing = false; #stopReady = false; #stopUncertain = false; #closeStarted = false; #nativeClosed = false;
    #cleanupFault; #disposals; #notificationQueued = false; #notificationDone = false;
    #connecting = false; #connected = false; #destroyed = false; #closed = false;
    #ending = false; #finished = false; #eof = false; #flowing = null; #buffered;
    #needDrain = false; #error; #bytesRead = 0; #bytesWritten = 0; #queued = 0; #corkDepth = 0;
    #halfOpen = false; #highWaterMark = windowBytes; #localEnd; #localWriteFailed = false;
    #timeout; #timer; #remotePort; #writeAttempted = false;
    static {
      createConnection = function createConnection(...args) {
        if (args[0] === null || typeof args[0] !== 'object') return new Socket().connect(...args);
        const options = object(args[0], ['host', 'port', 'timeout', 'allowHalfOpen', 'highWaterMark',
          'allowInternalNetworkInterfaces']);
        // A disabled interface-discovery flag needs no lookup. Never accept
        // requests to enumerate local addresses, bind interfaces or dial a list.
        const internal = options.allowInternalNetworkInterfaces;
        if (internal !== undefined && internal !== false) throw error('ERR_INVALID_ARG_VALUE', 'options');
        const socket = new Socket({allowHalfOpen: options.allowHalfOpen, highWaterMark: options.highWaterMark});
        const timeout = options.timeout;
        if (timeout !== undefined && (!Number.isInteger(timeout) || timeout < 0 || timeout > 2147483647))
          throw error('ERR_INVALID_ARG_VALUE', 'setTimeout');
        // Arm once inside the existing transport reservation. A rejected
        // target or refused reservation must leave no orphan idle timer.
        if (timeout) socket.#timeout = timeout;
        args[0] = {port: options.port, host: options.host};
        return socket.connect(...args);
      };
    }
    constructor(options = {}) {
      object(options, ['allowHalfOpen', 'highWaterMark']);
      if (options.allowHalfOpen !== undefined && typeof options.allowHalfOpen !== 'boolean' ||
          options.highWaterMark !== undefined && (!Number.isInteger(options.highWaterMark) ||
          options.highWaterMark < 1 || options.highWaterMark > windowBytes))
        throw error('ERR_INVALID_ARG_VALUE', 'Socket');
      this.#halfOpen = options.allowHalfOpen ?? false;
      this.#highWaterMark = options.highWaterMark ?? windowBytes;
    }
    #writableListeners(group) {
      if (group.emitting) {
        group.rows = group.rows.slice();
        group.emitting = false;
      }
      return group.rows;
    }
    #emit(name, ...args) {
      const group = this.#listeners.get(name);
      if (!group?.rows.length) { if (name === 'error') throw args[0]; return false; }
      const held = this.#token && !this.#notificationDone;
      if (held) transport.enterTail(this.#token);
      // Nested read-only emits share the original registrations. Only a
      // mutation during delivery needs a new array for subsequent listeners.
      const rows = group.rows, wasEmitting = group.emitting;
      group.emitting = true;
      try {
        for (const row of rows) {
          // false = persistent, true = pending once, null = consumed once.
          // Nested emit can consume a row still held by this snapshot. Remove
          // this registration, not the last registration of the same function;
          // a replacement array/listener installed during emit must survive.
          if (row.once === null) continue;
          if (row.once) {
            row.once = null;
            const index = group.rows.indexOf(row);
            if (index >= 0) this.#writableListeners(group).splice(index, 1);
          }
          Reflect.apply(row.listener, this, args);
        }
        return true;
      } finally {
        if (group.rows === rows) group.emitting = wasEmitting;
        // A synchronous emit error caught by the application is not poison.
        if (held) transport.leaveTail(this.#token);
      }
    }
    #user(callback, args) {
      const held = this.#token && !this.#notificationDone;
      if (held) transport.enterTail(this.#token);
      try { return Reflect.apply(callback, undefined, args); }
      finally { if (held) transport.leaveTail(this.#token); }
    }
    #owned(callback) {
      const held = this.#token && !this.#notificationDone;
      if (held) transport.enterTail(this.#token);
      try { return Reflect.apply(callback, this, []); }
      catch (cause) { if (held) transport.poison(this.#token, cause); throw cause; }
      finally { if (held) transport.leaveTail(this.#token); }
    }
    #queuedUser(callback, args, writeRecord = false) {
      const held = this.#token && !this.#notificationDone;
      if (held) transport.enterTail(this.#token);
      let admitted = false;
      try {
        queue(() => {
          try {
            // The queue may retain the closure and still report an error.
            // Only confirmed scheduling can deliver the callback or refund its record.
            if (admitted) this.#user(callback, args);
          } catch (cause) { if (held) transport.poison(this.#token, cause); throw cause; }
          finally {
            if (admitted && writeRecord) --queuedRecords;
            if (held) transport.leaveTail(this.#token);
          }
        });
        admitted = true;
      } catch (cause) { if (held) transport.poison(this.#token, cause); throw cause; }
    }
    #retainEndCallback(callback, invalid) {
      if (queuedRecords >= maxQueuedRecords) throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'end');
      const record = {callback};
      // The reservation precedes publication in either callback list. If
      // allocation fails with uncertain mutation, retain it and fence the
      // original socket instead of admitting another record on that basis.
      ++queuedRecords;
      try {
        if (invalid) (this.#invalidEndCallbacks ??= []).push(record);
        else (this.#endCallbacks ??= []).push(record);
      } catch (cause) {
        if (this.#token) transport.poison(this.#token, cause);
        throw cause;
      }
      return record;
    }
    #rollbackEndCallback(record) {
      const callbacks = this.#endCallbacks;
      if (!callbacks) return false;
      for (let index = this.#nextEndCallback; index < callbacks.length; ++index) {
        if (callbacks[index] !== record) continue;
        for (let next = index + 1; next < callbacks.length; ++next) callbacks[next - 1] = callbacks[next];
        --callbacks.length; --queuedRecords;
        return true;
      }
      return false;
    }
    #deliverEndCallbacks(cause) {
      const callbacks = this.#endCallbacks;
      if (!callbacks) return;
      const end = callbacks.length, args = [cause];
      while (this.#nextEndCallback < end) {
        const index = this.#nextEndCallback;
        this.#user(callbacks[index].callback, args);
        callbacks[index] = undefined; this.#nextEndCallback = index + 1;
        --queuedRecords;
      }
      if (this.#nextEndCallback === callbacks.length) {
        this.#endCallbacks = undefined; this.#nextEndCallback = 0;
      }
    }
    #queueFailedEndCallbacks() {
      if (!this.#endCallbacks || this.#nextEndCallback === this.#endCallbacks.length ||
          this.#endFailureQueued) return;
      this.#endFailureQueued = true;
      const cause = this.#error ?? error('ERR_STREAM_DESTROYED', 'write');
      // A single job retains the original socket tail through every callback.
      // If scheduling is uncertain, leave both the list and tail quarantined.
      this.#queuedUser(() => { if (!this.#stopUncertain) this.#deliverEndCallbacks(cause); }, []);
    }
    #deliverInvalidEndCallbacks() {
      const callbacks = this.#invalidEndCallbacks;
      if (!callbacks) return;
      const args = [this.#error ?? this.#invalidEndError];
      while (this.#nextInvalidEndCallback < callbacks.length) {
        const index = this.#nextInvalidEndCallback;
        this.#user(callbacks[index].callback, args);
        callbacks[index] = undefined; this.#nextInvalidEndCallback = index + 1;
        --queuedRecords;
      }
      this.#invalidEndCallbacks = undefined; this.#nextInvalidEndCallback = 0;
    }
    on(name, listener) { return this.#add(name, listener, false); }
    addListener(name, listener) { return this.on(name, listener); }
    once(name, listener) { return this.#add(name, listener, true); }
    prependListener(name, listener) { return this.#add(name, listener, false, true); }
    #add(name, listener, once, prepend = false, autoResume = true) {
      if (!['connect', 'ready', 'data', 'drain', 'end', 'finish', 'error', 'close', 'timeout', 'pipe', 'unpipe'].includes(name) ||
          typeof listener !== 'function') throw error('ERR_INVALID_ARG_VALUE', 'listener');
      let group = this.#listeners.get(name);
      if (!group) {
        group = {rows: [], emitting: false};
        this.#listeners.set(name, group);
      }
      const row = name === 'data'
        ? {listener, once, admissionFailed: false, admissionFault: undefined}
        : {listener, once};
      const rows = this.#writableListeners(group);
      if (prepend) rows.unshift(row);
      else rows.push(row);
      if (name === 'data' && autoResume && this.#flowing !== false) {
        const previous = this.#dataAdmission;
        this.#dataAdmission = row;
        try { this.resume(); }
        catch (cause) {
          if (row.admissionFailed && sameValue(row.admissionFault, cause)) {
            // Only the built-in resume admission can be rolled back here.
            // Preserve reentrant replacements and avoid allocating in refusal.
            // A now-empty private array may remain as this socket's state.
            const rows = group.rows;
            for (let index = 0; index < rows.length; ++index) {
              if (rows[index] !== row) continue;
              for (let next = index + 1; next < rows.length; ++next) rows[next - 1] = rows[next];
              --rows.length;
              break;
            }
          }
          throw cause;
        } finally {
          this.#dataAdmission = previous;
          row.admissionFailed = false; row.admissionFault = undefined;
        }
      }
      return this;
    }
    off(name, listener) { return this.removeListener(name, listener); }
    removeListener(name, listener) {
      const group = this.#listeners.get(name);
      if (group) {
        const index = group.rows.findLastIndex(row => row.listener === listener);
        if (index >= 0) this.#writableListeners(group).splice(index, 1);
      }
      return this;
    }
    removeAllListeners(name) {
      if (name === undefined) this.#listeners.clear(); else this.#listeners.delete(name);
      return this;
    }
    listenerCount(name) { return this.#listeners.get(name)?.rows.length || 0; }
    emit(name, ...args) { return this.#emit(name, ...args); }
    #prepareConnect(listener) {
      this.#touch();
      if (listener) this.once('connect', listener);
      if (this.#destroyed) throw error('ERR_SOCKET_CLOSED', 'connect');
    }
    connect(...args) {
      if (snapshotActive()) throw error('ERR_LSF_SNAPSHOT_EFFECT', 'connect');
      if (this.#token || this.#connecting || this.#connected || this.#destroyed)
        throw error('ERR_SOCKET_CLOSED', 'connect');
      const [request, listener] = destination(args);
      this.#connecting = true;
      try { this.#token = transport.reserve(this.#afterTail, this, this.#prepareConnect, listener, true); }
      catch (cause) { this.#connecting = false; throw cause; }
      // A local writable finish and the first real connection have distinct callbacks.
      if (this.#localEnd) {
        this.#localEnd = undefined; this.#ending = false; this.#finished = false;
      }
      this.#connectBusy = true; this.#remotePort = request.port;
      let failed = false, cause;
      try { transport.connect(this.#token, request, this.#onConnect, this); }
      catch (value) { failed = true; cause = value; }
      if (failed) { this.#connectBusy = false; this.destroy(error('ERR_LSF_CONNECT_FAILED', 'connect', cause)); }
      return this;
    }
    #onConnect(record) {
      this.#connectBusy = false;
      if (record.borrowFailed || record.logicalFailed) {
        if (!this.#destroyed) this.destroy(error('ERR_LSF_CONNECT_FAILED', 'connect',
          record.borrowFailed ? record.borrowFault : record.logicalFault));
        return;
      }
      if (this.#destroyed) return;
      this.#connecting = false; this.#connected = true; this.#touch();
      // Outside all native translators. The join retains this entire tail.
      this.#emit('connect'); this.#emit('ready');
    }
    #touch() {
      if (this.#timer !== undefined) {
        const previous = this.#timer; this.#timer = undefined; clearTimer(previous);
      }
      if (this.#timeout && !this.#destroyed) {
        // Activation timer ids are not reused. An already selected callback
        // from a cleared/replaced timer must not consume the new timer's slot.
        const timer = setTimer(() => {
          if (this.#timer === timer) this.#owned(this.#onTimeout);
        }, this.#timeout);
        this.#timer = timer;
      }
    }
    #onTimeout() {
      this.#timer = undefined; if (!this.#destroyed) this.#emit('timeout');
    }
    setTimeout(milliseconds, callback) {
      if (this.#destroyed) return this;
      if (!Number.isInteger(milliseconds) || milliseconds < 0 || milliseconds > 2147483647 ||
          callback !== undefined && typeof callback !== 'function') throw error('ERR_INVALID_ARG_VALUE', 'setTimeout');
      if (milliseconds && snapshotActive()) throw error('ERR_LSF_SNAPSHOT_EFFECT', 'setTimeout');
      this.#timeout = milliseconds;
      // Socket idle notification applies before and during connect as well.
      // Do not publish a supplied callback if timer admission refuses.
      this.#touch();
      if (callback) {
        if (milliseconds) this.once('timeout', callback);
        else this.removeListener('timeout', callback);
      }
      return this;
    }
    setEncoding(encoding) {
      const decoder = socketDecoder(Buffer, encoding);
      const buffered = this.#buffered;
      const text = buffered === undefined || typeof buffered === 'string' ? buffered : decoder.write(buffered);
      decoder.ended = this.#decoder?.ended === true;
      this.#decoder = decoder;
      this.#buffered = text || undefined;
      if (buffered !== undefined && this.#buffered === undefined) this.#progress();
      return this;
    }
    get readableEncoding() { return this.#decoder?.encoding ?? null; }
    isPaused() { return this.#flowing === false; }
    pause() { this.#flowing = false; return this; }
    resume() {
      // A callback retained by an enqueue-then-throw implementation remains
      // on its original queue but must not act after this call was refused.
      let admitted = false;
      try { queue(() => { if (admitted) this.#owned(this.#onResume); }); }
      catch (cause) {
        if (this.#dataAdmission) {
          this.#dataAdmission.admissionFailed = true;
          this.#dataAdmission.admissionFault = cause;
        }
        throw cause;
      }
      if (this.#dataAdmission) {
        this.#dataAdmission.admissionFailed = false;
        this.#dataAdmission.admissionFault = undefined;
      }
      this.#flowing = true; admitted = true;
      return this;
    }
    #onResume() {
      if (this.#destroyed || !this.#flowing) return;
      if (this.#buffered !== undefined) { const bytes = this.#buffered; this.#buffered = undefined; this.#emit('data', bytes); }
      this.#progress();
    }
    #nextChunk(resolve, reject) {
      if (this.#error !== undefined) throw this.#error;
      if (this.#buffered !== undefined) {
        const bytes = this.#buffered;
        this.#buffered = undefined;
        this.#emit('data', bytes);
        resolve(bytes);
        if (this.#decoder?.ended) this.#finishReadEnd();
        return;
      }
      if (this.#eof) { resolve(undefined); return; }
      if (this.#notificationDone) throw error('ERR_STREAM_PREMATURE_CLOSE', 'read');
      const waiter = {resolve, reject};
      const waiters = this.#readWaiters ??= [];
      waiters.push(waiter);
      try { this.#progress(); }
      catch (cause) {
        const index = waiters.indexOf(waiter);
        if (index >= 0) waiters.splice(index, 1);
        if (!waiters.length) this.#readWaiters = undefined;
        throw cause;
      }
    }
    #finishReads(cause) {
      const waiters = this.#readWaiters;
      if (!waiters) return;
      this.#readWaiters = undefined;
      for (const waiter of waiters) {
        if (cause === undefined) waiter.resolve(undefined);
        else waiter.reject(cause);
      }
    }
    [Symbol.asyncIterator]() { return this.#iterator(); }
    iterator(options) {
      if (options !== undefined && (options === null || typeof options !== 'object' || Array.isArray(options))) {
        const cause = new TypeError('Expected Socket.iterator options to be an object');
        cause.code = 'ERR_INVALID_ARG_TYPE';
        throw cause;
      }
      return this.#iterator(options);
    }
    #iterator(options) {
      const socket = this, requests = [];
      let started = false, ended = false;
      function stop(returning = false) {
        const active = started && !ended && !socket.#destroyed;
        ended = true;
        if (active && (!returning || options?.destroyOnReturn !== false)) socket.destroy(abortRead());
      }
      function advance() {
        const call = requests[0];
        function settle(deliver, value) {
          requests.shift();
          --readableCalls;
          deliver(value);
          if (requests.length) advance();
        }
        function fail(cause) {
          try { stop(); } catch (cleanup) { cause = cleanup; }
          settle(call.reject, cause);
        }
        try {
          if (call.method === 'next' && !ended) {
            if (!started) {
              started = true;
              socket.pause();
              // The stream keeps its observer for errors delivered after a read.
              socket.#observeReadErrors();
            }
            socket.#nextChunk(value => {
              if (value === undefined) ended = true;
              settle(call.resolve, {value, done: ended});
            }, fail);
            return;
          }
          if (call.method !== 'next') stop(call.method === 'return');
          if (call.method === 'throw') throw call.value;
          const value = call.method === 'return' ? call.value : undefined;
          if (value !== null && (typeof value === 'object' || typeof value === 'function')) {
            ReadPromise.resolve(value).then(
              resolved => settle(call.resolve, {value: resolved, done: true}), fail);
          } else settle(call.resolve, {value, done: true});
        } catch (cause) { fail(cause); }
      }
      // Only the first queued request can start a read. All iterators in this
      // activation share the bound, including calls waiting behind a held read.
      function step(method, value) {
        if (readableCalls >= maxQueuedRecords)
          return ReadPromise.reject(error('ERR_LSF_RESOURCE_EXHAUSTED', 'read'));
        return new ReadPromise((resolve, reject) => {
          ++readableCalls;
          requests.push({method, value, resolve, reject});
          if (requests.length === 1) advance();
        });
      }
      return {
        next: value => step('next', value),
        return: value => step('return', value),
        throw: cause => step('throw', cause),
        [Symbol.asyncIterator]() { return this; },
      };
    }
    #pumpReads() {
      if (this.#readBusy || !this.#connected || this.#eof || this.#destroyed) return;
      // Keep at most one completed window while paused. Even if resume has
      // already been requested, its queued delivery must precede another read.
      if (this.#buffered !== undefined) return;
      if (this.#decoder?.ended) { this.#finishReadEnd(); return; }
      if (!this.#flowing && !this.#readWaiters?.length && !(this.#ending && this.#finished)) return;
      this.#readBusy = true;
      let failed = false, cause;
      try { transport.read(this.#token, windowBytes, undefined, this.#onRead, this); }
      catch (value) { failed = true; cause = value; }
      if (failed) { this.#readBusy = false; this.destroy(error('EIO', 'read', cause, 0, this.#writeAttempted)); }
    }
    #onRead(record) {
      if (record.borrowFailed || record.logicalFailed) {
        this.#readBusy = false;
        if (!this.#destroyed) this.destroy(error('EIO', 'read',
          record.borrowFailed ? record.borrowFault : record.logicalFault, 0, this.#writeAttempted));
        return;
      }
      const chunk = record.value;
      if (chunk === undefined) {
        this.#readBusy = false;
        if (this.#destroyed) return;
        if (this.#decoder) {
          this.#decoder.ended = true;
          const final = this.#decoder.end();
          if (final) this.#deliverRead(final);
          if (this.#buffered !== undefined) return;
        }
        this.#finishReadEnd();
        return;
      }
      this.#chunk = chunk;
      if (this.#destroyed) {
        transport.disposeChunk(this.#token, chunk); this.#chunk = undefined; this.#readBusy = false; return;
      }
      let failed = false, cause;
      // The completed read tail plus copy plus sibling write stay within three.
      try { transport.chunkBytes(this.#token, chunk, this.#onCopy, this); }
      catch (value) { failed = true; cause = value; }
      if (failed) {
        try { transport.disposeChunk(this.#token, chunk); this.#chunk = undefined; }
        catch (value) { cause = value; }
        this.#readBusy = false; this.destroy(error('EIO', 'read', cause, 0, this.#writeAttempted));
      }
    }
    #onCopy(record) {
      let failed = record.borrowFailed || record.logicalFailed;
      let cause = record.borrowFailed ? record.borrowFault : record.logicalFault, copy;
      if (!failed) {
        try { copy = Buffer.from(record.value); } // Actual ACK, then owned copy.
        catch (value) { failed = true; cause = value; }
      }
      if (!record.borrowFailed) {
        try { transport.disposeChunk(this.#token, this.#chunk); this.#chunk = undefined; }
        catch (value) { failed = true; cause = value; }
      }
      this.#readBusy = false;
      if (failed) {
        if (!this.#destroyed) this.destroy(error('EIO', 'read', cause, 0, this.#writeAttempted));
        return;
      }
      if (this.#destroyed) return;
      if (copy.length === 0) { this.destroy(error('ERR_LSF_ZERO_READ', 'read')); return; }
      this.#bytesRead += copy.length;
      if (this.#timeout) this.#touch();
      if (this.#decoder) {
        copy = this.#decoder.write(copy);
        if (!copy.length) return;
      }
      this.#deliverRead(copy);
      // The completed transport tail starts the next read, even when a chunk
      // held only the prefix of a character and the original pull is pending.
    }
    #finishReadEnd() {
      if (this.#eof || this.#destroyed) return;
      this.#eof = true; this.#finishReads(undefined); this.#emit('end');
      if (!this.#halfOpen && !this.#ending && !this.#destroyed) this.end();
      this.#maybeClose();
    }
    #deliverRead(value) {
      const reader = this.#readWaiters?.shift();
      if (reader) {
        if (!this.#readWaiters.length) this.#readWaiters = undefined;
        reader.resolve(value);
      }
      if (this.#flowing || reader) this.#emit('data', value); else this.#buffered = value;
    }
    write(data, encoding, callback) {
      if (typeof encoding === 'function') { callback = encoding; encoding = undefined; }
      if (callback !== undefined && typeof callback !== 'function') throw error('ERR_INVALID_ARG_TYPE', 'write');
      if (queuedRecords >= maxQueuedRecords) throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'write');
      if (!this.#token || this.#destroyed || this.#ending) {
        const cause = error(this.#ending ? 'ERR_STREAM_WRITE_AFTER_END' : 'ERR_SOCKET_CLOSED', 'write');
        const notify = () => {
          if (callback) callback(cause);
          this.destroy(cause);
        };
        ++queuedRecords;
        this.#queuedUser(notify, [], true);
        return false;
      }
      const length = writeSize(data, encoding);
      if (queuedRecords >= maxQueuedRecords || length > maxQueuedBytes - queuedBytes)
        throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'write');
      // Both sockets share this reservation, including reentry during copying.
      ++queuedRecords; queuedBytes += length;
      let record;
      try {
        const bytes = copySocketWrite(data, encoding, length);
        if (socketWriteSize(bytes) !== length) throw error('ERR_LSF_WRITE_RECORD', 'write');
        if (this.#destroyed || this.#ending)
          throw error(this.#ending ? 'ERR_STREAM_WRITE_AFTER_END' : 'ERR_SOCKET_CLOSED', 'write');
        record = {bytes, callback, offset: 0, maximum: 0, needsReady: false, started: false};
      } catch (cause) {
        --queuedRecords; queuedBytes -= length;
        throw cause;
      }
      this.#queued += length;
      if (this.#endWriteGate) this.#endWriteGate.started = true;
      // A possibly inserted record stays charged through the original close.
      try { this.#writes.push(record); }
      catch (cause) { if (this.#token) transport.poison(this.#token, cause); throw cause; }
      const accepted = this.#queued < this.#highWaterMark;
      if (!accepted) this.#needDrain = true;
      this.#progress(); return accepted;
    }
    #removeWrite(item) {
      if (this.#writes[0] !== item) throw error('ERR_LSF_WRITE_RECORD', 'write');
      this.#writes.shift(); queuedBytes -= item.bytes.length; this.#queued -= item.bytes.length;
    }
    #finishWrite(item, failed, cause) {
      if (failed && !cause) {
        const native = cause;
        cause = error('EIO', 'write', native, item.offset, true); cause.cause = native;
      }
      this.#removeWrite(item);
      if (failed || item.bytes.length === 0) {
        if (item.callback) this.#queuedUser(item.callback, failed ? [cause] : [], true);
        else --queuedRecords;
      } else {
        --queuedRecords;
        // Node emits drain before the callback that emptied a backpressured
        // write buffer. The current native result and borrow ACK still own this
        // entire callback tail, including reentrant writes or destruction.
        if (this.#queued === 0 && this.#needDrain && !this.#ending && !(this.#corkDepth && this.#writes.length)) {
          // Empty writes already accepted behind this write have completed
          // too. Retain their callback jobs before a drain listener can destroy
          // the socket; they must not be flushed as failed pending writes.
          while (this.#writes.length && this.#writes[0].bytes.length === 0)
            this.#finishWrite(this.#writes[0], false);
          this.#needDrain = false; this.#emit('drain');
        }
        if (item.callback) this.#user(item.callback, []);
      }
      if (failed) this.destroy(cause);
    }
    cork() {
      if (this.#corkDepth === Number.MAX_SAFE_INTEGER) throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'cork');
      ++this.#corkDepth;
    }
    uncork() {
      if (this.#corkDepth && --this.#corkDepth === 0 && this.#writes.length) this.#progress();
    }
    #pumpWrites() {
      if (this.#writeBusy || !this.#connected || this.#destroyed) return;
      // A partial write retains its original native obligation across later corks.
      if (this.#corkDepth && !this.#ending && !this.#writes[0]?.started) return;
      // Only the finite queued zero-byte records can complete synchronously.
      // Their callbacks retain their record/tail until the existing job returns.
      while (this.#writes.length && this.#writes[0].bytes.length === 0) {
        this.#finishWrite(this.#writes[0], false);
        if (this.#destroyed) return;
      }
      if (!this.#writes.length && this.#needDrain) {
        // Ended streams do not emit a late drain for prior backpressure.
        this.#needDrain = false;
        if (!this.#ending) this.#emit('drain');
        if (this.#destroyed) return;
        // A drain listener may cork and enqueue more work in its own callback.
        if (this.#corkDepth && !this.#ending) return;
        while (this.#writes.length && this.#writes[0].bytes.length === 0)
          this.#finishWrite(this.#writes[0], false);
      }
      if (!this.#writes.length) {
        if (this.#ending && !this.#finished) {
          this.#writeBusy = true; let failed = false, cause;
          try { transport.shutdown(this.#token, this.#onShutdown, this); }
          catch (value) { failed = true; cause = value; }
          if (failed) { this.#writeBusy = false; this.destroy(error('EIO', 'shutdown', cause)); }
        }
        return;
      }
      const item = this.#writes[0]; item.started = true; this.#writeBusy = true;
      let failed = false, cause;
      try {
        if (item.needsReady) transport.ready(this.#token, this.#onReady, this);
        else {
          const portion = item.bytes.subarray(item.offset, Math.min(item.offset + windowBytes, item.bytes.length));
          item.maximum = portion.length; this.#writeAttempted = true;
          transport.write(this.#token, portion, undefined, this.#onWrite, this);
        }
      } catch (value) { failed = true; cause = value; }
      if (failed) { this.#writeBusy = false; this.#finishWrite(item, true, cause); }
    }
    #onWrite(record) {
      const item = this.#writes[0]; this.#writeBusy = false;
      if (!item) throw error('ERR_LSF_WRITE_RECORD', 'write');
      let failed = record.logicalFailed, cause;
      if (record.logicalFailed) {
        const native = record.logicalFault;
        if (native?.payload && (!Number.isInteger(native.payload.acceptedPrefixBytes) ||
            native.payload.acceptedPrefixBytes < 0 || native.payload.acceptedPrefixBytes > item.maximum)) {
          cause = error('ERR_LSF_INVALID_WRITE_ERROR', 'write', undefined, item.offset, true); cause.cause = native;
        } else {
          cause = error('EIO', 'write', native, item.offset, true);
          this.#bytesWritten += cause.acceptedPrefixBytes - item.offset;
        }
      } else if (!record.borrowFailed) {
        const count = record.value;
        if (!Number.isInteger(count) || count < 0 || count > item.maximum) {
          failed = true; cause = error('ERR_LSF_INVALID_WRITE_COUNT', 'write', undefined, item.offset, true);
        } else if (count === 0) item.needsReady = true;
        else { item.offset += count; this.#bytesWritten += count; this.#touch(); }
      }
      if (record.borrowFailed) {
        // Explicit failure survives even reject(undefined). finishWrite wraps
        // only falsey values; nonfalsey native ACK fault identity stays original.
        failed = true; cause = record.borrowFault;
      }
      if (this.#destroyed) return; // Destroy owns pending callback completion.
      if (failed) { this.#finishWrite(item, true, cause); return; }
      if (item.offset === item.bytes.length) this.#finishWrite(item, false);
    }
    #onReady(record) {
      this.#writeBusy = false;
      if (this.#destroyed) return;
      const item = this.#writes[0];
      if (!item) throw error('ERR_LSF_WRITE_RECORD', 'write');
      if (record.borrowFailed || record.logicalFailed) {
        this.#finishWrite(item, true, record.borrowFailed ? record.borrowFault : record.logicalFault); return;
      }
      if (!record.value || record.value.writable !== true) {
        this.#finishWrite(item, true, error('ERR_LSF_NOT_WRITABLE', 'write')); return;
      }
      item.needsReady = false;
    }
    #onShutdown(record) {
      this.#writeBusy = false;
      if (record.borrowFailed || record.logicalFailed) {
        if (!this.#destroyed) this.destroy(error('EIO', 'shutdown',
          record.borrowFailed ? record.borrowFault : record.logicalFault));
        return;
      }
      if (this.#destroyed) return;
      this.#finished = true; this.#deliverEndCallbacks(null);
      this.#emit('finish'); this.#maybeClose();
    }
    #endBeforeConnect(callback) {
      // The pending finish and every callback use the same per-activation record
      // allowance as queued writes. An unconnected end never reserves a stream.
      const cost = Number(!this.#localEnd) + Number(Boolean(callback));
      if (queuedRecords + cost > maxQueuedRecords) throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'end');
      if (this.#localEnd) {
        if (callback) { ++queuedRecords; this.#localEnd.push(callback); }
        return this;
      }
      const callbacks = callback ? [callback] : [];
      queuedRecords += cost; this.#localEnd = callbacks;
      this.#corkDepth = 0; this.#ending = true;
      this.#queuedUser(() => {
        if (this.#localEnd === callbacks) this.#finished = true;
        for (const fn of callbacks) { this.#user(fn, [null]); --queuedRecords; }
        callbacks.length = 0;
        this.#emit('finish');
      }, [], true);
      return this;
    }
    end(data, encoding, callback) {
      if (typeof data === 'function') { callback = data; data = undefined; encoding = undefined; }
      else if (typeof encoding === 'function') { callback = encoding; encoding = undefined; }
      if (data === null) data = undefined;
      if (callback !== undefined && typeof callback !== 'function') throw error('ERR_INVALID_ARG_VALUE', 'listener');
      if (this.#destroyed) throw error('ERR_SOCKET_CLOSED', 'end');
      if (!this.#token && this.#localWriteFailed) {
        if (callback) this.#retainEndCallback(callback, false);
        return this;
      }
      if (!this.#token && data === undefined && !this.#finished) return this.#endBeforeConnect(callback);
      if (!this.#token && data !== undefined && !this.#ending) {
        writeSize(data, encoding);
        this.write(data, encoding, cause => {
          this.destroy(cause);
          if (callback) this.#user(callback, [cause]);
          this.#deliverEndCallbacks(cause);
        });
        this.#localWriteFailed = true;
        return this;
      }
      if (this.#ending && data !== undefined) {
        const failure = this.#invalidEndError ?? error('ERR_STREAM_WRITE_AFTER_END', 'write');
        if (callback) this.#retainEndCallback(callback, true);
        this.#invalidEndError = failure;
        if (!this.#invalidEndQueued) {
          const fail = () => this.destroy(this.#invalidEndError), args = [];
          this.#invalidEndQueued = true;
          // Keep the original socket alive until this error job returns.
          // There is no network write or replay for an already-ended socket.
          this.#queuedUser(fail, args);
          this.#invalidEndAdmitted = true;
        }
        return this;
      }
      if (this.#finished && data === undefined) {
        if (callback) {
          if (queuedRecords >= maxQueuedRecords) throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'end');
          const failure = error('ERR_STREAM_ALREADY_FINISHED', 'end'), args = [failure];
          const notify = value => {
            Reflect.apply(callback, undefined, [value]);
            --queuedRecords;
          };
          ++queuedRecords;
          this.#queuedUser(notify, args);
        }
        return this;
      }
      // A data-bearing end needs one record for the write as well as its
      // callback; refuse before publishing either when only one slot remains.
      if (callback && data !== undefined && queuedRecords >= maxQueuedRecords - 1)
        throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'end');
      if (callback && data !== undefined) {
        const writer = this.write, gate = {started: false};
        const record = this.#retainEndCallback(callback, false);
        let held = false, failed = false, failure;
        try {
          // Keep existing work from progressing until the new end callback is
          // either accepted or a definite pre-write refusal is rolled back.
          transport.enterTail(this.#token); held = true;
          const previous = this.#endWriteGate; this.#endWriteGate = gate;
          try { Reflect.apply(writer, this, [data, encoding]); }
          finally { this.#endWriteGate = previous; }
          this.#corkDepth = 0; this.#ending = true; transport.acceptTerminal(this.#token);
        } catch (cause) {
          failed = true; failure = cause;
          if (!held || !gate.started && (writer === originalSocketWrite || typeof writer !== 'function')) {
            // The built-in write failed before it began publishing a record.
            // Only this exact callback's reservation can be rolled back.
            let rolledBack = false;
            try { rolledBack = this.#rollbackEndCallback(record); }
            catch { /* A partial rollback cannot certify release. */ }
            if (!rolledBack) {
              try { transport.poison(this.#token, cause); } catch { /* Preserve the original failure. */ }
            }
          } else {
            // An overridden writer or a started insertion cannot prove that no
            // write was accepted. Retain the callback and its original owner.
            try { transport.poison(this.#token, cause); } catch { /* Preserve the original failure. */ }
          }
        } finally {
          if (held) {
            try { transport.leaveTail(this.#token); }
            catch (cause) {
              if (!failed) { failed = true; failure = cause; }
              else { try { transport.poison(this.#token, cause); } catch { /* Preserve the original failure. */ } }
            }
          }
        }
        if (failed) throw failure;
        return this;
      }
      if (callback) this.#retainEndCallback(callback, false);
      if (data !== undefined) this.write(data, encoding);
      this.#corkDepth = 0; this.#ending = true; transport.acceptTerminal(this.#token); this.#progress(); return this;
    }
    #maybeClose() {
      // An admitted write-after-end error already owns the next terminal turn;
      // EOF must not turn it into a successful close before that job runs.
      if (this.#eof && this.#finished && !this.#destroyed && !this.#invalidEndQueued) this.destroy();
    }
    #afterTail() { this.#progress(true); }
    #progress(afterTail = false) {
      if (this.#progressing || this.#notificationDone ||
          !afterTail && this.#token && !transport.canProgress(this.#token)) return;
      this.#progressing = true;
      try {
        if (this.#destroyed) {
          if (this.#stopReady && !this.#closeStarted && !this.#cleanupFault) {
            this.#closeStarted = true; let failed = false, cause;
            try { transport.close(this.#token, this.#onClose, this); }
            catch (value) { failed = true; cause = value; }
            if (failed) this.#cleanupFailure(cause);
          }
          if (this.#nativeClosed || this.#cleanupFault) this.#notifyClose();
          return;
        }
        if (!this.#writeBusy && (this.#writes.length || this.#needDrain || this.#ending && !this.#finished))
          this.#pumpWrites();
        if (!this.#readBusy) this.#pumpReads();
      } finally { this.#progressing = false; }
    }
    #flushWrites() {
      const pending = this.#writes.splice(0);
      for (const item of pending) {
        queuedBytes -= item.bytes.length; this.#queued -= item.bytes.length;
        if (item.callback) this.#queuedUser(item.callback,
          [this.#error || error('ERR_STREAM_DESTROYED', 'write')], true);
        else --queuedRecords;
      }
      this.#buffered = undefined;
    }
    #cleanupFailure(cause) {
      this.#cleanupFault ??= error('ERR_LSF_CLEANUP_FAILED', 'close', cause, 0, this.#writeAttempted);
      this.#error ||= this.#cleanupFault;
    }
    #onStopped(result) {
      if (result.failed) this.#cleanupFailure(result.fault);
      else this.#stopReady = true;
      this.#flushWrites();
      this.#queueFailedEndCallbacks();
      // Its queued callbacks/tails precede consuming close. The transport's
      // fixed after-tail hook resumes, without a worker Promise or queued pump.
    }
    #onClose(record) {
      if (record.borrowFailed || record.logicalFailed) this.#cleanupFailure(
        record.borrowFailed ? record.borrowFault : record.logicalFault);
      else { this.#nativeClosed = true; this.#closed = true; }
    }
    #observeReadErrors() {
      if (!this.#observesReadErrors) {
        this.#add('error', observedReadError, false);
        this.#observesReadErrors = true;
      }
    }
    // A public close event can precede the transport's final notification tail.
    // Wait for that tail before resolving asynchronous disposal.
    #disposalResult(expected) {
      if (this.#cleanupFault) return this.#cleanupFault;
      if (this.#error !== undefined) return this.#error === expected ? undefined : this.#error;
      if (!this.#eof || !this.#finished) return error('ERR_STREAM_PREMATURE_CLOSE', 'close');
    }
    #settleDisposals(failed, cause) {
      const waiters = this.#disposals;
      if (!waiters) return;
      this.#disposals = undefined;
      for (const waiter of waiters) {
        --readableCalls;
        const outcome = failed ? cause : this.#disposalResult(waiter.expected);
        if (failed || outcome !== undefined) waiter.reject(outcome);
        else waiter.resolve();
      }
    }
    [Symbol.asyncDispose]() {
      if (this.#notificationDone) {
        const failure = this.#disposalResult(undefined);
        return failure === undefined ? ReadPromise.resolve() : ReadPromise.reject(failure);
      }
      if (readableCalls >= maxQueuedRecords) return ReadPromise.reject(error('ERR_LSF_RESOURCE_EXHAUSTED', 'close'));
      return new ReadPromise((resolve, reject) => {
        this.#observeReadErrors();
        const expected = !this.#destroyed && !this.#eof ? abortRead() : undefined;
        (this.#disposals ??= []).push({resolve, reject, expected});
        ++readableCalls;
        try {
          if (!this.#destroyed) this.destroy(expected);
        } catch (cause) {
          this.#settleDisposals(true, cause);
        }
      });
    }
    #notifyClose() {
      if (this.#notificationQueued) return;
      this.#notificationQueued = true;
      queue(() => {
        // A stop throw may arrive after this job was queued. It cannot certify
        // that earlier cleanup actually completed; retain the notification.
        if (this.#stopUncertain) return;
        let failed = false, failure;
        try {
          if (this.#readWaiters) {
            this.#finishReads(this.#error ?? (this.#eof ? undefined : error('ERR_STREAM_PREMATURE_CLOSE', 'read')));
          }
          if (this.#error) this.#emit('error', this.#error);
          this.#deliverInvalidEndCallbacks();
          this.#emit('close', this.#error !== undefined);
        } catch (cause) {
          failed = true; failure = cause;
          if (this.#token) transport.poison(this.#token, cause);
          throw cause;
        } finally {
          try {
            if (this.#token) transport.finishNotification(this.#token);
            this.#notificationDone = true;
          } catch (cause) {
            this.#settleDisposals(true, cause);
            throw cause;
          }
          this.#settleDisposals(failed, failure);
        }
      });
    }
    destroySoon() {
      if (this.writable) this.end();
      if (this.writableFinished) this.destroy();
      else this.once('finish', this.destroy);
    }
    destroy(cause) {
      if (this.#destroyed) return this;
      this.#destroyed = true; this.#connected = false; this.#connecting = false;
      this.#error = this.#invalidEndAdmitted ? this.#invalidEndError : cause;
      if (this.#timer !== undefined) {
        const previous = this.#timer; this.#timer = undefined; clearTimer(previous);
      }
      if (!this.#token) { this.#closed = true; this.#notifyClose(); return this; }
      transport.acceptTerminal(this.#token);
      transport.holdNotification(this.#token);
      let failed = false, failure;
      try { transport.stop(this.#token, this.#onStopped, this); }
      catch (value) { failed = true; failure = value; }
      if (failed) {
        // A synchronous throw does not prove whether stop or cancellation was
        // accepted. Keep every original write and callback owned; do not report
        // close or retry cleanup on the strength of an uncertain observation.
        // The existing root check exposes this exact fault and keeps the slot.
        this.#stopUncertain = true;
        try { transport.poison(this.#token, failure); }
        catch { throw failure; }
      }
      return this;
    }
    get connecting() { return this.#connecting; }
    get pending() { return !this.#connected; }
    get destroyed() { return this.#destroyed; }
    get closed() { return this.#destroyed; }
    get readable() { return !this.#destroyed && !this.#eof; }
    get writable() { return !this.#destroyed && !this.#ending && !this.#localWriteFailed; }
    get readableEnded() { return this.#eof; }
    get readableFlowing() { return this.#flowing; }
    get readableLength() { return this.#buffered?.length ?? 0; }
    get writableEnded() { return this.#ending; }
    get writableFinished() { return this.#finished; }
    get writableLength() { return this.#queued; }
    get writableCorked() { return this.#corkDepth; }
    get writableNeedDrain() { return this.#needDrain && !this.#destroyed && !this.#ending; }
    get writableHighWaterMark() { return this.#highWaterMark; }
    get bytesRead() { return this.#bytesRead; }
    get bytesWritten() { return this.#bytesWritten; }
    get timeout() { return this.#timeout; }
    get remotePort() { return this.#connected ? this.#remotePort : undefined; }
    get readyState() { return this.#connecting ? 'opening' : this.readable ?
      (this.writable ? 'open' : 'readOnly') : (this.writable ? 'writeOnly' : 'closed'); }
    address() { throw unsupported('address'); }
    // The stream contract has no TCP tuning operations. Leave these methods
    // absent so clients testing for optional socket features can detect that.
    ref() { throw unsupported('ref'); }
    unref() { throw unsupported('unref'); }
    #resumePipe() {
      if (this.#destroyed || this.#eof || this.#pipes.some(route => route.blocked)) return;
      if (this.#buffered !== undefined) {
        this.resume();
      } else {
        // With no buffered chunk, starting the next native read cannot call a
        // data listener inline. Avoid an empty guest job on each writable drain.
        this.#flowing = true;
        this.#progress();
      }
    }
    pipe(destination, options = {}) {
      object(options, ['end']);
      if (options.end !== undefined && typeof options.end !== 'boolean')
        throw error('ERR_INVALID_ARG_VALUE', 'pipe');
      for (const name of ['write', 'end', 'on', 'prependListener', 'removeListener', 'emit', 'listenerCount']) {
        if (typeof destination?.[name] !== 'function') throw error('ERR_INVALID_ARG_TYPE', 'pipe');
      }
      // A third-party writable can retain callbacks after removing its event
      // listeners. Bound all accepted registrations in the original activation.
      if (pipeRegistrations >= maxQueuedRecords) throw error('ERR_LSF_RESOURCE_EXHAUSTED', 'pipe');
      ++pipeRegistrations;
      const endDestination = options.end !== false;
      const route = {destination, active: true, blocked: false, observesDrain: false};
      const onDrain = () => {
        if (!route.active || !route.blocked) return;
        route.blocked = false;
        this.#resumePipe();
      };
      const waitForDrain = () => {
        if (!route.active) return;
        route.blocked = true;
        this.pause();
        if (!route.observesDrain) {
          route.observesDrain = true;
          destination.on('drain', onDrain);
        }
      };
      const onData = chunk => {
        if (route.active && destination.write(chunk) === false) waitForDrain();
      };
      const onEnd = () => {
        if (!route.active) return;
        if (endDestination) destination.end();
        else detach();
      };
      const onError = cause => {
        if (!route.active) return;
        detach();
        // Leave the original event dispatch to invoke its other listeners.
        // An unhandled destination error keeps its original identity.
        if (destination.listenerCount('error') === 0) throw cause;
      };
      const detach = () => this.#detachPipe(route, true);
      route.cleanup = () => {
        this.removeListener('data', onData);
        this.removeListener('end', onEnd);
        destination.removeListener('error', onError);
        destination.removeListener('close', detach);
        destination.removeListener('finish', detach);
        if (route.observesDrain) destination.removeListener('drain', onDrain);
      };
      (this.#pipes ??= []).push(route);
      try {
        destination.prependListener('error', onError);
        destination.on('close', detach);
        destination.on('finish', detach);
        if (this.#eof) this.#queuedUser(onEnd, []);
        else this.once('end', onEnd);
        this.#add('data', onData, false, false, false);
        destination.emit('pipe', this);
        if (route.active && destination.writableNeedDrain === true) waitForDrain();
        else if (route.active && !this.#flowing) this.#resumePipe();
      } catch (cause) {
        this.#detachPipe(route, false);
        throw cause;
      }
      return destination;
    }
    #detachPipe(route, notify) {
      if (!route.active) return;
      route.active = false;
      this.#pipes.splice(this.#pipes.indexOf(route), 1);
      const remaining = this.#pipes.length;
      if (!remaining) { this.#pipes = undefined; this.pause(); }
      route.cleanup();
      if (notify) route.destination.emit('unpipe', this, {hasUnpiped: true});
      if (remaining && route.blocked && this.#pipes?.length) this.#resumePipe();
    }
    unpipe(destination) {
      const routes = this.#pipes;
      if (!routes) return this;
      if (destination === undefined) {
        // A listener can install another pipe while processing unpipe.
        for (const route of routes.slice()) this.#detachPipe(route, true);
      } else {
        const route = routes.find(candidate => candidate.destination === destination);
        if (route) this.#detachPipe(route, true);
      }
      return this;
    }
  }
  const originalSocketWrite = Socket.prototype.write;
  return Object.freeze({Socket, createConnection, connect: createConnection, isIP, isIPv4, isIPv6,
    createServer() { throw unsupported('createServer'); }});
}
