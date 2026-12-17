"""Capture, replay and exclusion controls for the owned Rust loop pass."""
import json
from pathlib import Path
import tempfile
import unittest

from tools import application_dependencies as deps, rust_atomic_loops as loops
from tools.application_dependency_store import tree_identity
from tools.build_snapshot import canonical, digest
from tools.dev_workflow.common import DevError

MODULE = b'''use std::sync::atomic::{AtomicU32, Ordering};
pub(crate) fn until(counter: &AtomicU32, goal: u32) {
    while counter.load(Ordering::Acquire) < goal {}
}
'''
FILES = {'src/lib.rs': b'mod progress;\n', 'src/progress.rs': MODULE,
         'Cargo.toml': b'[package]\nname="sequence"\nversion="1.0.0"\nedition="2021"\n'}
ROW = {'id': 'sequence', 'role': 'application', 'format': 'directory',
       'mount': 'dependencies/sequence', 'source': {'path': 'original'},
       'dependencies': [], 'metadata': {'ecosystem': 'cargo', 'package': 'sequence'}}


def identity(files):
    return tree_identity([{'path': name, 'digest': digest(raw), 'size': len(raw)}
                          for name, raw in sorted(files.items())])


class AtomicLoops(unittest.TestCase):
    def test_only_failed_lock_acquisitions_admit_a_turn(self):
        strong = b'''use std::sync::atomic::{AtomicBool, Ordering};
fn lock(held: &AtomicBool) {
    while held.compare_exchange(false, true, Ordering::Acquire, Ordering::Relaxed).is_err() {}
}'''
        for method in (b'compare_exchange', b'compare_exchange_weak'):
            source = strong.replace(b'compare_exchange', method)
            lowered, sites = loops.module(source)
            self.assertEqual(lowered, source.replace(b'{}', b'{' + loops.TURN + b'}'))
            self.assertEqual(sites[0]['method'], method.decode())
            self.assertEqual(sites[0]['failureOrder'], 'Relaxed')
            for old, new in ((b'is_err', b'is_ok'), (b'while held', b'while !held'), (b'true', b'false'),
                             (b'Acquire', b'Release'), (b'Relaxed', b'Release'), (b'{}', b'{ f(); }')):
                self.assertIsNone(loops.module(source.replace(old, new)))

    def test_test_and_set_waits_only_on_the_busy_value(self):
        source = b'''use std::sync::atomic::{AtomicBool, Ordering};
fn lock(held: &AtomicBool) {
    while held.swap(true, Ordering::Acquire) {
        while held.load(Ordering::Relaxed) {}
    }
}'''
        inverted = source.replace(b'true', b'false').replace(b'while held', b'while !held')
        cas = source.replace(b'swap(true, Ordering::Acquire)',
                             b'compare_exchange(false, true, Ordering::Acquire, Ordering::Relaxed).is_err()')
        for raw in (source, inverted, cas):
            after, sites = loops.module(raw)
            self.assertEqual(after.replace(loops.TURN, b''), raw)
            self.assertEqual(after.count(loops.TURN), 2)
            self.assertEqual(sites[0]['busy'], 'false' if raw == inverted else 'true')
            self.assertEqual([site['order'] for site in sites], ['Acquire', 'Relaxed'])
        for old, new in ((b'true', b'false'), (b'Acquire', b'Release'), (b'held.load', b'other.load'),
                         (b'held.load', b'!held.load'), (b'{}', b'{ f(); }'), (b'held.swap', b'!held.swap')):
            self.assertIsNone(loops.module(source.replace(old, new)))

    def test_only_taken_edges_and_order_is_preserved(self):
        for order in (b'Relaxed', b'Acquire', b'SeqCst'):
            source = MODULE.replace(b'Acquire', order)
            after, sites = loops.module(source)
            self.assertEqual(after.replace(loops.TURN, b''), source)
            self.assertEqual(after.count(loops.TURN), 1)
            self.assertEqual(sites, [{'offset': source.index(b'{}') + 1,
                                     'type': 'AtomicU32', 'order': order.decode()}])
        boolean = b'fn poll(v: &::std::sync::atomic::AtomicBool) { while !v.load(std::sync::atomic::Ordering::SeqCst) {} }'
        self.assertIn(loops.TURN, loops.module(boolean)[0])

    def test_non_leaf_unsafe_and_macro_contexts_are_left_alone(self):
        for raw in (b'unsafe ' + MODULE, b'macro_rules! x { ' + MODULE + b' }',
                    b'/*' + MODULE + b'*/', b'const TEXT: &str = r#"' + MODULE + b'"#;',
                    MODULE.replace(b'{}', b'{ do_work(); }'), MODULE.replace(b'Acquire', b'Release'),
                    MODULE.replace(b'counter.load', b'something.load'), MODULE + b'impl Drop for X {}',
                    MODULE.replace(b'&AtomicU32', b'&MyAtomic'), MODULE.replace(b'goal: u32', b'goal: UserType'),
                    MODULE.replace(b'while', b'let _guard = guard(); while'), MODULE[:46]):
            self.assertIsNone(loops.module(raw), raw)
        for root in (b'#![no_std]', b'include_str!("progress.rs")', b'unsafe fn example() {}'):
            self.assertEqual(loops.lower(ROW, {**FILES, 'src/lib.rs': root}), ({}, None))
        self.assertEqual(loops.lower({**ROW, 'role': 'build-tool'}, FILES), ({}, None))

    def test_registry_checksum_changes_only_for_selected_module(self):
        checksum = {'package': '2' * 64, 'files': {path: digest(raw)[7:] for path, raw in FILES.items()}}
        row = {**ROW, 'metadata': {**ROW['metadata'], 'vendorChecksum': {'package': checksum['package']}}}
        files = {**FILES, '.cargo-checksum.json': canonical(checksum)}
        changes, _ = loops.lower(row, files)
        checksum['files']['src/progress.rs'] = digest(changes['src/progress.rs'])[7:]
        self.assertEqual(json.loads(changes['.cargo-checksum.json']), checksum)
        with self.assertRaisesRegex(DevError, 'vendor-input'):
            loops.lower(row, {**files, 'src/lib.rs': b'mod other;'})

    def test_skip_nonstandard_targets_and_shadowed_std(self):
        for extra in (b'[dependencies]\nstd={package="other",version="1"}',
                      b'[target.wasm32-unknown-unknown.dependencies]\nstd="1"',
                      b'[lib]\nname="std"', b'[lib]\npath="custom.rs"',
                      b'[lib]\nproc-macro=true', b'build="generate.rs"'):
            inputs = {**FILES, 'Cargo.toml': FILES['Cargo.toml'] + extra}
            self.assertEqual(loops.lower(ROW, inputs), ({}, None), extra)
        for declaration in (b'extern crate self as std;', b'mod std;', b'use other as r#std;'):
            inputs = {**FILES, 'src/lib.rs': declaration + FILES['src/lib.rs']}
            self.assertEqual(loops.lower(ROW, inputs), ({}, None), declaration)
        self.assertEqual(loops.lower(ROW, {**FILES, 'build.rs': b'fn main() {}'}), ({}, None))

    def test_worker_dependency_still_emits_all_checkpoints(self):
        directory = Path(__file__).resolve().parents[1] / 'fixtures' / 'rust-thread-waits'
        files = {'Cargo.toml': FILES['Cargo.toml'], **{'src/' + name: (directory / name).read_bytes()
                                                      for name in ('lib.rs', 'condition.rs')}}
        changes, material = loops.lower(ROW, files)
        self.assertEqual(list(changes), ['src/condition.rs'])
        sites = material['sites']['src/condition.rs']
        self.assertEqual(len(sites), 11)
        self.assertEqual([site['method'] for site in sites[:2]], ['slice', 'range'])

    def test_loop_exits_skip_the_checkpoint_after_success(self):
        source = (b'use std::sync::atomic::{AtomicUsize,Ordering};fn get(x:&AtomicUsize){loop{'
                  b'if x.compare_exchange(0,1,Ordering::Acquire,Ordering::Relaxed).is_ok(){break;}}}')
        for action in (b'break', b'return'):
            raw = source.replace(b'break', action)
            derived, sites = loops.module(raw)
            self.assertEqual(derived, raw[:-2] + loops.TURN + raw[-2:])
            self.assertEqual(sites[0]['exit'], action.decode())
        for old, new in ((b'is_ok', b'is_err'), (b'break;', b'continue;'), (b'0,1', b'1,1'),
                         (b'break;', b'consume(); break;'), (b'if x', b'if !x')):
            self.assertIsNone(loops.module(source.replace(old, new)))

    def test_scalar_loops_require_copy_values_and_closed_arithmetic(self):
        source = (b'pub fn fold(mut a:u64,x:&[u16])->u64 {for &n in x {'
                  b'a ^= n as u64; a = a.wrapping_mul(123);} a}')
        result, sites = loops.module(source)
        self.assertEqual(sites[0]['operations'], 2)
        self.assertEqual(result, source.replace(b';}', b';' + loops.TURN + b'}'))
        for original, replacement in ((b'&[u16]', b'&mut [u16]'), (b'u16', b'Element'),
                                      (b'for &n', b'for n'), (b' in x', b' in x.iter()'),
                                      (b'123', b'callback()'), (b'wrapping_mul', b'mul'),
                                      (b'a ^=', b'drop(x); a ^='), (b'123);', b'123);' + b'a ^= 1;' * 15)):
            self.assertIsNone(loops.module(source.replace(original, replacement)))

    def test_replay_from_original_store_binds_sites_and_result(self):
        changes, material = loops.lower(ROW, FILES)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder, files in [('original', FILES), ('derived', changes)]:
                for path, raw in files.items():
                    target = root / folder / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw)
            transform = {'id': 'loop-pass', 'artifact': ROW['id'], 'inputDigest': identity(FILES),
                         'outputDigest': identity({**FILES, **changes}), 'tool': {'name': 'compiler'},
                         'selection': {loops.KEY: material},
                         'files': [{'source': 'derived/' + path, 'path': path,
                                    'inputDigest': digest(FILES[path]), 'outputDigest': digest(raw)}
                                   for path, raw in changes.items()]}
            manifest = {'formatVersion': 1, 'language': 'rust', 'selection': {'profile': 'worker'},
                        'nativeLocks': [], 'artifacts': [ROW], 'transformations': [transform]}
            (root / deps.MANIFEST).write_bytes(canonical(manifest))
            (root / deps.LOCK).write_bytes(canonical(deps.capture(root)))
            verified = deps.verify_inputs(root, 'rust')
            loops.verify(verified, True)
            with self.assertRaisesRegex(DevError, 'profile'):
                loops.verify(verified, False)
            recorded = verified.lock['transformations'][0]['selection'][loops.KEY]
            recorded['sites']['src/progress.rs'][0]['offset'] += 1
            with self.assertRaisesRegex(DevError, 'recipe'):
                loops.verify(verified, True)
            recorded['sites']['src/progress.rs'][0]['offset'] -= 1
            for item in verified.lock['artifacts'][0]['files']:
                if item['path'].endswith('.rs'):
                    before = item['digest']
                    item['digest'] = digest(b'changed')
                    with self.assertRaisesRegex(DevError, 'output'):
                        loops.verify(verified, True)
                    item['digest'] = before
