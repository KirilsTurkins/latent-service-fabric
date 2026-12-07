import {Socket} from 'node:net';
import {PassThrough, Transform} from 'node:stream';

async function pipeSocket(port: number, leaveOpen: boolean): Promise<string> {
  const socket = new Socket(), chunks: Buffer[] = [];
  let attachments = 0, detachments = 0, first = true, held = false;
  const target = new Transform({highWaterMark: 1, transform(chunk, _encoding, done) {
    if (!first) { done(null, chunk); return; }
    first = false;
    Promise.resolve().then(() => {
      held = socket.isPaused();
      if (!held) { done(new Error('node-net:pipe-pressure')); return; }
      socket.write('n');
      done(null, chunk);
    });
  }});
  target.on('data', (chunk: Uint8Array) => chunks.push(Buffer.from(chunk)));
  target.on('pipe', source => { if (source === socket) ++attachments; });
  target.on('unpipe', source => { if (source === socket) ++detachments; });
  const finished = new Promise<void>((resolve, reject) => {
    target.once('error', reject);
    target.once('finish', resolve);
  });
  const closed = new Promise<boolean>((resolve, reject) => {
    socket.once('error', reject);
    socket.once('close', resolve);
  });
  let firstOnly = '';
  if (leaveOpen) {
    const observer = new PassThrough({highWaterMark: 1});
    observer.once('data', (chunk: Buffer) => {
      firstOnly += chunk.toString();
      socket.unpipe(observer);
      observer.end();
    });
    socket.pipe(observer);
  }
  if (socket.pipe(target, {end: !leaveOpen}) !== target) throw new Error('node-net:pipe-identity');
  socket.connect(port, '127.0.0.1');
  if (await closed) throw new Error('node-net:pipe-close');
  if (leaveOpen) {
    if (target.writableEnded || firstOnly !== 'a') throw new Error('node-net:pipe-detached');
    target.end();
  }
  await finished;
  if (!held || attachments !== 1 || detachments !== 1 || Buffer.concat(chunks).toString() !== 'ab' ||
      socket.bytesRead !== 2 || socket.bytesWritten !== 1 || socket.listenerCount('data') !== 0)
    throw new Error('node-net:pipe-result');
  return leaveOpen ? 'node-net:pipe:detach' : 'node-net:pipe:end';
}

async function retainSocket(port: number, dispose: boolean): Promise<string> {
  const socket = new Socket();
  let originalError: Error | undefined;
  socket.on('error', cause => { originalError = cause; });
  const closed = new Promise<boolean>(resolve => socket.once('close', resolve));
  socket.connect(port, '127.0.0.1');
  let first = '';
  for await (const chunk of socket.iterator({destroyOnReturn: false})) {
    first += chunk.toString();
    break;
  }
  if (first !== (dispose ? 'x' : 'a') || socket.destroyed || !socket.writable)
    throw new Error('node-net:iterator-did-not-retain');
  if (dispose) {
    await socket[Symbol.asyncDispose]();
    if (!socket.destroyed || !(await closed) ||
        (originalError as (Error & {code?: string}) | undefined)?.code !== 'ABORT_ERR')
      throw new Error('node-net:dispose-before-close');
    let repeated: unknown;
    try { await socket[Symbol.asyncDispose](); } catch (cause) { repeated = cause; }
    if (repeated !== originalError || socket.bytesRead !== 1 || socket.bytesWritten !== 0)
      throw new Error('node-net:dispose-error-identity');
    return 'node-net:iterator:disposed';
  }
  socket.write('n');
  let second = '';
  for await (const chunk of socket.iterator()) second += chunk.toString();
  if (second !== 'b' || await closed || socket.bytesRead !== 2 || socket.bytesWritten !== 1 || originalError)
    throw new Error('node-net:iterator-second-reader');
  await socket[Symbol.asyncDispose]();
  return 'node-net:iterator:retained';
}

function gracefulWrites(port: number): Promise<string> {
  return new Promise((resolve, reject) => {
    const inactive = new Socket(), socket = new Socket({allowHalfOpen: true});
    let inactiveClosed = false, activeClosed = false, order = '';
    function complete(): void {
      if (inactiveClosed && activeClosed) resolve('node-net:graceful-writes:pass');
    }
    inactive.on('error', reject);
    inactive.once('close', () => {
      if (!inactive.writableFinished || inactive.bytesWritten !== 0) throw new Error('node-net:inactive-finish');
      inactiveClosed = true; complete();
    });
    inactive.destroySoon();
    socket.on('error', reject);
    socket.once('finish', () => { order += 'f'; });
    socket.once('close', hadError => {
      if (hadError || order !== 'abf' || !socket.writableFinished || socket.bytesWritten !== 12 || socket.writableLength)
        throw new Error('node-net:graceful-wire-finish');
      activeClosed = true; complete();
    });
    socket.connect(port, '127.0.0.1');
    socket.cork();
    socket.write('first-', error => { if (error) reject(error); else order += 'a'; });
    socket.write('second', error => { if (error) reject(error); else order += 'b'; });
    socket.destroySoon(); socket.destroySoon();
    if (!socket.writableEnded || socket.writableCorked || socket.destroyed) throw new Error('node-net:graceful-start');
  });
}

export const api = {
  run(mode: number, port: number): Promise<string> {
    if (mode === 15 || mode === 16) return pipeSocket(port, mode === 16);
    if (mode === 17 || mode === 18) return retainSocket(port, mode === 18);
    if (mode === 19) return gracefulWrites(port);
    throw new Error('node-net:unknown-pipe-mode');
  },
};
