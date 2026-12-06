import Stream from 'readable-stream/lib/stream.js';
import {Buffer} from 'node:buffer';

const byteLength = Buffer.byteLength.bind(Buffer);
const maximumBytes = 65536;
const maximumRecords = 64;

function size(value, encoding) {
  if (typeof value === 'string') return byteLength(value, typeof encoding === 'string' ? encoding : 'utf8');
  return value instanceof Uint8Array ? value.byteLength : 0;
}

function exhausted() {
  const error = new RangeError('Node byte transform queue capacity exceeded');
  error.code = 'ERR_LSF_RESOURCE_EXHAUSTED';
  throw error;
}

function admitWrite(stream, chunk, encoding) {
  if (stream.writableEnded || stream.destroyed) return;
  if (stream._writableState.pendingcb >= maximumRecords ||
      size(chunk, encoding) > maximumBytes - stream.writableLength) exhausted();
}

export class Transform extends Stream.Transform {
  constructor(options) {
    if (options?.objectMode || options?.readableObjectMode || options?.writableObjectMode)
      throw new TypeError('Node transform profile requires byte streams');
    super(options);
  }
  write(chunk, ...rest) {
    admitWrite(this, chunk, rest[0]);
    return super.write(chunk, ...rest);
  }
  end(chunk, ...rest) {
    if (chunk != null && typeof chunk !== 'function') admitWrite(this, chunk, rest[0]);
    return super.end(chunk, ...rest);
  }
  push(chunk, encoding) {
    if (chunk != null && !this.destroyed) {
      const bytes = size(chunk, encoding);
      if (bytes > maximumBytes - this.readableLength ||
          (bytes > 0 && this._readableState.buffer.length >= maximumRecords)) exhausted();
    }
    return super.push(chunk, encoding);
  }
}

export class PassThrough extends Transform {
  _transform(chunk, encoding, done) {
    return Stream.PassThrough.prototype._transform.call(this, chunk, encoding, done);
  }
}
