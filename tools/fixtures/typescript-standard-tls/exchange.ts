import { connect as tlsConnect } from 'node:tls';
import type { ConnectionOptions } from 'node:tls';
import { createConnection } from 'node:net';
import {parse as parseMailUrl, resolve as resolveMailUrl} from 'nodemailer/lib/shared/url.js';
import {normalizeDomain} from 'nodemailer/lib/shared';
import nodeUrl, {URL, URLSearchParams} from 'node:url';
import querystring from 'querystring';
import {randomBytes, randomUUID} from 'node:crypto';
import {createTransport} from 'nodemailer';

async function deliver(host: string, port: number): Promise<string> {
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

export function exchange(mode: string, host: string, peer: string, port: number): Promise<string> {
  if (mode === 'smtp') return deliver(host, port);
  // Use the published mail client's address parser to select the actual peer.
  if (randomBytes(8).length !== 8 || !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(randomUUID()))
    throw new Error('Random provider did not return the required mail identity');
  const link = parseMailUrl('smtp://' + host + ':' + port + '/?tls=' + encodeURIComponent(peer), true);
  const target = new URL(resolveMailUrl('https://mail.example.test/config/', '../delivery?mode=' + mode));
  const parsed = nodeUrl.parse('/delivery?tag=one&tag=two', true);
  const query = querystring.parse(querystring.stringify({tag: ['one', 'two'], name: 'caf\u00e9'}));
  const unicode = nodeUrl.domainToUnicode(nodeUrl.domainToASCII('b\u00fccher.example'));
  const ascii = normalizeDomain('b\u00fccher.example', false);
  const parameters = new URLSearchParams(target.search);
  if (link.hostname !== host || Number(link.port) !== port || typeof link.query !== 'object' ||
      link.query === null || link.query.tls !== peer ||
      nodeUrl.urlToHttpOptions(target).path !== '/delivery?mode=' + mode || parameters.get('mode') !== mode ||
      typeof parsed.query !== 'object' || parsed.query === null || !Array.isArray(parsed.query.tag) || parsed.query.tag.join(',') !== 'one,two' ||
      !Array.isArray(query.tag) || query.tag.join(',') !== 'one,two' || query.name !== 'caf\u00e9' ||
      ascii !== 'xn--bcher-kva.example' || normalizeDomain(ascii, true) !== unicode ||
      unicode !== 'b\u00fccher.example') throw new Error('Mail client URL and query processing failed');
  host = link.hostname;
  port = Number(link.port);
  peer = link.query.tls;
  return new Promise((resolve, reject) => {
    function handshake(options: ConnectionOptions) {
      const version = mode === 'direct' ? 'TLSv1.3' : 'TLSv1.2';
      const socket = tlsConnect({...options, servername: peer, minVersion: version, maxVersion: version});
      let response = '', result = '';
      socket.once('secureConnect', () => socket.write('ping\n'));
      socket.on('data', chunk => {
        response += chunk.toString('utf8');
        if (response.length > 5) { socket.destroy(new Error('Oversized TLS response')); return; }
        if (response === 'pong\n') {
          result = socket.getProtocol() + ':pong';
          socket.end();
        }
      });
      socket.on('error', (error: Error & {code?: string}) => {
        if (error.code === 'ERR_TLS_CERT_ALTNAME_INVALID' || error.code === 'ERR_TLS_HANDSHAKE_FAILED')
          result = 'TLS peer rejected';
        else reject(error);
      });
      socket.once('close', () => result ? resolve(result) : reject(new Error('Closed before TLS exchange')));
    }
    if (mode === 'direct') { handshake({host, port}); return; }
    const tcp = createConnection({host, port, allowHalfOpen: true, timeout: 2000});
    tcp.once('timeout', () => tcp.destroy(new Error('STARTTLS greeting timed out')));
    let prefix = '';
    function reply(chunk: Uint8Array) {
      for (const byte of chunk) prefix += String.fromCharCode(byte);
      if (prefix.length > 3) { tcp.destroy(new Error('Invalid STARTTLS response')); return; }
      if (prefix === 'OK\n') {
        tcp.setTimeout(0); tcp.pause(); tcp.off('data', reply); tcp.off('error', reject);
        handshake({socket: tcp});
      }
    }
    tcp.once('error', reject);
    tcp.on('data', reply);
    tcp.once('connect', () => tcp.write('STARTTLS\n'));
  });
}
