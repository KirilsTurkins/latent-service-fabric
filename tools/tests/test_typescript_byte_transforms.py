"""Selection, source authentication and bounded activation scheduling for Node streams."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.typescript_guest import stream_profile as profile

ROOT = Path(__file__).resolve().parents[2]


class NodeByteTransforms(unittest.TestCase):
    def test_published_transport_type_aliases_preserve_prior_captures(self):
        from tools.typescript_guest import crypto_profile, net_profile, rollup_tool, tls_profile

        for path, begin, end in (
            (net_profile.DECLARATION, b'declare namespace net {', b'export default net;'),
            (tls_profile.DECLARATION, b'declare namespace tls {', b'export default tls;'),
            (crypto_profile.DECLARATION, b'    // Published types', b'    type Hash ='),
            (rollup_tool.DECLARATIONS, b'  interface Timeout {', b'  interface Dict<'),
        ):
            current = (ROOT / path).read_bytes()
            prior = current[:current.index(begin)] + current[current.index(end):]
            self.assertEqual(rollup_tool.declaration(ROOT, path, prior), prior)
            self.assertEqual(rollup_tool.declaration(ROOT, path, prior + b' '), current)
            if path == net_profile.DECLARATION:
                self.assertEqual(net_profile.identities(ROOT, prior)['declaration'], profile.digest(prior))
            if path == crypto_profile.DECLARATION:
                receipt = crypto_profile.receipt(ROOT, True, prior)
                self.assertEqual(receipt['capturedDeclaration'], profile.digest(prior))

    def test_exact_frontend_sources_follow_the_selected_standard_modules(self):
        pins = json.loads((ROOT / profile.PINS).read_text())
        self.assertEqual(len(pins), 27)
        events = {'events/events.js': pins['events/events.js']}
        for modules, sources in ((['node:events'], events), (['node:stream'], pins), (['node:events', 'node:stream'], pins)):
            value = {'standardStreamsModules': modules, 'standardStreamsProfile': profile.PROFILE,
                     'standardStreamsSources': sources}
            selected = profile.selection(value, ROOT)
            self.assertEqual(selected['frontendSources'], sources)
            self.assertEqual(selected['authority'], 'none')
            for name in profile.RECIPE:
                self.assertEqual(selected['compilerSources'][name], 'sha256:' + hashlib.sha256((ROOT / name).read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, 'source-drift'):
                profile.selection({**value, 'standardStreamsSources': {**sources, 'events/events.js': 'changed'}}, ROOT)
        self.assertIsNone(profile.selection({}, ROOT))
        with self.assertRaisesRegex(ValueError, 'unused-streams'):
            profile.selection({'standardStreamsSources': pins}, ROOT)

    def test_existing_stream_projects_use_their_captured_prior_declarations(self):
        observed = {'standardStreamsProfile': profile.PROFILE, 'standardStreamsModules': ['node:stream'],
                    'standardStreamsSources': json.loads((ROOT / profile.PINS).read_bytes())}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            vendor, generated, package = work / 'vendor/lsf', work / 'gen', work / 'package'
            generated.mkdir()
            package.mkdir()
            for name in profile.DECLARATIONS.values():
                (vendor / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, vendor / name)
            source = vendor / profile.DECLARATIONS['stream']
            current = source.read_bytes().split(b'\nexport class Stream ')[0]
            self.assertEqual(profile.digest(current), profile.PRE_LEGACY_DECLARATION)
            source.write_bytes(current)
            profile.save(observed, ROOT, work, generated)
            self.assertEqual(json.loads((generated / profile.RECEIPT).read_bytes())['capturedStreamDeclaration'],
                             profile.PRE_LEGACY_DECLARATION)
            (generated / profile.RECEIPT).unlink()
            previous = current[:current.index(b'export class Readable ')] + current[current.index(b'export class Duplex '):]
            self.assertEqual(profile.digest(previous), profile.PRE_READABLE_DECLARATION)
            source.write_bytes(previous)
            profile.declarations([generated], {}, ROOT, vendor)
            self.assertEqual((generated / 'stream-runtime.d.ts').read_bytes(), previous)
            profile.save(observed, ROOT, work, generated)
            profile.retain(generated, package, ROOT)
            self.assertEqual(json.loads((package / profile.RECEIPT).read_bytes())['capturedStreamDeclaration'],
                             profile.PRE_READABLE_DECLARATION)
            source.write_bytes(previous + b'// unrecognized change')
            with self.assertRaisesRegex(ValueError, 'captured-streams-declaration-drift'):
                profile.save(observed, ROOT, work, generated)

    def test_module_loader_rejects_changed_frontend_bytes_and_private_imports(self):
        node = shutil.which('node')
        self.assertIsNotNone(node)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            (directory / 'events').mkdir()
            (directory / 'events/events.js').write_bytes(b'module.exports = 1;')
            script = """
import assert from 'node:assert/strict';
const backend = streamBuiltin(modules, pins, 'ticks', 'transforms', true);
const publicEvents = backend.resolve({path: 'node:events', kind: 'require-call', namespace: 'file'});
assert.equal(publicEvents.path, 'events/events.js');
await assert.rejects(backend.load(publicEvents), /stream-source-drift/);
const bad = backend.resolve({path: '../outside', importer: publicEvents.path, namespace: publicEvents.namespace});
assert.match(bad.errors[0].text, /unreviewed-node-stream-runtime-import/);
assert.equal(backend.resolve({path: 'events/events.js', namespace:'file', kind:'import-statement'}), undefined);
assert.equal(backend.resolve({path:'node:tls', namespace:'file', kind:'import-statement'}), undefined);
"""
            header = ('import {streamBuiltin} from ' + json.dumps((ROOT / (profile.ROOT + 'stream_builtin.mjs')).as_uri()) +
                      ';\nconst modules = ' + json.dumps(str(directory)) + ';const pins = ' +
                      (ROOT / profile.PINS).read_text() + ';\n')
            ran = subprocess.run([node, '--input-type=module', '-e', header + script], capture_output=True, text=True, timeout=15)
            self.assertEqual(ran.returncode, 0, ran.stderr)

    def test_tick_admission_snapshot_failure_and_recovery(self):
        node = shutil.which('node')
        self.assertIsNotNone(node)
        source = (ROOT / (profile.ROOT + 'stream_ticks.mjs')).read_text().replace('export function nextTick', 'function nextTick')
        controls = """
assert.throws(() => nextTick(() => {}), /snapshot-time-stream-tick/);
__lsfSnapshotActive = false;
const seen = [];
for (let i=0; i<256; ++i) nextTick(value => seen.push(value), i);
assert.throws(() => nextTick(() => {}), /guest-stream-tick-limit/);
await new Promise(resolve => setImmediate(resolve));
assert.deepEqual(seen, Array.from({length: 256}, (_v, i) => i));
nextTick(() => { seen.push('fresh'); nextTick(() => seen.push('nested')); });
await new Promise(resolve => setImmediate(resolve));
assert.deepEqual(seen.slice(-2), ['fresh','nested']);
"""
        header = "import assert from 'node:assert/strict';let __lsfSnapshotActive = true;\n"
        ran = subprocess.run([node, '--input-type=module', '-e', header + source + controls], capture_output=True, text=True, timeout=15)
        self.assertEqual(ran.returncode, 0, ran.stderr)
