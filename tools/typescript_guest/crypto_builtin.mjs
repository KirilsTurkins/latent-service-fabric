import {createHash} from 'node:crypto';
import {readFile, realpath} from 'node:fs/promises';
import {resolve} from 'node:path';

const namespace = 'lsf-owned-node-crypto';
const entropy = 'lsf-internal:crypto-entropy';
const publicName = 'node:crypto';

export function cryptoBuiltin(modules, source, pins, enabled, hasRandom) {
  const sources = new Set();
  const owned = path => ({path, namespace, sideEffects: false});
  return {
    resolve(args) {
      if (enabled && (args.path === publicName || args.path === 'crypto')) return owned(publicName);
      if (args.path === entropy) {
        return args.namespace === namespace && args.importer === publicName ? owned(entropy) :
          {errors: [{text: 'compiler-private-crypto-entropy'}]};
      }
      if (args.namespace !== namespace) return;
      if (args.path === '@noble/hashes/crypto' && args.importer === 'utils.js') return owned('pure-primitives');
      if (args.path.startsWith('@noble/hashes/') && args.importer === publicName) {
        const name = args.path.slice('@noble/hashes/'.length) + '.js';
        if (Object.hasOwn(pins.files, name)) return owned(name);
      }
      if (args.path.startsWith('./') && Object.hasOwn(pins.files, args.importer)) {
        const name = args.path.slice(2);
        if (Object.hasOwn(pins.files, name)) return owned(name);
      }
      if ([publicName, entropy].includes(args.importer) &&
          ['node:buffer', 'node:stream', 'latent:random/random@0.1.0'].includes(args.path)) return;
      return {errors: [{text: 'typescript-crypto-source-import:' + args.path}]};
    },
    async load(args) {
      if (args.namespace !== namespace) throw new Error('typescript-crypto-compiler-namespace');
      if (args.path === publicName) return {contents: source, loader: 'js'};
      if (args.path === 'pure-primitives') return {contents: 'export const crypto = undefined;', loader: 'js'};
      if (args.path === entropy) {
        const provider = hasRandom ? "import {bytes} from 'latent:random/random@0.1.0';" : '';
        const draw = hasRandom ? 'return bytes(size);' :
          "throw Object.assign(new Error('Cryptographic entropy requires a random grant'), {code:'ERR_LSF_RANDOM_UNAVAILABLE'});";
        return {contents: provider + '\nexport function draw(size) {\n' +
          "if (__lsfSnapshotActive) throw new Error('snapshot-time-entropy-observation-unsupported');\n" +
          draw + '\n}', loader: 'js'};
      }
      if (!Object.hasOwn(pins.files, args.path)) throw new Error('typescript-crypto-source-identity');
      const path = resolve(modules, '@noble/hashes/esm', args.path);
      if (await realpath(path) !== path) throw new Error('typescript-crypto-source-link');
      const raw = await readFile(path);
      if (raw.length > 65536 || createHash('sha256').update(raw).digest('hex') !== pins.files[args.path])
        throw new Error('typescript-crypto-original-source-drift:' + args.path);
      sources.add(args.path);
      return {contents: raw, loader: 'js'};
    },
    owns(name) {
      if (!name.startsWith(namespace + ':')) return false;
      const path = name.slice(namespace.length + 1);
      return [publicName, entropy, 'pure-primitives'].includes(path) || sources.has(path);
    },
    observation(meta) {
      if (!Object.hasOwn(meta.inputs, namespace + ':' + publicName)) return {};
      return {standardCryptoSources: Object.fromEntries([...sources].sort().map(key => [key, pins.files[key]])),
        standardCryptoEntropy: hasRandom};
    },
  };
}
