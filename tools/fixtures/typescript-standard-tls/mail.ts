import {createTransport} from 'nodemailer';

async function send(mode: string, host: string, peer: string, port: number): Promise<string> {
  if (mode !== 'smtp' || peer !== 'mx.test') throw new TypeError('Expected the SMTP peer');
  const mail = createTransport({
    host, port, name: 'sender.test', secure: false, ignoreTLS: true,
    connectionTimeout: 2000, greetingTimeout: 2000, socketTimeout: 2000,
    disableFileAccess: true, disableUrlAccess: true,
  });
  try {
    const result = await mail.sendMail({
      from: 'a@sender.test', to: 'b@mx.test', subject: 'SDK', text: 'runtime-message',
    });
    if (result.accepted.length !== 1 || result.accepted[0] !== 'b@mx.test' || result.rejected.length)
      throw new Error('Unexpected SMTP envelope outcome');
    return result.response;
  } finally {
    mail.close();
  }
}

export async function exchange(mode: string, host: string, peer: string, port: number): Promise<string> {
  const prior = globalThis.setImmediate;
  const timer = globalThis.setTimeout;
  let entered = 0;
  let failed!: (message: string) => void;
  const result = new Promise<string>(resolve => { failed = resolve; });
  function record(callback: any) {
    return function(this: unknown, ...args: any[]) {
      entered += 1;
      try { return Reflect.apply(callback, this, args); }
      catch (e: any) { failed('callback ' + entered + ' ' + String(e).slice(0,200) + ' ' + String(e?.stack).slice(0,360)); }
    };
  }
  globalThis.setImmediate = ((cb: any, ...args: any[]) => prior(record(cb), ...args)) as typeof prior;
  globalThis.setTimeout = ((cb: any, ms?: number, ...args: any[]) => timer(record(cb), ms, ...args)) as typeof timer;
  try { return await Promise.race([send(mode, host, peer, port), result]); }
  finally { globalThis.setImmediate = prior; globalThis.setTimeout = timer; }
}
