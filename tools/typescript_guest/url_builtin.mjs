// The guest imports public Node names. Relative helpers resolve only within this compiler module.
import {readFile} from 'node:fs/promises';
const namespace = 'lsf-owned-node-url';
const files = new Map([
  ['node:url', 'node_url.mjs'], ['node:querystring', 'node_querystring.mjs'],
  ['./url_codec.mjs', 'url_codec.mjs'], ['./url_punycode.mjs', 'url_punycode.mjs'],
]);

export function urlBuiltin() {
  const sources = new Set();
  return {
    resolve(args) {
      if (['url', 'node:url', 'querystring', 'node:querystring'].includes(args.path)) {
        const path = args.path.startsWith('node:') ? args.path : 'node:' + args.path;
        return {path, namespace, sideEffects: false};
      }
      if (args.namespace === namespace && files.has(args.path))
        return {path: args.path, namespace, sideEffects: false};
    },
    async load(args) {
      const file = files.get(args.path);
      if (!file || args.namespace !== namespace) throw new Error('typescript-url-owned-input');
      sources.add(file);
      return {contents: await readFile(new URL(file, import.meta.url), 'utf8'), loader: 'js'};
    },
    owns(name) {
      return name.startsWith(namespace + ':') && sources.has(files.get(name.slice(namespace.length + 1)));
    },
    observation() {
      return sources.size ? {standardUrlSources: [...sources].sort()} : {};
    },
  };
}
