import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const read = name => JSON.parse(fs.readFileSync(path.join(root, name), 'utf8'));
const website = read('package.json');
const toolchain = read('toolchain/package.json');
const lock = read('toolchain/package-lock.json');
const source = read('toolchain/source.json');
const npmVersion = source.base.version;
assert.equal(toolchain.dependencies.npm, lock.packages['node_modules/npm'].resolved);
assert.equal(lock.packages['node_modules/npm'].version, npmVersion);
assert.equal(npmVersion, website.engines.npm);
assert.equal(website.packageManager, `npm@${npmVersion}`);
assert.equal(read('content/toolchain.json').npm, npmVersion);
for (const patch of source.patches) {
  const installed = read(`toolchain/node_modules/npm/node_modules/${patch.name}/package.json`);
  assert.equal(installed.name, patch.name);
  assert.equal(installed.version, patch.version);
}
assert.ok(Object.keys(lock.packages).length > 1 && Object.keys(lock.packages).length <= 300);
let packages = 0;
for (const [location, expected] of Object.entries(lock.packages)) {
  if (!location) continue;
  assert.match(location, /^node_modules\/(?:[A-Za-z0-9@._-]+\/)*[A-Za-z0-9@._-]+$/);
  assert.ok(location.split('/').every(part => part !== '.' && part !== '..'));
  const actual = read(`toolchain/${location}/package.json`);
  assert.equal(actual.version, expected.version, `Installed package manager dependency differs: ${location}`);
  packages++;
}
const npmRoot = path.join(root, 'toolchain/node_modules/npm');
const npmRequire = createRequire(path.join(npmRoot, 'package.json'));
const semver = npmRequire('semver');
// Only these two replacement packages still declare glob 14. Check their
// upstream ranges and the exact installed override independently.
const globConsumers = new Map([
  ['@npmcli/map-workspaces', '^14.0.5'],
  ['@npmcli/package-json', '^14.0.3'],
]);
for (const pin of source.patches) {
  const local = createRequire(path.join(npmRoot, 'node_modules', pin.name, 'package.json'));
  for (const [dependency, range] of Object.entries(pin.dependencies)) {
    const target = read(`toolchain/node_modules/npm/node_modules/${dependency}/package.json`);
    let required = range;
    if (dependency === 'glob') {
      assert.equal(globConsumers.get(pin.name), range);
      globConsumers.delete(pin.name);
      required = toolchain.overrides.glob;
      assert.equal(target.version, required);
    }
    assert.ok(semver.satisfies(target.version, required), `Unexpected dependency version: ${pin.name} -> ${dependency}`);
    assert.equal(fs.realpathSync(local.resolve(dependency)), fs.realpathSync(npmRequire.resolve(dependency)),
      `Unexpected dependency path: ${pin.name} -> ${dependency}`);
  }
}
assert.equal(globConsumers.size, 0, 'Missing bundled glob consumer');
for (const [consumer, dependency] of [['socks', 'ip-address'], ['minimatch', 'brace-expansion'], ['brace-expansion', 'balanced-match'],
  ['@npmcli/query', 'postcss-selector-parser'], ['postcss-selector-parser', 'util-deprecate']]) {
  const consumerRequire = createRequire(npmRequire.resolve(consumer));
  assert.equal(fs.realpathSync(consumerRequire.resolve(dependency)), fs.realpathSync(npmRequire.resolve(dependency)),
    `Unexpected bundled dependency resolution: ${consumer} -> ${dependency}`);
}
assert.equal(read('toolchain/node_modules/npm/node_modules/balanced-match/package.json').version, '4.0.4');
for (const obsolete of ['cssesc', '@isaacs/fs-minipass', 'chownr', 'yallist']) {
  assert.equal(fs.existsSync(path.join(npmRoot, 'node_modules', obsolete)), false);
}
assert.equal(read('toolchain/node_modules/npm/node_modules/util-deprecate/package.json').version, '1.0.2');
console.log(JSON.stringify({npm: npmVersion, distribution: source.profile, verifiedInstalledPackages: packages}));
