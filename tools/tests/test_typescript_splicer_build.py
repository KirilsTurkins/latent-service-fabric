"""Source-splicer compiler ownership controls; real Cargo/JCO runs in CI."""
import ast
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.rust_capsule_project import ROOT
from tools.typescript_guest import splicer_build as owner


class SplicerBuildInputs(unittest.TestCase):
    def compiler(self, root):
        tools = root/'tools'; tools.mkdir()
        for name in ('package.json','package-lock.json'):
            shutil.copyfile(ROOT/'sdk/typescript-guest/tools'/name,tools/name)
        (tools/'node_modules/transitive').mkdir(parents=True)
        (tools/'node_modules/transitive/original.js').write_bytes(b'original')
        return tools

    def test_every_transitive_byte_is_rechecked_including_equal_size_tampering(self):
        with tempfile.TemporaryDirectory() as name:
            tools = self.compiler(Path(name))
            before = owner.compiler_inventory(tools)
            path = tools/'node_modules/transitive/original.js'
            path.write_bytes(b'changed!')
            self.assertNotEqual(owner.compiler_inventory(tools),before)
            self.assertEqual(before['bytes'],8)
            self.assertEqual(before['files'][0]['path'],'node_modules/transitive/original.js')

    def test_original_manifest_and_lock_must_match_before_build(self):
        for selected in ('package.json','package-lock.json'):
            with self.subTest(selected=selected), tempfile.TemporaryDirectory() as name:
                tools = self.compiler(Path(name))
                (tools/selected).write_bytes(b'{}')
                with self.assertRaisesRegex(ValueError,'original-compiler-lock-differs'):
                    owner.compiler_inventory(tools)

    def test_removed_and_added_transitive_inputs_change_complete_inventory(self):
        with tempfile.TemporaryDirectory() as name:
            tools = self.compiler(Path(name))
            before = owner.compiler_inventory(tools)
            (tools/'node_modules/transitive/added.js').write_bytes(b'new')
            self.assertNotEqual(owner.compiler_inventory(tools),before)
            (tools/'node_modules/transitive/original.js').unlink()
            self.assertNotEqual(owner.compiler_inventory(tools),before)

    def test_transpilation_receipt_binds_success_and_every_actual_product(self):
        with tempfile.TemporaryDirectory() as name:
            output = Path(name)
            (output/'transpile.command.json').write_text(json.dumps({'command':['node','jco','transpile']}))
            (output/'transpile.result.json').write_text(json.dumps({'returncode':0}))
            files = {'spidermonkey-embedding-splicer.js':b'original JS',
                     'spidermonkey-embedding-splicer.core.wasm':b'\0asm\x01\0\0\0'}
            before = owner.transpilation_receipt(output,files)
            self.assertEqual(before['result']['returncode'],0)
            files['spidermonkey-embedding-splicer.js'] = b'changed JS'
            self.assertNotEqual(before,owner.transpilation_receipt(output,files))
            (output/'transpile.result.json').write_text(json.dumps({'returncode':1}))
            with self.assertRaisesRegex(ValueError,'successful-transpilation-required'):
                owner.transpilation_receipt(output,files)


class SplicerWitHandoff(unittest.TestCase):
    def test_source_splicer_uses_wit_text_without_filesystem_preopens(self):
        node = shutil.which('node')
        self.assertIsNotNone(node, 'The pinned Node host is required for this source control')
        # Execute the actual narrow adapter hook, not a duplicate implementation.
        # Its Python reference must make the identical WIT handoff. No npm
        # installation or WASI filesystem preopens are needed for this control.
        tree = ast.parse((ROOT/'tools/typescript_guest/import_profile.py').read_text(encoding='utf-8'))
        adapter = next(node for node in tree.body
                       if isinstance(node, ast.FunctionDef) and node.name == 'componentizer_adapter')
        anchors = next(node.value for node in adapter.body if isinstance(node, ast.Assign)
                       and any(isinstance(target, ast.Name) and target.id == 'anchors' for target in node.targets))
        reference, = [after.decode() for before, after in ast.literal_eval(anchors)
                      if b'await createSplicer(' in before]
        script = r"""
import assert from 'node:assert/strict';
import {readFile, writeFile} from 'node:fs/promises';
import {join} from 'node:path';
const [adapter, temporary, reference] = process.argv.slice(1);
const source = await readFile(adapter, 'utf8');
const hooks = [...source.matchAll(/adapted = adapted\.replace\(selectionAnchor, `([\s\S]*?)`\);/g)];
assert.equal(hooks.length, 1);
assert.equal(hooks[0][1], reference);
const AsyncFunction = Object.getPrototypeOf(async function() {}).constructor;
const select = new AsyncFunction('opts', 'witWorld', 'witPath', 'readFile', hooks[0][1] +
  '\nreturn {splicer, witWorld, splicerWitPath};');
const splicer = {spliceBindings() {}, stubWasi() {}};
const opts = {lsfSplicer: splicer};
const wit = 'package test:closed@1.0.0;\n' +
  '// Preserve Unicode and all canonical dependency packages: caf\u00e9.\n' +
  'world service { import test:dependency/api@1.0.0; }\n' +
  'package test:dependency@1.0.0 { interface api { run: func(); } }\n';
const path = join(temporary, 'projected wit \u00e9.wit');
await writeFile(path, wit, 'utf8');
for (const missing of [undefined, null]) {
  const selected = await select(opts, missing, path, readFile);
  assert.equal(selected.splicer, splicer);
  assert.equal(selected.witWorld, wit);
  assert.equal(selected.splicerWitPath, undefined);
}
const unavailable = join(temporary, 'missing.wit');
const noRead = () => { throw new Error('unexpected-filesystem-read'); };
for (const inline of [wit, '']) {
  const selected = await select(opts, inline, unavailable, noRead);
  assert.equal(selected.witWorld, inline);
  assert.equal(selected.splicerWitPath, undefined);
}
await assert.rejects(select(opts, undefined, unavailable, readFile), {code: 'ENOENT'});
for (const invalid of [undefined, null, {}, {spliceBindings() {}}, {stubWasi() {}}]) {
  await assert.rejects(select({lsfSplicer: invalid}, undefined, unavailable, noRead),
    /source-built-splicer-callable-export-required/);
}
"""
        with tempfile.TemporaryDirectory() as name:
            completed = subprocess.run([node, '--input-type=module', '-e', script,
                str(ROOT/'tools/typescript_guest/componentize.mjs'), name, reference],
                capture_output=True, text=True, timeout=20)
            self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == '__main__': unittest.main()
