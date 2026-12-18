import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {promisify} from 'node:util';
import {Compilation, rspack, sources} from '@rspack/core';
import repositoryContent from '../plugins/repository-content.mjs';

test('production chunks preserve the complete digest in a released documentation link', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'lsf-site-snapshot-link-'));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  const digest = 'beba75fcf25b125425e0a79ee90ae317dbfbe42e31410f6b6f111040b52fc18f';
  const url = `/content-assets/0.1.0-alpha.5/${digest}/package-delivery.svg`;
  const chunkHash = digest.slice(24, 32);
  fs.writeFileSync(path.join(root, 'entry.js'), `export default ${JSON.stringify(url)};`);
  const site = repositoryContent({}, {}, {manifest: {}});
  const compiler = rspack({
    context: root,
    mode: 'production',
    devtool: false,
    entry: './entry.js',
    output: {path: path.join(root, 'dist'), filename: 'page.[contenthash:8].js', library: {type: 'commonjs2'}},
    optimization: {...site.configureWebpack().optimization, minimize: false},
    plugins: [{
      apply(bundler) {
        bundler.hooks.thisCompilation.tap('SnapshotLinkFixture', compilation => {
          compilation.hooks.processAssets.tap({
            name: 'SnapshotLinkFixture', stage: Compilation.PROCESS_ASSETS_STAGE_ADDITIONAL,
          }, () => {
            compilation.emitAsset(`other.${chunkHash}.js`, new sources.RawSource('module.exports = 7;'),
              {contenthash: chunkHash});
          });
        });
      },
    }],
  });
  try {
    const stats = await promisify(compiler.run.bind(compiler))();
    assert.equal(stats.hasErrors(), false, stats.toString({errors: true}));
    const output = compiler.options.output.path;
    const filename = fs.readdirSync(output).find(name => /^page\.[a-f0-9]{8}\.js$/.test(name));
    assert.ok(filename);
    assert.ok(fs.readFileSync(path.join(output, filename), 'utf8').includes(url));
  } finally {
    await promisify(compiler.close.bind(compiler))();
  }
});
