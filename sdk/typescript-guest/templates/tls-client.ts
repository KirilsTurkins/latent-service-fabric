import type * as Contract from '../generated/interfaces/examples-tcp-client-api.js';
import { connect } from 'node:tls';

export const api: typeof Contract = {
  async echoByte(host, port, value) {
    return new Promise<boolean>((resolve, reject) => {
      const socket = connect({host, port, servername: host});
      let received = 0, matched = false;
      socket.once('error', reject);
      socket.once('secureConnect', () => socket.write(Uint8Array.of(value)));
      socket.on('data', chunk => {
        received += chunk.length;
        if (received > 1) { socket.destroy(new Error('Expected one echo byte')); return; }
        matched = chunk[0] === value;
        socket.end();
      });
      socket.once('close', () => resolve(matched));
    });
  },
};
