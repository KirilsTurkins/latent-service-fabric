// SPDX-License-Identifier: Apache-2.0
import {once} from 'node:events';
import {createServer} from 'node:net';
import {pathToFileURL} from 'node:url';

const {api} = await import(pathToFileURL(process.argv[2]).href);
const results = {};
for (const [mode, label] of [[15, 'end'], [16, 'detach'], [17, 'retained'], [18, 'disposed']]) {
  const server = createServer();
  const ready = once(server, 'listening');
  server.listen(0, '127.0.0.1');
  await ready;
  let peerConnections = 0, acknowledgement = null;
  const peer = new Promise((resolve, reject) => {
    server.on('connection', socket => {
      ++peerConnections;
      socket.on('error', reject);
      socket.once('close', resolve);
      socket.on('data', bytes => {
        if (mode === 18 || bytes.length !== 1 || bytes[0] !== 110 || acknowledgement !== null) {
          reject(new Error('Unexpected socket pipe acknowledgement'));
          socket.destroy();
          return;
        }
        acknowledgement = bytes[0];
        socket.end('b');
      });
      socket.write(mode === 18 ? 'x' : 'a');
    });
  });
  const [guestResult] = await Promise.all([api.run(mode, server.address().port), peer]);
  await new Promise(resolve => server.close(resolve));
  results[label] = {guestResult, acknowledgement, peerConnections};
}
console.log(JSON.stringify(results));
