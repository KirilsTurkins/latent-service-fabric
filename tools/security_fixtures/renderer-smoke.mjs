import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

assert.equal(process.argv.length, 3);
const toolchain = resolve(process.argv[2]);
const locked = JSON.parse(await readFile(resolve(toolchain, 'package-lock.json'), 'utf8'));
const profile = JSON.parse(await readFile(new URL('../../examples/renderer-profile/profile.json', import.meta.url), 'utf8'));
assert.equal(process.versions.node, profile.nodeBuild);
assert.equal(profile.enableAot, false);
const recipe = JSON.parse(await readFile(new URL('../../examples/renderer-profile/package.json', import.meta.url), 'utf8'));
const expected = {
  '@angular/core': profile.angular,
  '@bytecodealliance/componentize-js': profile.componentizeJs,
  '@bytecodealliance/weval': recipe.overrides['@bytecodealliance/weval'],
};
for (const [name, version] of Object.entries(expected)) {
  assert.match(version, /^\d+\.\d+\.\d+$/);
  const entry = 'node_modules/' + name;
  assert.equal(locked.packages[entry].version, version);
  const installed = JSON.parse(await readFile(resolve(toolchain, entry, 'package.json'), 'utf8'));
  assert.equal(installed.name, name);
  assert.equal(installed.version, version);
}
const weval = await import(pathToFileURL(resolve(toolchain, 'node_modules/@bytecodealliance/weval/index.js')).href);
const {componentize, version} = await import(pathToFileURL(resolve(toolchain, 'node_modules/@bytecodealliance/componentize-js/src/componentize.js')).href);
assert.equal(typeof weval.default, 'function');
assert.equal(typeof componentize, 'function');
assert.equal(version, profile.componentizeJs);
console.log(JSON.stringify({fixture: 'renderer-extractor-remediation', node: process.version,
  angular: profile.angular, componentizeJs: version, weval: expected['@bytecodealliance/weval'],
  aot: false, validation: 'imports-only'}));
