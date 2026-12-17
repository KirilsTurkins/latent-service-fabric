"""Exercise the guest POSIX path implementation and its compiler material."""
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest

from tools.rust_capsule_project import ROOT, digest, read_file, read_json
from tools.typescript_guest import path_profile as profile


class NodeLexicalPath(unittest.TestCase):
    def test_normalization_dotfiles_suffixes_and_guest_bounds(self):
        node = shutil.which('node')
        self.assertIsNotNone(node)
        script = """import assert from 'node:assert/strict';
import {posix as expected} from 'node:path';
import actual from MODULE;
const paths = ['', '/', '//', '///', '..', '...', '/./../', '/Żółć/.tekst', '//one//two.txt///'];
for (const a of ['', '.', '..', '.a', 'a.', 'a.b.c', 'α', 'mail?']) {
  for (const b of ['', '.', '..', '.b', 'mail.txt', 'x-y']) paths.push(a + '/' + b, a + '//' + b + '/');
}
for (const p of paths) {
  for (const op of ['parse', 'extname', 'basename', 'dirname', 'normalize', 'isAbsolute'])
    assert.deepEqual(actual[op](p), expected[op](p));
  for (const suffix of ['', '.txt', 'α', '..', '/']) {
    assert.equal(actual.basename(p, suffix), expected.basename(p, suffix));
    assert.equal(actual.join(p, suffix), expected.join(p, suffix));
  }
}
assert.equal(actual.posix, actual);
assert.equal(actual.join('a'.repeat(65536), '').length, 65536);
assert.equal(actual.join(...Array(256).fill('')), '.');
for (const invoke of [() => actual.dirname('a'.repeat(65537)), () => actual.join(...Array(257).fill('')),
                      () => actual.join('a'.repeat(65535), 'b')])
  assert.throws(invoke, {code: 'ERR_LSF_RESOURCE_EXHAUSTED'});
assert.throws(() => actual.basename('name', 7), {code: 'ERR_INVALID_ARG_TYPE'});
"""
        script = script.replace('MODULE', json.dumps((ROOT / profile.SOURCE).as_uri()))
        result = subprocess.run([node, '--input-type=module', '-e', script], capture_output=True,
                                text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_receipt_requires_selected_compiler_input_and_captured_declaration(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            staged = work / 'compiled'
            staged.mkdir()
            retained = work / 'retained'
            retained.mkdir()
            declaration = work / 'vendor/lsf' / profile.DECLARATION
            declaration.parent.mkdir(parents=True)
            declaration.write_bytes(read_file(ROOT / profile.DECLARATION))
            selected = {'inputs': {'lsf-owned-node-path:node:path': {}}, 'standardPathProfile': profile.PROFILE,
                        'standardPathSourceDigest': digest(read_file(ROOT / profile.SOURCE))}
            profile.save({}, ROOT, work, staged)
            self.assertEqual(profile.retain(staged, retained, ROOT), ((), []))
            for invalid in (dict(selected, inputs={}), dict(selected, standardPathSourceDigest='wrong')):
                with self.assertRaisesRegex(ValueError, 'selected-source-drift'):
                    profile.save(invalid, ROOT, work, staged)
            profile.save(selected, ROOT, work, staged)
            assets, materials = profile.retain(staged, retained, ROOT)
            self.assertEqual(assets[0][0], profile.RECEIPT)
            self.assertEqual(materials[0]['digest'], digest(read_file(retained / profile.RECEIPT)))
            evidence = read_json(staged / profile.RECEIPT)
            evidence['maximumJoinParts'] += 1
            (staged / profile.RECEIPT).write_text(json.dumps(evidence), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'retained-selection-drift'):
                profile.retain(staged, retained, ROOT)
            declaration.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'captured-path-declaration-drift'):
                profile.save(selected, ROOT, work, staged)
