import { createHash } from 'node:crypto';
import { readFile, realpath } from 'node:fs/promises';
import { posix, resolve } from 'node:path';

export const STREAM_PROFILE = 'lsf-node-byte-transforms-v1';
const namespace = 'lsf-owned-node-stream';
const streams = 'readable-stream/lib/stream.js';
const emitter = 'events/events.js';
const publicStream = 'public-stream', publicEvents = 'public-events';
const esmPromises = 'public-stream-promises', cjsPromises = 'public-stream-promises-commonjs';
const ticks = 'private-next-tick', abort = 'private-abort';
const dependencies = new Map([
  ['events', emitter], ['process/', ticks], ['abort-controller', abort],
  ['string_decoder/', 'string_decoder/lib/string_decoder.js'], ['safe-buffer', 'safe-buffer/index.js'],
]);

export function streamBuiltin(modules, pins, tickSource, transformSource, enabled) {
  const selected = new Set(), observed = new Set();
  const owned = path => ({path, namespace});
  const refused = text => ({errors: [{text}]});
  return {
    resolve(args) {
      if (args.namespace === namespace) {
        if ((args.importer === esmPromises || args.importer === cjsPromises) && args.path === publicStream)
          return owned(publicStream);
        if (args.importer === publicStream && args.path === streams) return owned(streams);
        if (args.importer === publicEvents && args.path === emitter) return owned(emitter);
        if (args.path === 'buffer' || args.path === 'node:buffer') return undefined; // Reuse the public, compiler-owned Buffer.
        if (dependencies.has(args.path)) return owned(dependencies.get(args.path));
        if (args.path.startsWith('.')) {
          const file = posix.normalize(posix.join(posix.dirname(args.importer), args.path));
          const candidate = file.endsWith('.js') ? file : file + '.js';
          if (Object.hasOwn(pins, candidate)) return owned(candidate);
        }
        return refused('unreviewed-node-stream-runtime-import:' + args.path);
      }
      if (!enabled) return undefined;
      if (args.path === 'events' || args.path === 'node:events') {
        selected.add('node:events');
        return owned(args.kind.startsWith('require') ? emitter : publicEvents);
      }
      if (args.path === 'node:stream/promises' || args.path === 'stream/promises') {
        selected.add('node:stream/promises');
        return owned(args.kind.startsWith('require') ? cjsPromises : esmPromises);
      }
      if (args.path === 'node:stream' || args.path === 'stream') {
        if (args.kind !== 'import-statement') return refused('node-byte-transform-requires-named-esm-import');
        selected.add('node:stream');
        return owned(publicStream);
      }
    },
    async load(args) {
      if (args.namespace !== namespace) throw new Error('compiler-owned-stream-module-identity');
      if (args.path === publicStream) return {loader: 'js', contents: transformSource};
      if (args.path === esmPromises) return {loader: 'js', contents:
        'import {promises} from ' + JSON.stringify(publicStream) + '; export default promises; export const {finished, pipeline} = promises;'};
      if (args.path === cjsPromises) return {loader: 'js', contents:
        'module.exports = require(' + JSON.stringify(publicStream) + ').promises;'};
      if (args.path === publicEvents) return {loader: 'js', contents:
        'import Emitter from ' + JSON.stringify(emitter) + '; export default Emitter; export const {EventEmitter, once} = Emitter;'};
      if (args.path === ticks) return {loader: 'js', contents: tickSource};
      if (args.path === abort) return {loader: 'js', contents: 'export const {AbortController, AbortSignal} = globalThis;'};
      if (!Object.hasOwn(pins, args.path)) throw new Error('compiler-owned-stream-input-missing');
      const path = resolve(modules, args.path);
      if (await realpath(path) !== path) throw new Error('compiler-owned-stream-input-link');
      const raw = await readFile(path);
      if (raw.length > 128 * 1024 || createHash('sha256').update(raw).digest('hex') !== pins[args.path])
        throw new Error('compiler-owned-stream-source-drift:' + args.path);
      observed.add(args.path);
      return {contents: raw, loader: 'js'};
    },
    owns(name) {
      if (!name.startsWith(namespace + ':')) return false;
      const key = name.slice(namespace.length + 1);
      if (!observed.has(key) && ![publicEvents, publicStream, esmPromises, cjsPromises, ticks, abort].includes(key))
        throw new Error('compiler-owned-stream-metafile-identity');
      return true;
    },
    observation() {
      if (!selected.size) return {};
      const sources = [...observed].sort();
      const expected = selected.has('node:stream') || selected.has('node:stream/promises') ? Object.keys(pins).sort() : [emitter];
      if (JSON.stringify(sources) !== JSON.stringify(expected)) throw new Error('node-stream-source-closure-drift');
      return {standardStreamsProfile: STREAM_PROFILE, standardStreamsModules: [...selected].sort(),
        standardStreamsSources: Object.fromEntries(sources.map(name => [name, pins[name]]))};
    },
  };
}
