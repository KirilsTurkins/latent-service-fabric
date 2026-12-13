// Compilers can discard an unused standard library binding from captured ESM. A
// live import requires an installed implementation or an explicit refusal.
import {readFile, realpath, stat} from 'node:fs/promises';
import {optimizeOptionalBuiltins} from './optimize_optional_builtins.mjs';
import {extname, isAbsolute, relative, resolve, sep} from 'node:path';
import {pathToFileURL} from 'node:url';

const names = new Set(['http', 'https', 'dns', 'net', 'tls', 'os', 'fs']);
const denied = new Set(['node:http', 'node:https', 'node:dns', 'node:os', 'node:fs', 'node:child_process']);
export const deniedNamespace = 'lsf-denied-node-operation';

export function optionalBuiltinImports(project, configuration, parserPath) {
  const sources = new Map(), considered = new Map();
  const unavailable = new Set();
  // Multi-transport ESM packages can bind optional backends at module load.
  // Only dependencies in the explicit TLS client profile get these refusals.
  const mayDeny = name => configuration.standardTlsProfile === 'lsf-node-tls-client-v1' && denied.has(name);
  const enabled = parserPath && configuration.moduleRoot &&
    configuration.runtimeProfile === 'spidermonkey-activation-promises-clocks-imports-v1';
  const moduleRoot = enabled && resolve(project, configuration.moduleRoot);
  const inside = (root, path) => {
    const name = relative(root, path);
    return name !== '' && name !== '..' && !name.startsWith('..' + sep) && !isAbsolute(name);
  };

  async function bindings(importer) {
    if (await realpath(importer) !== importer || (await stat(importer)).size > 4 * 1024 * 1024)
      return new Set();
    const {parse} = await import(pathToFileURL(parserPath));
    const source = await readFile(importer, 'utf8');
    const tree = parse(source, {ecmaVersion: 'latest', sourceType: 'module', allowHashBang: true});
    const bound = new Set(), sideEffects = new Set();
    for (const statement of tree.body) {
      if (statement.type !== 'ImportDeclaration') continue;
      const specifier = statement.source.value;
      if (!names.has(specifier.replace(/^node:/, '')) && !mayDeny(specifier)) continue;
      (statement.specifiers.length ? bound : sideEffects).add(specifier);
    }
    for (const name of sideEffects) bound.delete(name);
    return bound;
  }

  return {
    async resolve(args, refusal) {
      const name = args.path.replace(/^node:/, '');
      if (!enabled || (!names.has(name) && !mayDeny(args.path)) || args.namespace !== 'file' || args.kind !== 'import-statement' ||
          !['.mjs', '.js'].includes(extname(args.importer)) || !inside(project, moduleRoot) ||
          !inside(moduleRoot, args.importer)) return refusal;
      if (!sources.has(args.importer)) {
        if (sources.size >= 8192) throw new Error('typescript-optional-builtin-source-limit');
        sources.set(args.importer, bindings(args.importer));
      }
      if (!(await sources.get(args.importer)).has(args.path)) return refusal;
      if (mayDeny(args.path)) {
        unavailable.add(args.path);
        return {path: args.path, namespace: deniedNamespace, sideEffects: false};
      }
      const original = 'node:' + name;
      considered.set(original, refusal.errors[0]);
      return {path: original, external: true, sideEffects: false};
    },
    owns(key) {
      return key.startsWith(deniedNamespace + ':') && unavailable.has(key.slice(deniedNamespace.length + 1));
    },
    load({path}) {
      if (!unavailable.has(path)) throw new Error('unselected-node-refusal');
      const refusal = 'function refuse() { throw Object.assign(new Error(' +
        JSON.stringify('standard-runtime-module-not-installed:' + path) +
        '), {code:"ERR_LSF_UNSUPPORTED_OPERATION"}); }';
      return {contents: refusal + (path === 'node:child_process'
        ? 'export {refuse as spawn};'
        : 'export default new Proxy(Object.freeze(Object.create(null)), {get:refuse});')};
    },
    async finish(files, application, row, tool, guard, footer) {
      const imports = row.imports ?? [];
      const remaining = imports.filter(edge => considered.has(edge.path));
      function refuse(path) {
        const error = considered.get(path);
        throw new Error([error.text, ...(error.notes ?? []).map(note => note.text)].join('\n'));
      }
      let optimized;
      if (remaining.length) {
        if (!tool) refuse(remaining[0].path);
        const map = files.find(file => file.path === application.path + '.map');
        optimized = await optimizeOptionalBuiltins(tool, application, map, imports, considered, guard, footer);
        for (const edge of remaining) if (optimized.imports.has(edge.path)) refuse(edge.path);
        row.imports = imports.filter(edge => optimized.imports.has(edge.path));
      }
      const observation = considered.size ? {eliminatedNodeBuiltinImports: [...considered.keys()].sort()} : {};
      if (unavailable.size) observation.deniedNodeBuiltinImports = [...unavailable].sort();
      if (optimized) observation.optionalBuiltinOptimizer = '@rollup/wasm-node@4.70.0';
      return {optimized, observation};
    },
  };
}
