// SPDX-License-Identifier: Elastic-2.0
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
const closingPeer = createServer();
const listening = once(closingPeer, 'listening');
closingPeer.listen(0, '127.0.0.1');
await listening;
let connections = 0;
const wire = new Promise((resolve, reject) => {
  closingPeer.on('connection', socket => {
    ++connections;
    const chunks = [];
    socket.on('error', reject);
    socket.on('data', chunk => chunks.push(chunk));
    socket.once('end', () => resolve(Buffer.concat(chunks)));
  });
});
const [guestResult, bytes] = await Promise.all([api.run(19, closingPeer.address().port), wire]);
await new Promise(resolve => closingPeer.close(resolve));
if (bytes.toString() !== 'first-second') throw new Error('Unexpected bytes before the graceful socket close');
results.gracefulWrites = {guestResult, peerConnections: connections, peerBytes: bytes.length};
console.log(JSON.stringify(results));
