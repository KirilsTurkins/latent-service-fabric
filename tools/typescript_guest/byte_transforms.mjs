import Stream from 'readable-stream/lib/stream.js';
import {EventEmitter} from 'events';
import {Buffer} from 'node:buffer';

// Older clients subclass Stream for its emitter and pipe interface. Keep
// upstream's unbounded static constructors off the public class.
class LegacyStream extends EventEmitter {
  pipe(destination, options) {
    return Stream.prototype.pipe.call(this, destination, options);
  }
}
export {LegacyStream as Stream};

const byteLength = Buffer.byteLength.bind(Buffer);
const maximumBytes = 65536;
const maximumRecords = 64;
const byteStreams = new WeakSet();
let lifecycleRecords = 0;

function size(value, encoding) {
  if (typeof value === 'string') return byteLength(value, typeof encoding === 'string' ? encoding : 'utf8');
  return value instanceof Uint8Array ? value.byteLength : 0;
}

function exhausted(message = 'Node byte transform queue capacity exceeded') {
  const error = new RangeError(message);
  error.code = 'ERR_LSF_RESOURCE_EXHAUSTED';
  throw error;
}

function admitWrite(stream, chunk, encoding) {
  if (stream.writableEnded || stream.destroyed) return;
  if (stream._writableState.pendingcb >= maximumRecords ||
      size(chunk, encoding) > maximumBytes - stream.writableLength) exhausted();
}

function admitRead(stream, chunk, encoding) {
  if (chunk != null && !stream.destroyed) {
    const bytes = size(chunk, encoding);
    if (bytes > maximumBytes - stream.readableLength ||
        (bytes > 0 && stream._readableState.buffer.length >= maximumRecords)) exhausted();
  }
}

export class Readable extends Stream.Readable {
  constructor(options) {
    if (options?.objectMode) throw new TypeError('Node readable profile requires byte streams');
    super(options);
    byteStreams.add(this);
  }
  push(chunk, encoding) {
    admitRead(this, chunk, encoding);
    return super.push(chunk, encoding);
  }
}

function boundedBytes(Base) {
  return class extends Base {
    constructor(options) {
      if (options?.objectMode || options?.readableObjectMode || options?.writableObjectMode)
        throw new TypeError('Node transform profile requires byte streams');
      super(options);
      byteStreams.add(this);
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
      admitRead(this, chunk, encoding);
      return super.push(chunk, encoding);
    }
  };
}

export class Transform extends boundedBytes(Stream.Transform) {}
export class Duplex extends boundedBytes(Stream.Duplex) {}

export class PassThrough extends Transform {
  _transform(chunk, encoding, done) {
    return Stream.PassThrough.prototype._transform.call(this, chunk, encoding, done);
  }
}

function reserveLifecycle(count) {
  // The upstream completion and pipeline APIs can retain listeners after the
  // callback. Charge registrations for the activation, including partial setup.
  if (count > maximumRecords - lifecycleRecords) exhausted('Node stream lifecycle registration limit exceeded');
  lifecycleRecords += count;
}

function requireByteStream(value) {
  if (!byteStreams.has(value)) throw new TypeError('Node pipeline requires a maintained byte stream');
}

export function finished(stream, options, callback) {
  requireByteStream(stream);
  const listener = typeof options === 'function' ? options : callback;
  if (typeof listener !== 'function') throw new TypeError('Node finished requires a callback');
  reserveLifecycle(1);
  // The upstream overload is selected by the number of arguments.
  return typeof options === 'function' ? Stream.finished(stream, options) : Stream.finished(stream, options, callback);
}

function admittedPipeline(stages, count) {
  if (count < 2) throw new TypeError('Node pipeline requires a source and a destination');
  if (count > maximumRecords) exhausted('Node stream pipeline stage limit exceeded');
  const chain = [];
  for (let i = 0; i < count; ++i) {
    const stage = stages[i];
    requireByteStream(stage);
    chain.push(stage);
  }
  reserveLifecycle(count);
  return chain;
}

export function pipeline(...args) {
  const callback = args[args.length - 1];
  if (typeof callback !== 'function') throw new TypeError('Node pipeline requires a callback');
  const arrayForm = Array.isArray(args[0]);
  if (arrayForm && args.length !== 2) throw new TypeError('Node pipeline requires one array and a callback');
  const chain = arrayForm ? admittedPipeline(args[0], args[0].length) : admittedPipeline(args, args.length - 1);
  return Stream.pipeline(chain, callback);
}

async function promiseFinished(stream, options) {
  requireByteStream(stream);
  reserveLifecycle(1);
  return Stream.promises.finished(stream, options);
}

async function promisePipeline(...args) {
  const last = args[args.length - 1];
  const hasOptions = last !== null && typeof last === 'object' && !Array.isArray(last) && !byteStreams.has(last);
  let options;
  if (hasOptions) {
    const prototype = Object.getPrototypeOf(last);
    if ((prototype !== Object.prototype && prototype !== null) || Symbol.iterator in last ||
        Symbol.asyncIterator in last || 'pipe' in last || 'getReader' in last)
      throw new TypeError('Node promise pipeline requires maintained byte streams and plain options');
    for (const key in last) {
      if (key !== 'signal' && key !== 'end') throw new TypeError('Unsupported Node promise pipeline option');
    }
    options = {signal: last.signal, end: last.end};
  }
  const count = args.length - Number(hasOptions);
  const arrayForm = Array.isArray(args[0]);
  if (arrayForm && count !== 1) throw new TypeError('Node promise pipeline requires one array and optional options');
  const chain = arrayForm ? admittedPipeline(args[0], args[0].length) : admittedPipeline(args, count);
  if (!hasOptions) return Stream.promises.pipeline(chain);
  // Only the two upstream options are forwarded. A caller-owned object cannot
  // become a stage after the genuine byte streams have been admitted.
  return Stream.promises.pipeline(chain, options);
}

export const promises = {finished: promiseFinished, pipeline: promisePipeline};
