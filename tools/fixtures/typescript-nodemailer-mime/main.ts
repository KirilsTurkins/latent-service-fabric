import { Encoder as Base64 } from 'nodemailer/lib/base64';
import { Encoder as QuotedPrintable } from 'nodemailer/lib/qp';
import EventEmitter, { once } from 'node:events';
import { PassThrough, Transform } from 'node:stream';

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

export const api = {
  async run(mode: number, layout: number): Promise<string> {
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
