import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.go_guest import heap
from tools.go_capsule_project import create, snapshot, validate


class ManagedHeapTests(unittest.TestCase):
    def test_default_and_stricter_limits_use_the_original_store(self):
        manifest = {'limits': {'memoryBytes': 1 << 26}}
        self.assertEqual(heap.budget(manifest, heap.PROFILE), 1 << 26)
        for profile in ('go-component-async-v1', *(f'go-component-activation-v{n}' for n in range(1, 7))):
            self.assertIsNone(heap.budget(manifest, profile))
            with self.assertRaisesRegex(ValueError, 'requires-activation-v7'):
                heap.budget({**manifest, 'managedHeapBytes': 4096}, profile)
        for cap in (1, 1 << 21, 1 << 26):
            self.assertEqual(heap.budget({**manifest, 'managedHeapBytes': cap}, heap.PROFILE), cap)
        for cap in (None, True, 0, -1, 1.5, '4096', (1 << 26) + 1):
            with self.subTest(cap=cap), self.assertRaisesRegex(ValueError, 'exceeds-invocation-budget'):
                heap.budget({**manifest, 'managedHeapBytes': cap}, heap.PROFILE)

    def test_captured_module_selection_sets_the_budget_profile_when_project_omits_it(self):
        with tempfile.TemporaryDirectory() as name:
            project = Path(name) / 'greeting'
            create(project, 'greeting', runtime_profile=heap.PROFILE)
            files = snapshot(project)
            settings = json.loads(files['capsule-project.json'])
            del settings['runtimeProfile']
            settings['managedHeapBytes'] = 2 << 20
            files['capsule-project.json'] = json.dumps(settings).encode()
            files['go-resolved.lock.json'] = b'{}'
            for profile in (heap.PROFILE, 'go-component-activation-v6'):
                manifest = {'formatVersion': 1, 'language': 'go', 'selection': {'runtimeProfile': profile},
                            'nativeLocks': [], 'artifacts': [], 'transformations': []}
                files['latent.dependencies.json'] = json.dumps(manifest).encode()
                if profile == heap.PROFILE:
                    self.assertEqual(validate(files)[0]['managedHeapBytes'], 2 << 20)
                else:
                    with self.assertRaisesRegex(ValueError, 'requires-activation-v7'):
                        validate(files)

    def test_changed_allocator_is_refused_before_any_overlay_write(self):
        with tempfile.TemporaryDirectory() as name:
            goroot = Path(name)
            source = goroot / 'src/runtime/mheap.go'
            source.parent.mkdir(parents=True)
            source.write_bytes(b'changed source')
            replacements = {'runtime/os_wasip1.go': 'original'}
            with self.assertRaisesRegex(ValueError, 'go-runtime-source-drift'):
                heap.runtime_sources(goroot, replacements, 1 << 21)
            self.assertEqual(replacements, {'runtime/os_wasip1.go': 'original'})

    def test_guard_precedes_all_existing_go_heap_span_admission(self):
        method = 'func (h *mheap) allocSpan(npages uintptr, typ spanAllocType, spanclass spanClass) (s *mspan) {\n'
        original = method + '\tuseOriginalSpanCaches()\n}\n'
        replacements = {'runtime/os_wasip1.go': 'original bridge\n'}
        with patch.object(heap, 'checked_sources', return_value={'runtime/mheap.go': original}):
            heap.runtime_sources(Path('/goroot'), replacements, 2 << 20)
        result = replacements['runtime/mheap.go']
        self.assertTrue(result.startswith(method + '\tif typ == spanAllocHeap {'))
        self.assertIn('const maximum uint64 = 2097152', result)
        self.assertIn('gcController.heapInUse.load()', result)
        self.assertIn('used > maximum || uint64(npages) > (maximum - used) / pageSize', result)
        self.assertTrue(result.endswith('\tuseOriginalSpanCaches()\n}\n'))
        self.assertEqual(result.count('lsfManagedHeapLimitExceeded()'), 1)
        self.assertTrue(replacements['runtime/os_wasip1.go'].startswith('original bridge\n'))

    def test_compiler_byte_limit_must_fit_an_unsigned_64_bit_value(self):
        for cap in (0, -1, True, None, 1 << 64):
            with self.subTest(cap=cap), self.assertRaisesRegex(ValueError, 'invalid-byte-limit'):
                heap.runtime_sources(Path('/unused'), {}, cap)
