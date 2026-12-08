import {Buffer} from 'node:buffer';
import {Transform} from 'node:stream';
import {Deflate, Inflate} from 'lsf-internal:zlib-engine';

const limit = 1024 * 1024;
const empty = new Uint8Array();
const errors = {2: 'Z_NEED_DICT', [-2]: 'Z_STREAM_ERROR', [-3]: 'Z_DATA_ERROR',
  [-4]: 'Z_MEM_ERROR', [-5]: 'Z_BUF_ERROR'};
const supported = new Set(['chunkSize', 'windowBits', 'level', 'memLevel', 'strategy',
  'dictionary', 'maxOutputLength', 'highWaterMark', 'readableHighWaterMark', 'writableHighWaterMark']);

function failure(code, message) {
  return Object.assign(new Error(message), {code});
}

function integer(value, low, high, name) {
  if (!Number.isInteger(value) || value < low || value > high)
    throw new RangeError('Invalid zlib ' + name);
  return value;
}

function bytes(input, remaining) {
  let size;
  if (typeof input === 'string') size = Buffer.byteLength(input);
  else if (input instanceof ArrayBuffer || ArrayBuffer.isView(input)) size = input.byteLength;
  else throw new TypeError('Expected a string, ArrayBuffer or view');
  if (size > remaining) throw failure('ERR_LSF_RESOURCE_EXHAUSTED', 'zlib input limit exceeded');
  if (typeof input === 'string') return Buffer.from(input);
  if (input instanceof ArrayBuffer) return new Uint8Array(input);
  return new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
}

class Codec {
  constructor(format, compress, options, output) {
    options ??= {};
    if (typeof options !== 'object' || Object.keys(options).some(key => !supported.has(key)))
      throw new TypeError('Unsupported zlib option');
    this.format = format;
    this.compress = compress;
    this.output = output;
    this.remainingInput = limit;
    this.remainingOutput = integer(options.maxOutputLength ?? limit, 1, limit, 'maxOutputLength');
    let bits = integer(options.windowBits ?? 15, 8, 15, 'windowBits');
    if (compress && format === 'raw' && bits === 8) bits = 9;
    if (format === 'raw') bits = -bits;
    if (format === 'gzip') bits += 16;
    if (format === 'auto') bits += 32;
    this.options = {windowBits: bits, chunkSize: integer(options.chunkSize ?? 16384, 64, 65536, 'chunkSize')};
    if (compress) {
      this.options.level = integer(options.level ?? -1, -1, 9, 'level');
      this.options.memLevel = integer(options.memLevel ?? 8, 1, 9, 'memLevel');
      this.options.strategy = integer(options.strategy ?? 0, 0, 4, 'strategy');
    }
    if (options.dictionary !== undefined) this.options.dictionary = bytes(options.dictionary, limit).slice();
    this.header = 0;
    this.headerBytes = 0;
    this.padding = false;
    this.start();
  }

  start() {
    this.engine = this.compress ? new Deflate(this.options) : new Inflate(this.options);
    this.engine.onData = chunk => {
      if (chunk.length > this.remainingOutput)
        throw failure('ERR_BUFFER_TOO_LARGE', 'zlib output limit exceeded');
      this.remainingOutput -= chunk.length;
      this.output(Buffer.from(chunk));
    };
    this.engine.onEnd = () => {};
  }

  push(input, final) {
    const data = bytes(input, this.remainingInput);
    this.remainingInput -= data.length;
    for (let index = 0; this.headerBytes < 2 && index < data.length; index++) {
      this.header = (this.header << 8) | data[index];
      this.headerBytes++;
    }
    if (this.engine.ended) {
      // pako handles concatenated members in one push. At an exact write
      // boundary its previous inflater has already retired.
      const gzip = this.format === 'gzip' || (this.format === 'auto' && this.header === 0x1f8b);
      if (this.compress || !gzip || !data.length || this.padding) return;
      if (data[0] === 0) { this.padding = true; return; }
      this.start();
    }
    if (!this.engine.push(data, final)) {
      const error = failure(errors[this.engine.err] ?? 'Z_STREAM_ERROR', this.engine.msg || 'zlib operation failed');
      error.errno = this.engine.err;
      throw error;
    }
    if (!this.compress && this.engine.ended && this.engine.strm.avail_in > 0) this.padding = true;
  }
}

class ZlibTransform extends Transform {
  #codec;
  constructor(format, compress, options) {
    super({highWaterMark: options?.highWaterMark, readableHighWaterMark: options?.readableHighWaterMark,
      writableHighWaterMark: options?.writableHighWaterMark});
    this.#codec = new Codec(format, compress, options, chunk => this.push(chunk));
  }
  _transform(chunk, encoding, done) {
    try { this.#codec.push(chunk, false); }
    catch (error) { done(error); return; }
    done();
  }
  _flush(done) {
    try { this.#codec.push(empty, true); }
    catch (error) { done(error); return; }
    done();
  }
  _destroy(error, done) {
    this.#codec = undefined;
    done(error);
  }
}

function sync(format, compress, input, options) {
  const chunks = [];
  new Codec(format, compress, options, chunk => chunks.push(chunk)).push(input, true);
  return Buffer.concat(chunks);
}

export const gzipSync = (input, options) => sync('gzip', true, input, options);
export const gunzipSync = (input, options) => sync('gzip', false, input, options);
export const deflateSync = (input, options) => sync('zlib', true, input, options);
export const inflateSync = (input, options) => sync('zlib', false, input, options);
export const deflateRawSync = (input, options) => sync('raw', true, input, options);
export const inflateRawSync = (input, options) => sync('raw', false, input, options);
export const unzipSync = (input, options) => sync('auto', false, input, options);
export const createGzip = options => new ZlibTransform('gzip', true, options);
export const createGunzip = options => new ZlibTransform('gzip', false, options);
export const createDeflate = options => new ZlibTransform('zlib', true, options);
export const createInflate = options => new ZlibTransform('zlib', false, options);
export const createDeflateRaw = options => new ZlibTransform('raw', true, options);
export const createInflateRaw = options => new ZlibTransform('raw', false, options);
export const createUnzip = options => new ZlibTransform('auto', false, options);
export default {gzipSync, gunzipSync, deflateSync, inflateSync, deflateRawSync, inflateRawSync, unzipSync,
  createGzip, createGunzip, createDeflate, createInflate, createDeflateRaw, createInflateRaw, createUnzip};
