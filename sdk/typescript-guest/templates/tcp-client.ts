import type * as Contract from '../generated/interfaces/examples-tcp-client-api.js';
import { Socket } from 'node:net';

export const api: typeof Contract = {
  async echoByte(host, port, value) {
    return new Promise<boolean>((resolve, reject) => {
      const socket = new Socket();
      let received = 0;
      let matches = false;
      socket.once('error', reject);
      socket.on('data', chunk => {
        received += chunk.length;
        matches = received === 1 && chunk[0] === value;
        if (!matches) socket.destroy();
      });
      socket.once('close', () => resolve(matches));
      socket.connect({host, port}, () => socket.end(Uint8Array.of(value)));
    });
  },
};
