import {Buffer} from 'node:buffer';
import {Readable} from 'node:stream';
import table from 'lsf-internal:packaged-files';

const descriptorLimit = 32;
let paths, directories, descriptors, nextDescriptor = 3;

function failure(code, syscall, path) {
  const err = new Error(code + ': ' + syscall + (path === undefined ? '' : ' ' + path));
  err.code = code;
  err.syscall = syscall;
  if (typeof path === 'string') err.path = path;
  return err;
}

function integer(value, minimum, maximum, option) {
  if (!Number.isSafeInteger(value) || value < minimum || value > maximum)
    throw failure('ERR_OUT_OF_RANGE', option);
  return value;
}

function active() {
  if (typeof __lsfSnapshotActive !== 'undefined' && __lsfSnapshotActive)
    throw failure('ERR_LSF_SNAPSHOT_IO', 'open');
}

function names() {
  if (paths) return;
  const files = new Map(), dirs = new Set(['']);
  for (const [path, object, size] of table.files) {
    files.set(path, {encoded: table.objects[object], size});
    for (let at = path.indexOf('/'); at >= 0; at = path.indexOf('/', at + 1)) dirs.add(path.slice(0, at));
  }
  paths = files;
  directories = dirs;
}

function logical(path, syscall) {
  if (Buffer.isBuffer(path)) path = path.toString('utf8');
  if (typeof path !== 'string' || path.includes('\0')) throw failure('ERR_INVALID_ARG_VALUE', syscall);
  if (!path) throw failure('ENOENT', syscall, path);
  if (path.length > 4096) throw failure('ENAMETOOLONG', syscall);
  if (path.startsWith('/') && path !== '/resources' && !path.startsWith('/resources/'))
    throw failure('EACCES', syscall, path);
  const input = path === '/resources' ? '' : path.startsWith('/resources/') ? path.slice(11) : path;
  const parts = [];
  for (const part of input.split('/')) {
    if (!part || part === '.') continue;
    if (part === '..') {
      if (!parts.length) throw failure('EACCES', syscall, path);
      parts.pop();
    } else parts.push(part);
  }
  return parts.join('/');
}

function lookup(path, syscall) {
  names();
  const key = logical(path, syscall);
  if (directories.has(key)) throw failure('EISDIR', syscall, path);
  const entry = paths.get(key);
  if (!entry) throw failure('ENOENT', syscall, path);
  if (typeof path === 'string' && path.endsWith('/')) throw failure('ENOTDIR', syscall, path);
  return entry;
}

function flags(value, syscall, path) {
  if (value === undefined || value === null || value === 'r' || value === 'rs' || value === 'sr' || value === 0) return;
  if ((typeof value === 'string' && /^(?:r[s]?\+|sr\+|[wa][xs]?\+?|[x][wa]\+?)$/.test(value)) ||
      (Number.isInteger(value) && (value & (1 | 2 | 64 | 512 | 1024)))) throw failure('EROFS', syscall, path);
  throw failure('ERR_INVALID_ARG_VALUE', syscall);
}

export function openSync(path, mode = 'r') {
  active();
  flags(mode, 'open', path);
  const entry = lookup(path, 'open');
  if (descriptors?.size >= descriptorLimit || nextDescriptor > 0x7fffffff) throw failure('EMFILE', 'open', path);
  descriptors ??= new Map();
  const fd = nextDescriptor++;
  descriptors.set(fd, {entry, position: 0});
  return fd;
}

function opened(fd, syscall) {
  integer(fd, 0, 0x7fffffff, 'fd');
  const row = descriptors?.get(fd);
  if (!row) throw failure('EBADF', syscall);
  return row;
}

export function closeSync(fd) {
  opened(fd, 'close');
  descriptors.delete(fd);
}

function bytes(entry, from, length) {
  // Decode only the base64 quartets that intersect the requested range.
  const start = Math.min(from, entry.size), end = start + Math.min(length, entry.size - start);
  if (end === start) return Buffer.alloc(0);
  const offset = start % 3;
  const raw = Buffer.from(entry.encoded.slice(4 * Math.floor(start / 3), 4 * Math.ceil(end / 3)), 'base64');
  return raw.subarray(offset, offset + end - start);
}

export function readSync(fd, target, offset = 0, length = undefined, position = null) {
  const row = opened(fd, 'read');
  if (!ArrayBuffer.isView(target)) throw failure('ERR_INVALID_ARG_TYPE', 'buffer');
  if (offset && typeof offset === 'object') {
    ({offset = 0, length, position = null} = offset);
  }
  const view = new Uint8Array(target.buffer, target.byteOffset, target.byteLength);
  integer(offset, 0, view.length, 'offset');
  const count = integer(length ?? view.length - offset, 0, view.length - offset, 'length');
  const implicit = position === null || position === -1;
  const start = implicit ? row.position : integer(position, 0, Number.MAX_SAFE_INTEGER, 'position');
  const chunk = bytes(row.entry, start, count);
  view.set(chunk, offset);
  if (implicit) row.position += chunk.length;
  return chunk.length;
}

function readOptions(options) {
  if (options == null) return {};
  if (typeof options === 'string') return {encoding: options};
  if (typeof options !== 'object') throw failure('ERR_INVALID_ARG_TYPE', 'options');
  return options;
}

export function readFileSync(file, options) {
  const {encoding, flag, signal} = readOptions(options);
  if (signal?.aborted) throw Object.assign(new Error('The operation was aborted', {cause: signal.reason}), {code: 'ABORT_ERR', name: 'AbortError'});
  if (encoding != null && !Buffer.isEncoding(encoding)) throw failure('ERR_INVALID_ARG_VALUE', 'encoding');
  flags(flag, 'open', file);
  const row = typeof file === 'number' ? opened(file, 'read') : undefined;
  const entry = row ? row.entry : lookup(file, 'open');
  const result = bytes(entry, row?.position ?? 0, entry.size);
  if (row) row.position += result.length;
  return encoding == null ? result : result.toString(encoding);
}

function deferred(callback, operation) {
  if (typeof callback !== 'function') throw failure('ERR_INVALID_ARG_TYPE', 'callback');
  active();
  setTimeout(() => {
    let result;
    try { result = operation(); } catch (error) { callback(error); return; }
    callback(null, ...result);
  }, 0);
}

export function readFile(file, options, callback) {
  if (typeof options === 'function') { callback = options; options = undefined; }
  deferred(callback, () => [readFileSync(file, options)]);
}

export function open(path, mode, permissions, callback) {
  if (typeof permissions === 'function') callback = permissions;
  deferred(callback, () => [openSync(path, mode)]);
}

export function close(fd, callback) { deferred(callback, () => { closeSync(fd); return []; }); }
export function read(fd, target, offset, length, position, callback) {
  deferred(callback, () => [readSync(fd, target, offset, length, position), target]);
}

export class ReadStream extends Readable {
  #fd = null;
  #options;
  #position;
  #end;
  #read = 0;
  constructor(path, settings) {
    const options = readOptions(settings);
    for (const key of Object.keys(options)) {
      if (!['fd','flags','start','end','highWaterMark','autoClose','emitClose','encoding','signal','mode'].includes(key))
        throw failure('ERR_LSF_UNSUPPORTED_FS_OPTION', key);
    }
    const highWaterMark = integer(options.highWaterMark ?? 16384, 1, 65536, 'highWaterMark');
    const start = options.start === undefined ? undefined : integer(options.start, 0, Number.MAX_SAFE_INTEGER, 'start');
    const end = options.end === undefined || options.end === Infinity ? Infinity :
      integer(options.end, start ?? 0, Number.MAX_SAFE_INTEGER, 'end');
    if (options.fd != null) integer(options.fd, 0, 0x7fffffff, 'fd');
    else logical(path, 'open');
    active();
    super({highWaterMark, encoding: options.encoding, autoDestroy: options.autoClose !== false,
           emitClose: options.emitClose !== false, signal: options.signal});
    this.#options = options;
    this.#position = start;
    this.#end = end;
    this.path = options.fd == null ? path : undefined;
    this.#fd = options.fd ?? null;
  }
  get fd() { return this.#fd; }
  get pending() { return this.#fd === null; }
  get bytesRead() { return this.#read; }
  _construct(done) {
    if (this.#fd !== null) { done(); return; }
    try { this.#fd = openSync(this.path, this.#options.flags); }
    catch (error) { done(error); return; }
    done();
    this.emit('open', this.#fd);
    this.emit('ready');
  }
  _read(size) {
    // Defer like an asynchronous file read. The consumer may take the current
    // buffered chunk after requesting the next fill.
    queueMicrotask(() => { if (!this.destroyed) this.#deliver(size); });
  }
  #deliver(size) {
    let chunk;
    try {
      const row = opened(this.#fd, 'read');
      const from = this.#position ?? row.position;
      const length = Math.max(0, Math.min(size, 65536 - this.readableLength, this.#end - (this.#position ?? this.#read) + 1));
      if (!length && from < row.entry.size && (this.#position ?? this.#read) <= this.#end)
        throw failure('ERR_LSF_RESOURCE_EXHAUSTED', 'read');
      chunk = bytes(row.entry, from, length);
      if (this.#position === undefined) row.position += chunk.length;
      else this.#position += chunk.length;
      this.#read += chunk.length;
    } catch (error) { this.destroy(error); return; }
    this.push(chunk.length ? chunk : null);
  }
  _destroy(error, done) {
    if (this.#fd !== null) {
      try { closeSync(this.#fd); } catch (cause) { error ??= cause; }
      this.#fd = null;
    }
    done(error);
  }
  close(callback) {
    if (callback) {
      if (this.closed) { deferred(callback, () => []); return; }
      this.once('close', callback);
    }
    this.destroy();
  }
}

export function createReadStream(path, options) { return new ReadStream(path, options); }
export function existsSync(path) {
  try {
    names();
    const key = logical(path, 'access');
    return directories.has(key) || paths.has(key) && !(typeof path === 'string' && path.endsWith('/'));
  } catch { return false; }
}
export function unlink(path, callback) { deferred(callback, () => { throw failure('EROFS', 'unlink', path); }); }
export const promises = {readFile: (file, options) => new Promise((resolve, reject) =>
  readFile(file, options, (error, value) => error ? reject(error) : resolve(value)))};
export default {open, openSync, close, closeSync, read, readSync, readFile, readFileSync, ReadStream, createReadStream, existsSync, unlink, promises};
