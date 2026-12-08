// node regenerate.mjs <upstream checkout> <installed SDK frontend> <new output.mjs>
import {createHash} from 'node:crypto';
import {readFile, realpath, writeFile} from 'node:fs/promises';
import {join, relative, resolve, sep} from 'node:path';
import {pathToFileURL} from 'node:url';

const [upstream, frontend, output] = process.argv.slice(2);
const pin = JSON.parse(await readFile(new URL('./sources.json', import.meta.url), 'utf8'));
const root = await realpath(upstream);
const esbuild = await import(pathToFileURL(resolve(frontend, 'node_modules/esbuild/lib/main.js')));
if (esbuild.version !== pin.esbuild) throw new Error('inspect-compiler-version');

function replace(source, old, updated) {
  if (source.split(old).length !== 2) throw new Error('inspect-platform-adapter-source');
  return source.replace(old, updated);
}

const seen = new Set();
const result = await esbuild.build({
  absWorkingDir: root, stdin: {resolveDir: root, sourcefile: 'node-inspect-entry.mjs',
    contents: "import lib from './src/inspect.js'; export const {format,formatWithOptions,inspect} = lib;"},
  bundle: true, format: 'esm', platform: 'neutral', target: 'es2022',
  write: false, charset: 'utf8', legalComments: 'inline', outfile: 'inspect.mjs',
  plugins: [{name: 'authenticated-node-inspect', setup(builder) {
    builder.onLoad({filter: /[.]js$/}, async args => {
      const file = await realpath(args.path);
      const name = relative(root, file).split(sep).join('/');
      const bytes = await readFile(file);
      if (file !== args.path || !Object.hasOwn(pin.originalSha256, name) ||
          createHash('sha256').update(bytes).digest('hex') !== pin.originalSha256[name])
        throw new Error('inspect-original-source:' + name);
      seen.add(name);
      let source = bytes.toString('utf8');
      if (name === 'src/util.js') {
        source = replace(source, 'getPromiseDetails() { return [kPending, undefined]; }',
          "getPromiseDetails() { throw new TypeError('ERR_LSF_INSPECT_PROMISE_STATE'); }");
        source = replace(source, 'return [[], false];',
          "throw new TypeError('ERR_LSF_INSPECT_ITERATOR_STATE');");
      }
      if (name === 'src/primordials.js') {
        source = replace(source, '\n  eval,\n', '\n');
        source = replace(source, '  copyPropsRenamed(globalThis[name], primordials, name);',
          '  if (globalThis[name] !== undefined) copyPropsRenamed(globalThis[name], primordials, name);');
        for (const intrinsic of ['FinalizationRegistry', 'WeakRef']) {
          const assignment = 'primordials.Safe' + intrinsic + ' = makeSafe(';
          source = replace(source, assignment, 'if (' + intrinsic + ') ' + assignment);
        }
      }
      if (name === 'src/inspect.js') {
        source = replace(source, 'workingDirectory = process.cwd();', 'return undefined;');
      }
      return {contents: source, loader: 'js', resolveDir: resolve(file, '..')};
    });
  }}],
});
const license = await readFile(join(root, 'LICENSE'));
if (createHash('sha256').update(license).digest('hex') !== pin.originalSha256.LICENSE ||
    Object.keys(pin.originalSha256).some(name => name !== 'LICENSE' && !seen.has(name)))
  throw new Error('inspect-original-closure');
await writeFile(output, result.outputFiles[0].contents, {flag: 'wx'});
