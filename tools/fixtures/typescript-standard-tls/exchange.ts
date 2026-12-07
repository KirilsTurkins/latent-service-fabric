import { connect as tlsConnect } from 'node:tls';
import type { ConnectionOptions } from 'node:tls';
import { Socket } from 'node:net';

export function exchange(mode: string, host: string, peer: string, port: number): Promise<string> {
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
    const tcp = new Socket({allowHalfOpen: true});
    let prefix = '';
    function reply(chunk: Uint8Array) {
      for (const byte of chunk) prefix += String.fromCharCode(byte);
      if (prefix.length > 3) { tcp.destroy(new Error('Invalid STARTTLS response')); return; }
      if (prefix === 'OK\n') {
        tcp.pause(); tcp.off('data', reply); tcp.off('error', reject);
        handshake({socket: tcp});
      }
    }
    tcp.once('error', reject);
    tcp.on('data', reply);
    tcp.connect({host, port}, () => tcp.write('STARTTLS\n'));
  });
}
