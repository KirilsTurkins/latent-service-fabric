import { Duplex } from 'node:stream';
import { Buffer } from 'node:buffer';
import { Socket } from 'node:net';
import * as engine from 'lsf:guest-tls/client@0.1.0';

const empty = new Uint8Array(0);
const windowBytes = 16384;
const dispose = Symbol.dispose || Symbol.for('dispose');
const allowed = new Set(['host', 'port', 'socket', 'servername', 'minVersion', 'maxVersion', 'rejectUnauthorized', 'allowHalfOpen']);
const names = new Map([
  [0x1301, 'TLS_AES_128_GCM_SHA256'], [0x1302, 'TLS_AES_256_GCM_SHA384'],
  [0xc02b, 'ECDHE-ECDSA-AES128-GCM-SHA256'], [0xc02c, 'ECDHE-ECDSA-AES256-GCM-SHA384'],
  [0xc02f, 'ECDHE-RSA-AES128-GCM-SHA256'], [0xc030, 'ECDHE-RSA-AES256-GCM-SHA384'],
]);

function failure(code, cause) {
  const err = new Error(code, {cause});
  err.code = code;
  return err;
}

function settings(options) {
  if (!options || typeof options !== 'object') throw new TypeError('TLS connection options required');
  for (const key of Object.keys(options)) {
    if (!allowed.has(key)) throw failure('ERR_TLS_UNSUPPORTED_OPTION', key);
  }
  if (options.rejectUnauthorized !== undefined && options.rejectUnauthorized !== true)
    throw failure('ERR_TLS_CERT_VERIFICATION_REQUIRED');
  const peer = options.servername ?? options.host ?? (options.socket ? undefined : 'localhost');
  if (typeof peer !== 'string' || !peer.length || peer.length > 253 || /[^\x21-\x7e]/.test(peer))
    throw new TypeError('TLS peer name required');
  const low = options.minVersion ?? 'TLSv1.2', high = options.maxVersion ?? 'TLSv1.3';
  const ranges = {'TLSv1.2/TLSv1.2': 'tls12', 'TLSv1.3/TLSv1.3': 'tls13', 'TLSv1.2/TLSv1.3': 'tls12-or-tls13'};
  const versions = ranges[low + '/' + high];
  if (!versions) throw failure('ERR_TLS_INVALID_PROTOCOL_VERSION');
  return {peer, versions};
}

export class TLSSocket extends Duplex {
  #wire; #session; #versions; #peer; #attached = false; #pumping = false; #sending = false;
  #secure = false; #eof = false; #peerClosed = false; #demand = true; #cipher = empty;
  #writeRecord; #finish; #destroyDone; #version = null; #suite = 0;
  constructor(socket, options = {}) {
    const {peer, versions} = settings(options);
    if (!(socket instanceof Socket)) throw new TypeError('The TLS client requires a TCP Socket');
    super({allowHalfOpen: options.allowHalfOpen === true, readableHighWaterMark: windowBytes,
           writableHighWaterMark: windowBytes, autoDestroy: true});
    this.#wire = socket; this.#peer = peer; this.#versions = versions;
    this.encrypted = true; this.authorized = false; this.authorizationError = null;
    this.servername = peer;
    socket.on('error', error => this.destroy(error));
    socket.once('close', () => {
      if (this.#destroyDone) { const done = this.#destroyDone; this.#destroyDone = undefined; done(); }
      else if (!this.destroyed && !this.#peerClosed) this.destroy(failure('ERR_TLS_PREMATURE_CLOSE'));
    });
    socket.once('end', () => { this.#eof = true; this.#pump(); });
    socket.on('timeout', () => this.emit('timeout'));
    if (socket.connecting || !socket.remotePort) socket.once('connect', () => this.#attach());
    else queueMicrotask(() => this.#attach());
  }
  #attach() {
    if (this.destroyed || this.#attached) return;
    if (typeof __lsfSnapshotActive !== 'undefined' && __lsfSnapshotActive)
      throw failure('ERR_LSF_SNAPSHOT_IO');
    try { this.#session = engine.open(this.#peer, this.#versions); }
    catch (cause) { this.destroy(failure('ERR_TLS_HANDSHAKE_FAILED', cause)); return; }
    this.#attached = true;
    this.#wire.on('data', data => {
      if (this.destroyed) return;
      this.#wire.pause();
      if (!(data instanceof Uint8Array) || this.#cipher.length + data.length > 2 * windowBytes) {
        this.destroy(failure('ERR_TLS_RECORD_CAPACITY')); return;
      }
      this.#cipher = this.#cipher.length ? Buffer.concat([this.#cipher, data]) : data;
      this.#pump();
    });
    this.#pump();
  }
  getProtocol() { return this.#version; }
  getCipher() {
    const name = names.get(this.#suite);
    if (!name) return null;
    const standardName = name.startsWith('TLS_') ? name : 'TLS_' +
      name.replace(/-AES(128|256)-/, '_WITH_AES_$1_').replaceAll('-', '_');
    return {name, standardName, version: this.#version};
  }
  setTimeout(milliseconds, listener) {
    if (listener) this.once('timeout', listener);
    this.#wire.setTimeout(milliseconds);
    return this;
  }
  _read() { this.#demand = true; this.#pump(); }
  _write(bytes, encoding, callback) {
    if (!bytes.length) { callback(); return; }
    this.#writeRecord = {bytes, offset: 0, queued: 0, callback};
    this.#pump();
  }
  _final(callback) { this.#finish = callback; this.#pump(); }
  _destroy(error, callback) {
    if (this.#session) {
      try { this.#session[dispose](); }
      catch (cause) { error ??= failure('ERR_TLS_RESOURCE_RELEASE', cause); }
      this.#session = undefined;
    }
    this.#cipher = empty;
    const pending = this.#writeRecord, finish = this.#finish;
    this.#writeRecord = this.#finish = undefined;
    if (pending) pending.callback(error || failure('ERR_STREAM_DESTROYED'));
    if (finish) finish(error || failure('ERR_STREAM_DESTROYED'));
    if (this.#wire.closed) { callback(error); return; }
    this.#destroyDone = () => callback(error);
    this.#wire.destroy();
  }
  #apply(action, result) {
    if (result.status === 'need-input') {
      if (!this.#cipher.length && !this.#eof) { this.#wire.resume(); return false; }
      return true;
    }
    if (result.status === 'need-output') return true;
    if (result.status === 'peer-closed') {
      this.#peerClosed = true; this.push(null); return true;
    }
    if (action === 'handshake') {
      this.#version = engine.protocolVersion(this.#session);
      this.#suite = engine.cipherSuite(this.#session);
      this.#secure = this.authorized = true;
      this.emit('secureConnect');
    } else if (action === 'read') {
      if (!result.plaintext.length) { this.destroy(failure('ERR_TLS_EMPTY_READ')); return false; }
      this.#demand = this.push(Buffer.from(result.plaintext));
    } else if (action === 'write') {
      const item = this.#writeRecord;
      if (!result.transferred || result.transferred > item.queued) {
        this.destroy(failure('ERR_TLS_INVALID_WRITE_COUNT')); return false;
      }
      item.offset += result.transferred; item.queued = 0;
      if (item.offset === item.bytes.length) { this.#writeRecord = undefined; item.callback(); }
    } else {
      const done = this.#finish; this.#finish = undefined; this.#wire.end(done);
    }
    return true;
  }
  #pump() {
    if (!this.#attached || this.#pumping || this.#sending || this.destroyed) return;
    this.#pumping = true;
    try {
      while (!this.destroyed) {
        const action = !this.#secure ? 'handshake' : this.#writeRecord ? 'write' :
          this.#finish ? 'close' : this.#demand && !this.#peerClosed ? 'read' : undefined;
        if (!action) return;
        let result;
        try {
          if (action === 'write' && !this.#writeRecord.queued) {
            const item = this.#writeRecord;
            const chunk = item.bytes.subarray(item.offset, item.offset + windowBytes);
            engine.queueWrite(this.#session, chunk); item.queued = chunk.length;
          }
          result = engine.advance(this.#session, action, this.#cipher.subarray(0, windowBytes),
                                  this.#eof && this.#cipher.length <= windowBytes, action === 'read' ? windowBytes : 0);
        } catch (cause) {
          const code = action === 'handshake' ? 'ERR_TLS_HANDSHAKE_FAILED' : 'ERR_TLS_RECORD_ERROR';
          if (action === 'handshake') this.authorizationError = code;
          this.destroy(failure(code, cause)); return;
        }
        this.#cipher = result.consumed === this.#cipher.length ? empty : this.#cipher.subarray(result.consumed);
        if (result.encrypted.length) {
          this.#sending = true;
          try {
            // Generated canonical lists may come from the binding realm.
            // Transfer one bounded application-realm Buffer to node:net.
            this.#wire.write(Buffer.from(result.encrypted), error => {
              this.#sending = false;
              if (this.destroyed) return;
              if (error) { this.destroy(error); return; }
              if (this.#apply(action, result)) this.#pump();
            });
          } catch (error) {
            this.#sending = false;
            this.destroy(error);
          }
          return;
        }
        if (!this.#apply(action, result)) return;
      }
    } finally { this.#pumping = false; }
  }
}

export function connect(...args) {
  const listener = typeof args.at(-1) === 'function' ? args.pop() : undefined;
  let options;
  if (typeof args[0] === 'object') options = {...args.shift()};
  else {
    const port = args.shift(), host = typeof args[0] === 'string' ? args.shift() : undefined;
    options = {...(args.shift() ?? {}), port, ...(host === undefined ? {} : {host})};
  }
  if (args.length) throw new TypeError('Invalid TLS connect arguments');
  settings(options);
  const own = options.socket === undefined;
  const wire = own ? new Socket({allowHalfOpen: true}) : options.socket;
  const socket = new TLSSocket(wire, options);
  if (listener) socket.once('secureConnect', listener);
  if (own) {
    try { wire.connect({host: options.host ?? 'localhost', port: options.port}); }
    catch (error) { socket.destroy(); throw error; }
  }
  return socket;
}
export default {connect, TLSSocket};
