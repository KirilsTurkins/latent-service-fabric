// Node crypto over the captured @noble/hashes library and the invocation's declared random provider.
import {Buffer} from 'node:buffer';
import {Transform} from 'node:stream';
import {sha224, sha256, sha384, sha512, sha512_224, sha512_256} from '@noble/hashes/sha2';
import {sha3_224, sha3_256, sha3_384, sha3_512} from '@noble/hashes/sha3';
import {blake2b, blake2s} from '@noble/hashes/blake2';
import {md5, ripemd160, sha1} from '@noble/hashes/legacy';
import {hmac} from '@noble/hashes/hmac';
import {hkdf} from '@noble/hashes/hkdf';
import {pbkdf2} from '@noble/hashes/pbkdf2';
import {draw} from 'lsf-internal:crypto-entropy';

const algorithms = new Map(Object.entries({
  md5, ripemd160, sha1, sha224, sha256, sha384, sha512,
  'sha512-224': sha512_224, 'sha512-256': sha512_256,
  'sha3-224': sha3_224, 'sha3-256': sha3_256, 'sha3-384': sha3_384, 'sha3-512': sha3_512,
  blake2b512: blake2b, blake2s256: blake2s,
}));
const copiedHash = Symbol('copied hash');
const states = new WeakMap();
const maximumBuffer = 1024 * 1024;

function error(Type, code, message) { return Object.assign(new Type(message), {code}); }
function algorithm(name) {
  if (typeof name !== 'string') throw error(TypeError, 'ERR_INVALID_ARG_TYPE', 'The algorithm must be a string');
  const implementation = algorithms.get(name.toLowerCase());
  if (!implementation) throw error(Error, 'ERR_CRYPTO_INVALID_DIGEST', 'Unsupported digest: ' + name);
  return implementation;
}
function bytes(value, encoding, allowArrayBuffer = true) {
  if (typeof value === 'string') return Buffer.from(value, encoding);
  if (ArrayBuffer.isView(value)) return new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
  if (allowArrayBuffer && value instanceof ArrayBuffer) return new Uint8Array(value);
  throw error(TypeError, 'ERR_INVALID_ARG_TYPE', 'Expected a string or binary input');
}
function integer(value, name, minimum, maximum) {
  if (typeof value !== 'number') throw error(TypeError, 'ERR_INVALID_ARG_TYPE', name + ' must be a number');
  if (!Number.isInteger(value) || value < minimum || value > maximum)
    throw error(RangeError, 'ERR_OUT_OF_RANGE', name + ' is outside the supported range');
  return value;
}
function encoded(data, encoding) {
  const buffer = Buffer.from(data);
  return encoding && encoding !== 'buffer' && Buffer.isEncoding(encoding) ? buffer.toString(encoding) : buffer;
}
function live(stream) {
  const record = states.get(stream);
  if (!record || record.finished) throw error(Error, 'ERR_CRYPTO_HASH_FINALIZED', 'Digest already called');
  return record;
}

class DigestStream extends Transform {
  constructor(state, mac, options) {
    super(options);
    states.set(this, {state, mac, finished: false});
  }
  update(data, inputEncoding) {
    live(this).state.update(bytes(data, inputEncoding, false));
    return this;
  }
  digest(encoding) {
    const record = states.get(this);
    if (record?.mac && record.finished) return encoded(new Uint8Array(0), encoding);
    const current = live(this);
    const value = current.state.digest();
    current.finished = true;
    return encoded(value, encoding);
  }
  _transform(chunk, encoding, callback) {
    try { this.update(chunk, encoding); } catch (reason) { callback(reason); return; }
    callback();
  }
  _flush(callback) {
    let output;
    try { output = this.digest(); } catch (reason) { callback(reason); return; }
    callback(null, output);
  }
}

export class Hash extends DigestStream {
  constructor(name, options) {
    if (name === copiedHash) { super(options.state, false, options.stream); return; }
    const selected = algorithm(name);
    if (options?.outputLength !== undefined && options.outputLength !== selected.outputLen)
      throw error(Error, 'ERR_OSSL_EVP_NOT_XOF_OR_INVALID_LENGTH', 'This digest has fixed output length');
    super(selected.create(), false, options);
  }
  copy(options) {
    const state = live(this).state;
    if (options?.outputLength !== undefined && options.outputLength !== state.outputLen)
      throw error(Error, 'ERR_OSSL_EVP_NOT_XOF_OR_INVALID_LENGTH', 'This digest has fixed output length');
    return new Hash(copiedHash, {state: state.clone(), stream: options});
  }
}
export class Hmac extends DigestStream {
  constructor(name, key, options) { super(hmac.create(algorithm(name), bytes(key, options?.encoding)), true, options); }
}
export function createHash(name, options) { return new Hash(name, options); }
export function createHmac(name, key, options) { return new Hmac(name, key, options); }
export function getHashes() { return [...algorithms.keys()].sort(); }
export function hash(name, data, encoding = 'hex') {
  return encoded(algorithm(name)(bytes(data, undefined, false)), encoding);
}
export function hkdfSync(name, ikm, salt, info, length) {
  const selected = algorithm(name), context = bytes(info);
  integer(context.byteLength, 'info length', 0, 1024);
  integer(length, 'key length', 0, selected.outputLen * 255);
  const output = hkdf(selected, bytes(ikm), bytes(salt), context, length);
  return output.buffer.slice(output.byteOffset, output.byteOffset + output.byteLength);
}
export function pbkdf2Sync(password, salt, iterations, length, name) {
  integer(iterations, 'iterations', 1, 0x7fffffff);
  integer(length, 'key length', 0, maximumBuffer);
  return Buffer.from(pbkdf2(algorithm(name), bytes(password), bytes(salt), {c: iterations, dkLen: length}));
}
function entropy(size) {
  if (size === 0) return Buffer.alloc(0);
  const result = draw(size);
  if (!ArrayBuffer.isView(result) || result.byteLength !== size) throw new Error('Invalid random provider result');
  return Buffer.from(new Uint8Array(result.buffer, result.byteOffset, result.byteLength));
}
export function randomBytes(size, callback) {
  integer(size, 'size', 0, maximumBuffer);
  if (callback === undefined) return entropy(size);
  if (typeof callback !== 'function') throw error(TypeError, 'ERR_INVALID_ARG_TYPE', 'Expected a callback');
  if (__lsfSnapshotActive) throw new Error('snapshot-time-entropy-observation-unsupported');
  queueMicrotask(() => {
    let result;
    try { result = entropy(size); } catch (reason) { callback(reason); return; }
    callback(null, result);
  });
}
export function randomUUID() {
  const data = entropy(16);
  data[6] = 0x40 | (data[6] & 15);
  data[8] = 0x80 | (data[8] & 63);
  const hex = data.toString('hex');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}
export default {Hash, Hmac, createHash, createHmac, getHashes, hash, hkdfSync, pbkdf2Sync, randomBytes, randomUUID};
