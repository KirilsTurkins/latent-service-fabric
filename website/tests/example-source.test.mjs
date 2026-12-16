import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import {parseMetadata, readSchema} from '../plugins/examples/schema.mjs';
import {extractRegions} from '../plugins/examples/regions.mjs';

const root = new URL('../../', import.meta.url);
test('the actual Rust guest registration selects its maintained implementation, not a copied program', () => {
  const registry = parseMetadata(fs.readFileSync(new URL('examples/guides/registry.json', root), 'utf8'), readSchema('registry'));
  const registration = 'examples/guides/rust-echo/example.json';
  assert.ok(registry.scenarios.includes(registration));
  const scenario = parseMetadata(fs.readFileSync(new URL(registration, root), 'utf8'), readSchema('scenario'));
  assert.equal(scenario.id, 'guest/rust-echo'); assert.equal(scenario.target, 'guest');
  const [variant] = scenario.variants;
  assert.equal(variant.kind, 'maintained'); assert.equal(variant.language, 'rust');
  assert.equal(variant.validation.evidence, null, 'Do not invent matching runtime evidence');
  const regions = extractRegions(fs.readFileSync(new URL(variant.source, root), 'utf8'));
  assert.deepEqual(variant.regions, ['echo']);
  assert.match(regions.get('echo').code, /^impl Guest for EchoCapsule/);
  assert.match(regions.get('echo').code, /result\.map_err/);
});

test('Order Draft guest, edit and recovery guides select all six maintained sources and complete regions', () => {
  const read = path => fs.readFileSync(new URL(path, root), 'utf8');
  const registry = parseMetadata(read('examples/guides/registry.json'), readSchema('registry'));
  for (const [id, names] of [
    ['guest/order-draft', ['order-draft']],
    ['client/order-draft-edit', ['edit-order-draft']],
    ['client/order-draft-recovery', ['recover-order-draft', 'query-order-draft']]
  ]) {
    const guide = id === 'client/order-draft-edit' ? 'docs/learn/call-a-stateful-capsule.mdx' : 'docs/learn/recover-a-draft.mdx';
    const path = `examples/guides/${id.split('/')[1]}/example.json`;
    assert.ok(registry.scenarios.includes(path));
    const scenario = parseMetadata(read(path), readSchema('scenario'));
    assert.equal(scenario.id, id);
    assert.deepEqual(scenario.variants.map(item => item.language).sort(), ['c', 'csharp', 'go', 'java', 'rust', 'typescript']);
    for (const variant of scenario.variants) {
      assert.equal(variant.kind, 'maintained');
      assert.equal(variant.validation.instructions, guide);
      assert.deepEqual(variant.regions, names);
      const regions = extractRegions(read(variant.source));
      for (const name of names) {
        assert.ok(regions.get(name)?.code.trim(), `${variant.source} missing ${name}`);
        assert.ok(read(guide).includes(`example="${id}" region="${name}"`));
      }
    }
  }
});
