import { Encoder as Base64 } from 'nodemailer/lib/base64';
import { Encoder as QuotedPrintable } from 'nodemailer/lib/qp';
import EventEmitter, { once } from 'node:events';
import { finished, PassThrough, pipeline, promises, Transform } from 'node:stream';
import streamPromises, {finished as finishStream} from 'node:stream/promises';
import {pipeline as runPipeline} from 'stream/promises';
import { detectMimeType, encodeWord } from 'nodemailer/lib/mime-funcs';
import path from 'node:path';
import {posix} from 'path/posix';
import DataStream from 'nodemailer/lib/smtp-connection/data-stream.js';
import RelaxedBody from 'nodemailer/lib/dkim/relaxed-body.js';
import crypto from 'node:crypto';
import zlib from 'node:zlib';
import fs from 'node:fs';
import util, {formatWithOptions, inspect} from 'node:util';
import {normalizeDomain} from 'nodemailer/lib/shared';
import {setImmediate as nextTurn, setInterval as repeat, setTimeout as delay} from 'node:timers/promises';
import {scheduler} from 'timers/promises';
import timers from 'node:timers';
import {clearInterval as stopRepeating, setTimeout as schedule} from 'timers';

type Done = (error?: Error | null, data?: Uint8Array | string) => void;

function eventOrder() {
  const emitter = new EventEmitter(), key = Symbol('delivery'), order: string[] = [];
  let nested = false;
  emitter.on(key, () => {
    order.push('first');
    if (!nested) { nested = true; emitter.emit(key); }
  });
  emitter.once(key, () => order.push('once'));
  emitter.on(key, () => order.push('last'));
  emitter.emit(key);
  return {order, remaining: emitter.listenerCount(key)};
}

async function passThrough() {
  const stream = new PassThrough({highWaterMark: 4});
  const chunks: number[] = [];
  const closed = once(stream, 'close');
  stream.on('data', (data: Uint8Array) => chunks.push(...data));
  stream.write(Buffer.from([1, 2]));
  stream.end(Buffer.from([3, 4]));
  await closed;
  return {chunks, ended: stream.readableEnded && stream.writableEnded};
}

async function boundedWrites(bytes: boolean) {
  let release: Done | undefined, first = true, seen = 0, callbacks = 0;
  const stream = new Transform({transform(chunk, _encoding, done) {
    ++seen;
    if (first) { first = false; release = done; }
    else done();
  }});
  stream.resume();
  const closed = once(stream, 'close');
  const unit = Buffer.alloc(bytes ? 65536 : 1);
  const attempts = bytes ? 1 : 64;
  for (let i = 0; i < attempts; ++i) stream.write(unit, () => { ++callbacks; });
  let overflow = 'accepted';
  try { stream.write(Buffer.from([17]), () => { ++callbacks; }); }
  catch (cause) { overflow = (cause as {code: string}).code; }
  if (!release) throw Error('missing transform callback');
  release();
  stream.end();
  await closed;
  return {overflow, seen, callbacks};
}

async function boundedOutput() {
  const stream = new PassThrough();
  for (let i = 0; i < 64; ++i) stream.push(Buffer.from([i]));
  let overflow = 'accepted';
  try { stream.push(Buffer.from([64])); }
  catch (cause) { overflow = (cause as {code: string}).code; }
  const bytes = stream.read();
  const closed = once(stream, 'close');
  stream.resume();
  stream.end();
  await closed;
  return {overflow, size: bytes?.length, last: bytes?.[bytes.length - 1]};
}

async function frameMessage(layout: number) {
  const subject = encodeWord('Rīga ✓', 'Q', 52);
  const fragments = ['Subject: ' + subject + '\r', '\n\r', '\n', '.agenda\n', 'Tuesday\r', '\nEnd'];
  const source = new PassThrough({highWaterMark: 4});
  const framing = new DataStream();
  const destination = new PassThrough({highWaterMark: 4});
  const output: Buffer[] = [];
  let cleanups = 0, finishedCount = 0, returnedDestination = false;
  destination.on('data', (chunk: Uint8Array) => output.push(Buffer.from(chunk)));
  const cancel = finished(destination, () => { ++cleanups; });
  cancel();
  const completed = new Promise<void>((resolve, reject) => {
    const cleanup = finished(destination, error => {
      cleanup();
      ++finishedCount;
      if (error) reject(error); else resolve();
    });
  });
  const routed = new Promise<void>((resolve, reject) => {
    const done = (error?: Error | null) => { if (error) reject(error); else resolve(); };
    const last = layout === 1 ? pipeline([source, framing, destination], done) :
                               pipeline(source, framing, destination, done);
    returnedDestination = last === destination;
  });
  const chunks = layout === 0 ? fragments : layout === 1 ? [fragments.join('')] : [];
  for (const chunk of chunks) source.write(Buffer.from(chunk));
  source.end();
  await Promise.all([routed, completed]);
  return {wire: Buffer.concat(output).toString('latin1'), input: framing.inByteCount, output: framing.outByteCount,
          returnedDestination, finishedCount, cleanups};
}

async function promisedMail(layout: number) {
  const source = new PassThrough({highWaterMark: 4});
  const data = new DataStream();
  const destination = new PassThrough({highWaterMark: 4});
  const chunks: Buffer[] = [];
  destination.on('data', (chunk: Uint8Array) => chunks.push(Buffer.from(chunk)));
  const ended = finishStream(destination, {cleanup: true});
  const routed = layout === 0 ? runPipeline(source, data, destination) : runPipeline([source, data, destination]);
  source.write(Buffer.from('.part\r')); source.end(Buffer.from('\nnext'));
  const values = await Promise.all([ended, routed]);
  return {wire: Buffer.concat(chunks).toString('latin1'), input: data.inByteCount, output: data.outByteCount,
          fulfilled: values.every(value => value === undefined),
          aliases: promises === streamPromises && promises.pipeline === runPipeline && promises.finished === finishStream};
}

async function promisedAbort(layout: number) {
  const source = new PassThrough(), destination = new PassThrough();
  const cancelled = new AbortController();
  if (layout === 0) cancelled.abort();
  const ended = finishStream(destination, {signal: cancelled.signal, cleanup: true}).then(
    () => 'finished', (error: Error) => error.name);
  const routed = runPipeline(source, destination, {signal: cancelled.signal}).then(
    () => 'completed', (error: Error) => error.name);
  if (layout === 1) cancelled.abort();
  const values = await Promise.all([ended, routed]);
  return {values, sourceClosed: source.destroyed, destinationClosed: destination.destroyed};
}

async function promisedOpenDestination() {
  const source = new PassThrough(), destination = new PassThrough();
  const chunks: Buffer[] = [];
  destination.on('data', (chunk: Uint8Array) => chunks.push(Buffer.from(chunk)));
  const routed = runPipeline(source, destination, {end: false});
  source.end(Buffer.from('first'));
  await routed;
  const open = !destination.writableEnded;
  const ended = finishStream(destination, {cleanup: true});
  destination.end(Buffer.from(' second'));
  await ended;
  return {value: Buffer.concat(chunks).toString(), open, ended: destination.writableEnded};
}

async function promisedFailure() {
  const source = new PassThrough(), destination = new PassThrough();
  const failed = new Transform({transform(_chunk, _encoding, done) { done(new Error('mail bytes failed')); }});
  destination.resume();
  const routed = runPipeline(source, failed, destination).then(() => 'completed', (error: Error) => error.message);
  source.end(Buffer.from('payload'));
  return {message: await routed, closed: [source.destroyed, failed.destroyed, destination.destroyed]};
}

async function sharedObserverLimit() {
  const stream = new PassThrough();
  for (let i = 0; i < 64; ++i) finished(stream, () => {})();
  const observed = finishStream(stream, {cleanup: true}).then(() => 'accepted',
    (error: Error & {code?: string}) => error.code || error.name);
  stream.resume(); stream.end();
  return {result: await observed};
}

async function failedPipeline() {
  const source = new PassThrough(), destination = new PassThrough();
  const part = new Transform({transform(_chunk, _encoding, done) { done(new Error('mail part unavailable')); }});
  destination.resume();
  let callbacks = 0;
  const result = new Promise<string>(resolve => pipeline(source, part, destination, error => {
    ++callbacks; resolve(error ? error.message : 'complete');
  }));
  source.end(Buffer.from('document'));
  const message = await result;
  return {message, callbacks, closed: [source.destroyed, part.destroyed, destination.destroyed]};
}

async function observerCapacity() {
  const stream = new PassThrough();
  const initial = stream.listenerCount('finish');
  let callbacks = 0;
  for (let i = 0; i < 64; ++i) {
    const cleanup = finished(stream, {readable: false}, () => { ++callbacks; });
    cleanup();
  }
  let overflow = 'accepted';
  try { finished(stream, () => { ++callbacks; })(); }
  catch (cause) { overflow = (cause as {code: string}).code; }
  const listenersRestored = stream.listenerCount('finish') === initial;
  const closed = once(stream, 'close');
  stream.resume();
  stream.end();
  await closed;
  return {overflow, callbacks, listenersRestored};
}

async function dkimBody(layout: number) {
  const stream = new RelaxedBody({debug: true});
  let digest = '', canonical = '', transmitted = '';
  stream.on('hash', (value: string, body: Buffer) => { digest = value; canonical = body.toString('utf8'); });
  stream.on('data', (chunk: Buffer) => { transmitted += chunk.toString('utf8'); });
  const closed = once(stream, 'close');
  const chunks = ['Meeting  ', 'notes \t\r', '\nAgenda\t', 'items\r\n', '\r\n'];
  if (layout === 0) for (const chunk of chunks) stream.write(Buffer.from(chunk));
  if (layout === 1) stream.write(Buffer.from(chunks.join('')));
  stream.end();
  await closed;
  return {digest, canonical, transmitted, bytes: stream.byteLength};
}

function digestAlgorithms() {
  const input = new Uint8Array([99, 1, 2, 3, 98]).subarray(1, 4);
  const names = ['sha224', 'sha256', 'sha384', 'sha512', 'sha512-256', 'sha3-256', 'blake2s256', 'ripemd160', 'sha1', 'md5'];
  const branch = crypto.createHash('sha256').update('prefix');
  const mac = crypto.createHmac('md5', 'published reference key').update(input);
  const signature = mac.digest('hex');
  return {digests: names.map(name => crypto.hash(name, input)), included: names.every(name => crypto.getHashes().includes(name)),
    left: branch.copy().update('left').digest('hex'), right: branch.update('right').digest('hex'),
    signature, repeatedMac: mac.digest('hex'),
    hkdf: Buffer.from(crypto.hkdfSync('sha256', input, 'signed-fixture', 'info', 24)).toString('hex'),
    pbkdf: crypto.pbkdf2Sync('public fixture', input, 8, 24, 'sha512').toString('hex')};
}

async function hashStream() {
  const stream = crypto.createHash('sha256');
  let digest = '';
  stream.on('data', (chunk: Buffer) => { digest += chunk.toString('hex'); });
  const closed = once(stream, 'close');
  stream.write(Buffer.from('stream-'));
  stream.end(Buffer.from('digest'));
  await closed;
  return {digest};
}

const firstMember = Buffer.from('1f8b08000000000002fff34d4d2dc9cc4b57c8cb2f492de6e5020002a046d90f000000', 'hex');
const secondMember = Buffer.from('1f8b08000000000002ff734c4fcd4b4954c82c49cd2de6e50200839673b30e000000', 'hex');
const wrapped = Buffer.from('789cf34d4d2dc9cc4b57c8cb2f492de6e502002d08052a', 'hex');
const rawDeflate = Buffer.from('f34d4d2dc9cc4b57c8cb2f492de6e50200', 'hex');

function compressionFormats() {
  const part = new Uint8Array([0, 77, 97, 105, 108, 255]).subarray(1, 5);
  const wrappedText = zlib.inflateSync(wrapped).toString();
  return {gzip: zlib.gunzipSync(firstMember).toString(), wrapped: wrappedText,
    raw: zlib.inflateRawSync(rawDeflate).toString(), auto: zlib.unzipSync(wrapped).toString(),
    reopened: [zlib.gunzipSync(zlib.gzipSync(part)), zlib.inflateSync(zlib.deflateSync(part)),
      zlib.inflateRawSync(zlib.deflateRawSync(part))].map(chunk => chunk.toString())};
}

async function compressedMail(layout: number) {
  const decoder = zlib.createUnzip({chunkSize: 64, writableHighWaterMark: 1});
  const canonical = new RelaxedBody({debug: true});
  let text = '', hash = '';
  canonical.on('data', (chunk: Buffer) => { text += chunk.toString(); });
  canonical.on('hash', (value: string) => { hash = value; });
  const result = runPipeline(decoder, canonical);
  const both = Buffer.concat([firstMember, secondMember]);
  if (layout === 0) { decoder.write(firstMember); decoder.end(secondMember); }
  else if (layout === 1) decoder.end(both);
  else {
    for (const byte of both) {
      if (!decoder.write(Buffer.from([byte]))) await once(decoder, 'drain');
    }
    decoder.end();
  }
  await result;
  return {text, hash};
}

function compressionErrors() {
  const badCrc = Buffer.from(firstMember), badAdler = Buffer.from(wrapped);
  badCrc[badCrc.length - 8] ^= 1;
  badAdler[badAdler.length - 1] ^= 1;
  function code(operation: () => unknown) {
    try { operation(); return 'accepted'; }
    catch (error) { return (error as {code: string}).code; }
  }
  return {crc: code(() => zlib.gunzipSync(badCrc)), adler: code(() => zlib.inflateSync(badAdler)),
    truncated: code(() => zlib.gunzipSync(firstMember.subarray(0, firstMember.length - 2))),
    limited: code(() => zlib.unzipSync(firstMember, {maxOutputLength: 4}))};
}

const attachmentPath = 'attachments/meeting.bin';

async function fileAttachment(layout: number) {
  const stream = fs.createReadStream(attachmentPath, layout ? {start: 1, end: 6, highWaterMark: 2} : {highWaterMark: 1});
  const encoder = new Base64();
  let encoded = '', opens = 0, ready = 0;
  stream.once('open', () => ++opens);
  stream.once('ready', () => ++ready);
  encoder.on('data', (value: Buffer) => { encoded += value.toString(); });
  const closed = once(stream, 'close'), ended = once(encoder, 'end');
  stream.pipe(encoder);
  await Promise.all([closed, ended]);
  return {encoded, bytes: stream.bytesRead, opens, ready, closed: stream.fd === null};
}

function fileDescriptor() {
  const fd = fs.openSync(attachmentPath, 'r');
  const buf = Buffer.alloc(4);
  const first = fs.readSync(fd, buf, 0, 2, null);
  fs.readSync(fd, buf, 0, 4, 2);
  const at = buf.toString('hex'), next = fs.readFileSync(fd).toString('hex');
  fs.closeSync(fd);
  let closed = '';
  try { fs.readSync(fd, buf, 0, 1, null); } catch (error) { closed = (error as {code: string}).code; }
  const value = fs.readFileSync(attachmentPath);
  value[0] = 99;
  return {first, at, next, reopened: fs.readFileSync(attachmentPath, 'hex'), closed, available: fs.existsSync(attachmentPath)};
}

async function missingAttachment() {
  const path = 'attachments/missing.bin';
  let sync = '';
  try { fs.readFileSync(path); } catch (error) { sync = (error as {code: string}).code; }
  const stream = fs.createReadStream(path);
  const [err] = await once(stream, 'error');
  const callback = await new Promise(resolve => fs.readFile(path, error => resolve((error as Error & {code: string}).code)));
  return {sync, stream: err.code, callback};
}

function descriptorLimit() {
  const fds: number[] = [];
  let failure = '';
  try { while (fds.length < 33) fds.push(fs.openSync(attachmentPath)); }
  catch (error) { failure = (error as {code: string}).code; }
  finally { for (const fd of fds) fs.closeSync(fd); }
  const fresh = fs.openSync(attachmentPath);
  fs.closeSync(fresh);
  return {opened: fds.length, failure, reusable: true};
}

function entropyAvailability() {
  const empty = crypto.randomBytes(0).length;
  try { return {empty, status: crypto.randomBytes(8).length === 8 ? 'available' : 'invalid-length'}; }
  catch (error) { return {empty, status: (error as {code: string}).code}; }
}

async function callbackTimers() {
  const cancelled = schedule(() => { throw new Error('timer-not-cancelled'); }, 5000);
  stopRepeating(cancelled);
  cancelled.refresh();
  const values: string[] = [];
  await new Promise<void>(resolve => {
    const timer = schedule(function (domain: string) {
      if (this !== timer || !this.hasRef()) throw new Error('timer-receiver');
      values.push(normalizeDomain(domain, false));
      if (values.length === 1) this.refresh();
      else resolve();
    }, 1, 'bücher.example');
    if (timer.refresh() !== timer || timer.ref() !== timer) throw new Error('timer-reference');
  });
  await new Promise<void>(resolve => {
    const interval = timers.setInterval(function (suffix: string) {
      if (this !== interval) throw new Error('interval-receiver');
      values.push(suffix);
      if (values.length === 4) {
        timers.clearTimeout(this);
        resolve();
      }
    }, 1, 'tick');
  });
  return {values, aliases: timers.setTimeout === schedule && timers.promises.scheduler === scheduler};
}

async function promiseTimers() {
  const controller = new AbortController();
  const cancelled = delay(5000, 'late', {signal: controller.signal}).catch(error =>
    [error.name, error.code, error.cause]);
  controller.abort('discard');
  const labels = [];
  for await (const label of repeat(1, 'smtp')) {
    labels.push(label);
    if (labels.length === 2) break;
  }
  await scheduler.yield();
  await scheduler.wait(1);
  return {cancelled: await cancelled, labels, value: normalizeDomain(await nextTurn('bücher.example'), false)};
}

function immediateTurns(): Promise<string[]> {
  return new Promise(resolve => {
    const order: string[] = [];
    const discarded = setImmediate(() => order.push('cancelled'));
    clearImmediate(discarded);
    clearImmediate(discarded);
    const first = setImmediate(function (domain: string, value: number) {
      if (this !== first || first.hasRef()) throw new Error('immediate-handle');
      order.push(normalizeDomain(domain, false) + '/' + value);
      Promise.resolve().then(() => order.push('microtask'));
      setImmediate(() => { order.push('nested'); resolve(order); });
    }, 'bücher.example', 42);
    if (discarded.hasRef() || !first.hasRef() || first.ref() !== first) throw new Error('immediate-reference');
    setImmediate(() => order.push('second'));
    order.push('sync');
  });
}

export const api = {
  async run(mode: number, layout: number): Promise<string> {
    if (mode === 31) return JSON.stringify(await callbackTimers());
    if (mode === 30) return JSON.stringify(await promiseTimers());
    if (mode === 29) return JSON.stringify(await immediateTurns());
    if (mode === 27) {
      const data: {recipients: string[]; self?: unknown} = {recipients: ['Ada', 'Jo']};
      data.self = data;
      return JSON.stringify({format: util.format('%s delivered %d %j %%', 'mail', 2, ['to']),
        cycle: inspect(data), typed: inspect(new Uint8Array([0, 7, 255])),
        collections: formatWithOptions({sorted: true}, '%O', new Map([['b', 2], ['a', 1]])),
        custom: inspect({[inspect.custom]() { return 'mail-detail'; }}),
        value: util.format('%f %i %s', '1.25kg', '17 letters', 42n)});
    }
    if (mode === 28) return JSON.stringify({ascii: normalizeDomain('bücher.example', false),
      unicode: normalizeDomain('xn--bcher-kva.example', true), ordinary: normalizeDomain('mail.example', false)});
    if (mode === 23) return JSON.stringify(await fileAttachment(layout));
    if (mode === 24) return JSON.stringify(fileDescriptor());
    if (mode === 25) return JSON.stringify(await missingAttachment());
    if (mode === 26) return JSON.stringify(descriptorLimit());
    if (mode === 20) return JSON.stringify(compressionFormats());
    if (mode === 21) return JSON.stringify(await compressedMail(layout));
    if (mode === 22) return JSON.stringify(compressionErrors());
    if (mode === 16) return JSON.stringify(await dkimBody(layout));
    if (mode === 17) return JSON.stringify(digestAlgorithms());
    if (mode === 18) return JSON.stringify(await hashStream());
    if (mode === 19) return JSON.stringify(entropyAvailability());
    if (mode === 11) return JSON.stringify(await promisedMail(layout));
    if (mode === 12) return JSON.stringify(await promisedAbort(layout));
    if (mode === 13) return JSON.stringify(await promisedOpenDestination());
    if (mode === 14) return JSON.stringify(await promisedFailure());
    if (mode === 15) return JSON.stringify(await sharedObserverLimit());
    if (mode === 10) {
      const paths = ['/mail/Invoice.PDF', 'notes/archive.tar.gz', 'photos/picture.PNG?download',
                     'drafts/.hidden', '/nested//a/../b/', '', '/'];
      return JSON.stringify({mime: paths.map(value => detectMimeType(value)),
        parts: paths.map(value => [posix.parse(value), path.dirname(value), path.basename(value),
          path.extname(value), path.isAbsolute(value), path.normalize(value)]),
        joined: posix.join('mail', 'tmp', '..', 'Invoice.PDF'), suffix: path.basename('Invoice.PDF', '.PDF'),
        identity: posix === path.posix, sep: path.sep, delimiter: path.delimiter});
    }
    if (mode === 7) return JSON.stringify(await frameMessage(layout));
    if (mode === 8) return JSON.stringify(await failedPipeline());
    if (mode === 9) return JSON.stringify(await observerCapacity());
    if (mode === 2) return JSON.stringify(eventOrder());
    if (mode === 3) return JSON.stringify(await passThrough());
    if (mode === 4 || mode === 5) return JSON.stringify(await boundedWrites(mode === 4));
    if (mode === 6) return JSON.stringify(await boundedOutput());
    const encoder = mode === 0 ? new Base64({lineLength: 12}) : new QuotedPrintable({lineLength: 12});
    const chunks = [[], [0, 1], [2, 3, 7, 9, 13], [10, 32, 46, 61, 126, 127, 254, 255]];
    const inputs = layout === 0 ? chunks : layout === 1 ? [chunks.flat()] : [];
    const output: Buffer[] = [];
    const callbacks: (number | string)[] = [], events: string[] = [];
    const closed = once(encoder, 'close');
    encoder.on('data', (value: Uint8Array) => output.push(Buffer.from(value)));
    encoder.once('end', () => events.push('end'));
    inputs.forEach((value, i) => encoder.write(Buffer.from(value), () => callbacks.push(i)));
    encoder.end(() => callbacks.push('end'));
    encoder.once('finish', () => events.push('finish'));
    await closed;
    return JSON.stringify({text: Buffer.concat(output).toString('latin1'),callbacks,events});
  }
};
