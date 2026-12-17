import {createTransport} from 'nodemailer';

export async function exchange(mode: string, host: string, peer: string, port: number): Promise<string> {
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
