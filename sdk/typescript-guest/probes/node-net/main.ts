// Ordinary finite Socket calls only. No private import, resource id, shutdown
// callback or job pump. The owning host supplies the real read-entry barrier.
import net, {isIP, isIPv4, isIPv6, Socket} from 'node:net';
import isPortReachable from 'is-port-reachable';
import {PassThrough, Transform} from 'node:stream';

function heldPausedPayload(port: number): Promise<string> {
  return new Promise((resolve, reject) => {
    const primary = new Socket(), control = new Socket();
    let resumed = false, ended = false, closed = 0, received = '';
    const done = () => {
      if (++closed === 2) resolve('node-net:paused-payload:pass');
    };
    if (primary.isPaused() || primary.readableFlowing !== null || primary.readableLength !== 0)
      throw new Error('node-net:initial-read-state');
    primary.pause();
    primary.on('error', reject);
    control.on('error', reject);
    primary.once('connect', () => {
      primary.end();
      control.connect(port, '127.0.0.1');
    });
    primary.once('end', () => {
      if (!resumed || received !== 'Q') { reject(new Error('node-net:early-eof')); return; }
      ended = true;
    });
    primary.once('close', hadError => {
      if (hadError || !ended || primary.bytesRead !== 1) {
        reject(new Error('node-net:paused-payload-close')); return;
      }
      done();
    });
    control.once('close', hadError => {
      if (hadError || !resumed) { reject(new Error('node-net:control-close-order')); return; }
      done();
    });
    control.once('data', bytes => {
      if (bytes.length !== 1 || bytes[0] !== 114 || primary.bytesRead !== 1 || ended ||
          !primary.isPaused() || primary.readableFlowing !== false || primary.readableLength !== 1) {
        reject(new Error('node-net:missing-paused-payload')); return;
      }
      resumed = true;
      primary.on('data', chunk => {
        if (primary.isPaused() || primary.readableFlowing !== true || primary.readableLength !== 0)
          throw new Error('node-net:resumed-buffer-state');
        received += chunk.toString('utf8');
      });
      if (!primary.isPaused() || primary.readableLength !== 1)
        throw new Error('node-net:listener-resumed-explicitly-paused-socket');
      primary.resume();
      control.destroy();
    });
    primary.connect(port, '127.0.0.1');
  });
}

function sharedWriteBudget(port: number): Promise<string> {
  return new Promise((resolve, reject) => {
    const primary = new Socket(), sibling = new Socket();
    let closed = 0;
    for (const socket of [primary, sibling]) {
      socket.on('error', reject);
      socket.once('close', hadError => {
        if (hadError || socket.writableLength !== 0 || socket.writableNeedDrain ||
            socket.bytesWritten !== (socket === primary ? 65535 : 1)) {
          reject(new Error('node-net:shared-write-close')); return;
        }
        if (++closed === 2) resolve('node-net:shared-write-budget:pass');
      });
    }
    primary.once('connect', () => {
      sibling.connect(port, '127.0.0.1');
      const payload = new Uint8Array(65535).fill(90);
      if (primary.write(payload, error => {
        if (error) reject(error);
        else if (primary.writableNeedDrain) reject(new Error('node-net:drain-state-after-write'));
        else primary.destroy();
      }) || !primary.writableNeedDrain || sibling.writableNeedDrain)
        throw new Error('node-net:missing-write-backpressure');
      payload.fill(33);
      let refused = false;
      try { sibling.write('üü'); }
      catch (error) { refused = (error as Error & {code?: string}).code === 'ERR_LSF_RESOURCE_EXHAUSTED'; }
      if (!refused || primary.writableLength !== 65535 || sibling.writableLength !== 0)
        throw new Error('node-net:shared-write-limit');
      sibling.cork();
      const accepted = sibling.write('61zzzz', 'hex', error => { if (error) reject(error); else sibling.destroy(); });
      if (!accepted || Number(sibling.writableLength) !== 1 || sibling.writableCorked !== 1)
        throw new Error('node-net:decoded-write-size');
      sibling.uncork();
    });
    primary.connect(port, '127.0.0.1');
  });
}

function nestedTimeoutListeners(socket: Socket): void {
  let levels = 0, tailCalls = 0;
  function first(this: Socket): void {
    if (this !== socket) throw new Error('node-net:listener-receiver');
    if (++levels < 16) socket.emit('timeout');
  }
  function tail(): void { ++tailCalls; }
  socket.on('timeout', first);
  for (let i = 0; i < 7; ++i) socket.on('timeout', tail);
  socket.emit('timeout');
  if (levels !== 16 || tailCalls !== 112 || socket.listenerCount('timeout') !== 8)
    throw new Error('node-net:nested-listener-count');
  socket.removeAllListeners('timeout');

  let depth = 0, trace = '';
  const late = () => { trace += 'l'; };
  const added = () => { trace += 'a'; };
  socket.on('timeout', () => {
    trace += 'f';
    if (depth++ < 2) {
      socket.off('timeout', late).on('timeout', added);
      socket.emit('timeout');
    }
  });
  socket.on('timeout', late).on('timeout', late);
  socket.emit('timeout');
  if (trace !== 'fffaalall' || socket.listenerCount('timeout') !== 3)
    throw new Error('node-net:nested-listener-snapshot');
  socket.removeAllListeners('timeout');
}

function terminalWriteBudget(port: number): Promise<string> {
  return new Promise((resolve, reject) => {
    const active = new Socket(), closed = new Socket();
    let callbacks = 0, closures = 0, refused = false;
    const finish = () => {
      if (++closures !== 2) return;
      if (!refused || callbacks !== 1 || active.bytesWritten !== 0 || closed.bytesWritten !== 0) {
        reject(new Error('node-net:terminal-write-state')); return;
      }
      resolve('node-net:terminal-write-budget:pass');
    };
    active.on('error', reject);
    active.once('connect', () => active.destroy());
    active.once('close', hadError => { if (hadError) reject(new Error('node-net:active-close')); else finish(); });
    closed.on('error', error => {
      if ((error as Error & {code?: string}).code !== 'ERR_SOCKET_CLOSED' || callbacks !== 1)
        reject(new Error('node-net:terminal-write-order'));
    });
    closed.once('close', hadError => { if (!hadError) reject(new Error('node-net:closed-error')); else finish(); });
    active.connect(port, '127.0.0.1');
    // These records stay queued until the original asynchronous connect settles.
    for (let index = 0; index < 15; ++index) active.write('');
    const accepted = closed.write('x', error => {
      if (!error || (error as Error & {code?: string}).code !== 'ERR_SOCKET_CLOSED')
        reject(new Error('node-net:terminal-write-callback'));
      ++callbacks;
    });
    if (accepted) { reject(new Error('node-net:closed-write-accepted')); return; }
    try { closed.write('x', () => reject(new Error('node-net:refused-callback-ran'))); }
    catch (error) { refused = (error as Error & {code?: string}).code === 'ERR_LSF_RESOURCE_EXHAUSTED'; }
    if (!refused) reject(new Error('node-net:terminal-write-limit'));
  });
}

async function iterateSocket(port: number): Promise<string> {
  const socket = new Socket();
  const closed = new Promise<boolean>(resolve => socket.once('close', resolve));
  socket.connect(port, '127.0.0.1');
  let received = '';
  for await (const chunk of socket) {
    received += chunk.toString('utf8');
    if (received === 'a') socket.write('n');
    else if (received !== 'ab') throw new Error('node-net:iterator-chunk');
  }
  if (await closed || received !== 'ab' || socket.bytesRead !== 2 || socket.bytesWritten !== 1)
    throw new Error('node-net:iterator-eof');

  return 'node-net:async-iteration:eof';
}

async function stopSocketIteration(port: number): Promise<string> {
  const early = new Socket();
  const earlyClosed = new Promise<boolean>(resolve => early.once('close', resolve));
  let cause: string | undefined;
  early.on('error', value => { cause = (value as Error & {code?: string}).code; });
  early.connect(port, '127.0.0.1');
  for await (const chunk of early) {
    if (chunk.toString('utf8') !== 'x') throw new Error('node-net:iterator-before-break');
    break;
  }
  if (!(await earlyClosed) || !early.destroyed || early.bytesRead !== 1 || cause !== 'ABORT_ERR')
    throw new Error('node-net:iterator-abort');
  return 'node-net:async-iteration:break';
}

async function encodedSocket(port: number, iterate: boolean): Promise<string> {
  const socket = new Socket().setEncoding('utf-8');
  let received = '', acknowledged = false;
  function consume(text: string): void {
    if (typeof text !== 'string' || !text.length) throw new Error('node-net:text-type');
    received += text;
    if (!acknowledged) {
      if (text !== 'A' || socket.bytesRead !== 2) throw new Error('node-net:text-first-window');
      acknowledged = true;
      socket.write('n');
    }
  }
  const closed = new Promise<boolean>((resolve, reject) => {
    socket.once('error', reject);
    socket.once('close', resolve);
  });
  if (!iterate) socket.on('data', consume);
  socket.connect(port, '127.0.0.1');
  if (iterate) for await (const text of socket) consume(text);
  if (await closed || received !== 'A\u20ac\ud83d\ude00\ufffd' || !socket.readableEnded ||
      socket.readableEncoding !== 'utf8' || socket.readableLength !== 0 ||
      socket.bytesRead !== 10 || socket.bytesWritten !== 1) throw new Error('node-net:text-end');
  return iterate ? 'node-net:text:iterator' : 'node-net:text:events';
}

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

function classifyAddressLiterals(): string {
  const cases: [string, number][] = [
    ['0.0.0.0', 4], ['255.255.255.255', 4], ['127.00.0.1', 0], ['256.1.1.1', 0],
    ['::', 6], ['1::', 6], ['::1', 6], ['::ffff:192.0.2.128', 6],
    ['fe80::1%net-0.2', 6], ['::1%bad/zone', 0], ['1:2:3:4:5:6:7:8::', 0], ['outside.invalid', 0],
  ];
  for (const [value, family] of cases) {
    if (net.isIP(value) !== family || isIP(value) !== family ||
        isIPv4(value) !== (family === 4) || isIPv6(value) !== (family === 6))
      throw new Error('address family mismatch');
  }
  return 'node-net:address-literals:12';
}

export const api = {
  run(mode: number, port: number): Promise<string> {
    if (mode === 7) return heldPausedPayload(port);
    if (mode === 8) return sharedWriteBudget(port);
    if (mode === 9) return Promise.resolve(classifyAddressLiterals());
    if (mode === 10) return terminalWriteBudget(port);
    if (mode === 11) return iterateSocket(port);
    if (mode === 12) return stopSocketIteration(port);
    if (mode === 13 || mode === 14) return encodedSocket(port, mode === 14);
    if (mode === 15 || mode === 16) return pipeSocket(port, mode === 16);
    if (mode === 5 || mode === 6)
      return isPortReachable(port, {host: '127.0.0.1'}).then(reachable => 'node-net:published:' + reachable);
    if (!Number.isInteger(mode) || mode < 0 || mode > 4)
      throw new Error('node-net:unknown-case');
    return new Promise((resolve, reject) => {
      if (mode === 0) {
        const socket = net.createConnection(port, '127.0.0.1');
        let received = '', ended = false, finished = false;
        socket.on('error', reject);
        socket.on('connect', () => {
          nestedTimeoutListeners(socket);
          socket.cork();
          socket.cork();
          socket.write('q', error => { if (error) reject(error); });
          socket.uncork();
          if (socket.writableCorked !== 1 || socket.writableLength !== 1)
            throw new Error('node-net:corked-write-state');
          socket.end();
          if (Number(socket.writableCorked) !== 0) throw new Error('node-net:end-kept-cork');
        });
        socket.on('data', bytes => { received += bytes.toString('utf8'); });
        socket.on('end', () => { ended = true; });
        socket.on('finish', () => { finished = true; });
        socket.once('close', hadError => {
          if (hadError || received !== 'q' || !ended || !finished ||
              socket.bytesRead !== 1 || socket.bytesWritten !== 1) {
            reject(new Error('node-net:echo-or-close-order')); return;
          }
          resolve('node-net:echo:pass');
        });
        return;
      }
      if (mode === 2) {
        const socket = new Socket();
        let denied: Error | undefined;
        socket.on('error', error => { denied = error; });
        socket.once('close', hadError => {
          if (!hadError || denied === undefined ||
              (denied as Error & {code?: string}).code !== 'EACCES') {
            reject(new Error('node-net:alternate-must-be-denied')); return;
          }
          resolve('node-net:denied:EACCES');
        });
        socket.connect({host: '127.0.0.1', port});
        return;
      }
      const primary = new Socket(), control = new Socket();
      let closed = 0, permitted = false;
      const complete = () => {
        if (++closed === 2)
          resolve(mode === 1 ? 'node-net:sibling:pass' : 'node-net:destroy:pass');
      };
      primary.on('error', reject); control.on('error', reject);
      primary.on('data', () => reject(new Error('node-net:primary-read-not-held')));
      primary.once('connect', () => control.connect(port, '127.0.0.1'));
      primary.once('close', hadError => {
        if (hadError || !permitted) { reject(new Error('node-net:primary-close')); return; }
        if (mode === 3) {
          // A real peer-visible marker after ordinary primary close. It is not
          // a claim that borrow ACK alone retired an IoCall/IoTransfer.
          control.write('a', error => {
            if (error) { reject(error); return; }
            control.destroy();
          });
        }
        if (mode !== 4) complete();
      });
      control.once('close', hadError => {
        if (hadError || !permitted) { reject(new Error('node-net:control-close')); return; }
        if (mode === 4) {
          // Only primary remains unclosed. No assertion, new call or cleanup
          // occurs after this resolution: the ORIGINAL export guard must fail.
          resolve('node-net:unclosed-root-must-not-escape');
        } else complete();
      });
      control.once('data', bytes => {
        if (permitted || bytes.length !== 1 || bytes[0] !== 112) {
          reject(new Error('node-net:real-peer-permit')); return;
        }
        permitted = true;
        control.pause(); // Keep the finite protocol to one control read; OutboundRequests8 counts connects, not WIT calls.
        if (mode === 1) {
          control.destroy();
          primary.write('s', error => {
            if (error) { reject(error); return; }
            primary.destroy();
          });
        } else if (mode === 3) primary.destroy();
        else control.destroy(); // Mode4 deliberately leaves primary open.
      });
      primary.connect({host: '127.0.0.1', port});
    });
  },
};
