"""Consumer replay/policy refusals; no native or captured guest execution."""
import copy
import unittest
from unittest.mock import Mock, patch

from tools import rust_thread_runtime_node as node, rust_thread_runtime_package as package
from tools.rust_capsule_project import ROOT, digest
from tools.phase2_operator_process import WorkflowError


class RustThreadRuntimeTests(unittest.TestCase):
    def test_idle_waits_for_last_worker_allocation_only(self):
        def sample(released):
            counters = dict.fromkeys(node.ACTIVE_COUNTERS, '0')
            counters.update(broker_memory_registered='25', broker_memory_released=released)
            return {'data': {'nextPageToken': None, 'nodeUsage': {
                'scope': 'node', 'unavailable': [], 'counters': counters}}}

        client = Mock()
        client.call.side_effect = [sample('24'), sample('25')]
        with patch.object(node.time, 'sleep') as sleep:
            usage = node.idle(client, {'name': 'foreign'})
        self.assertEqual(usage['counters']['broker_memory_released'], '25')
        sleep.assert_called_once()
        self.assertEqual(client.call.call_args_list[0], client.call.call_args_list[1])
        for released in ('24', '26'):
            client.call.side_effect = [sample(released)]
            with patch.object(node.time, 'monotonic', side_effect=[0, 5]):
                with self.assertRaisesRegex(WorkflowError, 'pending-memory-release'):
                    node.idle(client, {'name': 'foreign'})

    def test_retired_peak_delta_separates_queued_roots_and_refuses_missing_cleanup(self):
        from tools.rust_thread_tenant_recovery import KINDS, retired_cost
        from tools.sdk_runtime_costs import LIFECYCLE
        before = {'runtime_roots': '0', 'broker_reusable_session_slots': '128', 'broker_session_limit': '128',
                  'broker_store_reuse_reports': '4', 'broker_store_quarantine_reports': '0'}
        before.update(dict.fromkeys(LIFECYCLE, '0'))
        for kind in KINDS:
            for suffix in ('_refused_roots', '_peak_sum'):
                before['closed_runtime_' + kind + suffix] = '2'
        before.update(broker_stack_maps='1', broker_stack_unmaps='1',
                      broker_stack_mapped_bytes='4096', broker_stack_unmapped_bytes='4096')
        after = dict(before, broker_store_reuse_reports='7', closed_runtime_native_owners_peak_sum='9',
                     broker_stack_maps='5', broker_stack_unmaps='5',
                     broker_stack_mapped_bytes='20480', broker_stack_unmapped_bytes='20480')
        self.assertEqual(retired_cost(before, after, grouped=True)['guardedStacks']['mappedBytes'], 16384)
        self.assertEqual(retired_cost(before, after, grouped=True)['peakSums']['native_owners'], 7)
        with self.assertRaises(WorkflowError):
            retired_cost(before, after)
        for change in ({'broker_store_quarantine_reports': '1'}, {'runtime_roots': '1'},
                       {'broker_stack_unmaps': '4'}, {'broker_stack_unmapped_bytes': '20479'},
                       {'broker_reusable_session_slots': '127'}, {'closed_runtime_native_owners_peak_sum': '0'},
                       {'closed_runtime_tasks_peak_sum': str(2**64 - 1)}, {'closed_runtime_timers_refused_roots': '6'}):
            with self.assertRaises(WorkflowError):
                retired_cost(before, {**after, **change}, grouped=True)

    def test_timer_capacity_refusal_requires_the_original_typed_trap(self):
        row = {'exitCode': 4, 'decoded': None, 'response': {'category': 'platform-failure',
               'data': {'terminalState': 'guest_trap'}, 'error': {'code': 'guest-trap', 'details': [
                   {'kind': 'activation.guest-trap-kind', 'fields': {'kind': 'unreachable-code'}}]}}}
        self.assertTrue(node.matches_invocation(row, 4, 'unreachable-code'))
        self.assertFalse(node.matches_invocation(row, 4, 'stack-overflow'))
        self.assertFalse(node.matches_invocation(row, 0, 'unreachable-code'))
        row['response']['error']['code'] = 'resource-exhausted'
        self.assertFalse(node.matches_invocation(row, 4, 'unreachable-code'))

    def test_worker_generation_framing_accepts_only_its_original_and_encoder_output(self):
        from tools import rust_thread_runtime_package as package
        base = ROOT / 'crates/latent-component-threading/src/rust_catalogue'
        worker = base / 'worker-u64-v1'
        original = (worker / 'original-core.wasm').read_bytes()
        encoded = (worker / 'normal-component.wasm').read_bytes()
        self.assertEqual(digest(package.wrap_original(original, encoded, package.WORKER_U64)),
                         package.WORKER_U64.wrapped['sha256'])
        for core, component in ((original, (base / 'catalogue-normal-component.wasm').read_bytes()),
                                ((base / 'catalogue-original-core.wasm').read_bytes(), encoded)):
            with self.assertRaisesRegex(WorkflowError, 'original-component-pair'):
                package.wrap_original(core, component, package.WORKER_U64)

    def test_native_reader_uses_current_catalogue_and_retains_failed_runtime_origin(self):
        from tools import rust_thread_runtime_native_products as native

        self.assertEqual(native.SOURCE, 'cddfb5d016a6311ed0db4673e490dc9caad917dd')
        self.assertEqual(native.RUN, 41229829377)
        self.assertEqual(native.ARTIFACT['id'], 13053891150)
        # Development's second 193-control attempt remains historical, not
        # silently substituted for the matched 200-control retirement build.
        self.assertEqual(native.HISTORICAL_JOB, 120188455407)
        self.assertEqual(native.PREVIOUS_JOB, 124001233201)
        self.assertEqual(native.PREVIOUS_ARTIFACT, {
            'id': 12969252228, 'size_in_bytes': 70987125,
            'digest': 'sha256:3a3cc9c4ceb585bb51e5780f09b34339f72feaf6a2ecaabf1e359932745bb066',
        })
        self.assertEqual(native.PREVIOUS_RECEIPTS['native-products.json'], {
            'bytes': 135020,
            'sha256': 'sha256:3f030c32826880b7338982e4162fbd0d50ed86ae187b0677ea71c771521b48be',
        })
        self.assertEqual(native.PREVIOUS_RECEIPTS['source-inputs.json'],
                         native.HISTORICAL_RECEIPTS['source-inputs.json'])
        self.assertEqual(native.RETIREMENT_PREVIOUS_ARTIFACT['id'], 13038753096)
        self.assertEqual(native.RETIREMENT_PREVIOUS_SOURCE,
                         'e3f0edf822c10e84bbeede276174ac3217542afc')
        self.assertEqual(native.RETIREMENT_PREVIOUS_RUN, 41190176305)
        self.assertEqual(native.EVENT, 'push')
        self.assertEqual(native.READER.event, native.EVENT)
        self.assertEqual(package.SOURCE, native.SOURCE)
        self.assertEqual(package.RUN, 41229829427)
        self.assertEqual(package.EVENT, 'push')
        self.assertEqual(native.CATALOGUE_PREVIOUS_SOURCE,
                         'deb654086a6e9ca85c1c96c7e3485babbc6557d9')
        self.assertEqual(native.CATALOGUE_PREVIOUS_RUN, 41131800734)
        self.assertEqual(native.CATALOGUE_PREVIOUS_ARTIFACT['id'], 13013563430)
        self.assertEqual(native.PREVIOUS_RUNTIME_SOURCE,
                         '9c0097fc4dee24c57e0cffbdf1963e47772b2ffc')
        self.assertEqual(native.PREVIOUS_RUNTIME_RUN, 41116286833)
        self.assertEqual(native.FAILED_RUNTIME_SOURCE,
                         '79911762b366381d7dc61da12d1b5e9aba2b3222')
        self.assertEqual(native.FAILED_RUNTIME_RUN, 41096399674)
        self.assertNotEqual(native.ARTIFACT, native.FAILED_RUNTIME_ARTIFACT)
        workflow = (ROOT / '.github/workflows/rust-thread-runtime.yml').read_text()
        self.assertIn('git fetch --no-tags --depth=1 origin ' + native.SOURCE, workflow)
        self.assertNotIn('git fetch --no-tags --depth=1 origin ' + native.FAILED_RUNTIME_SOURCE,
                         workflow)

        # The shallow repository Python lane imports the Rust runtime reader.
        # Bind its own exact producer before
        # discovery; current-tree or branch-tip substitution is not evidence.
        from tools.ci_lane_inventory import workflow_model
        shared = workflow_model((ROOT / '.github/workflows/ci.yml').read_text())
        steps = shared['jobs']['contracts']['steps']
        history = [step for step in steps if step.get('name') ==
                   'Fetch exact historical source inputs for Python preservation controls']
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]['if'], "matrix.lane == 'python'")
        import shlex
        command = shlex.split(history[0]['run'].replace('\\\n', ''))
        self.assertEqual(command[:5], ['git', 'fetch', '--no-tags', '--depth=1', 'origin'])
        revisions = command[5:]
        self.assertEqual(len(revisions), len(set(revisions)))
        self.assertEqual(revisions.count(native.SOURCE), 1)
        self.assertIn(native.RETIREMENT_PREVIOUS_SOURCE, revisions)
        self.assertIn(native.HISTORICAL_SOURCE, revisions)
        self.assertTrue(all(len(ref) == 40 and set(ref) <= set('0123456789abcdef')
                            for ref in revisions))
        self.assertLess(steps.index(history[0]), next(index for index, step in enumerate(steps)
            if step.get('name') == 'Validate contracts, echo component, and generated bindings'))

        # Changing the Rust runtime tuple must not move another campaign's host.
        from tools import rust_thread_native_products as historical
        self.assertEqual(historical.SOURCE, 'b422af24d86344ac7abb8b8fa56c3782aab63915')
        self.assertEqual(historical.JOB, 124001233201)
        self.assertEqual(historical.READER.control_count, 193)
        self.assertNotEqual(historical.SOURCE, native.SOURCE)
        self.assertNotEqual(historical.ARTIFACT, native.ARTIFACT)
        self.assertEqual(package.SOURCE, native.SOURCE)

        # Both readers bind one actual push event, not an either-event fallback.
        # Wrong-event checks must fail before archive acquisition or output creation.
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from tools import rust_thread_compiler_materials as compiler

        def official(run, job, workflow, name, event):
            return [
                {'id': run, 'head_sha': native.SOURCE,
                 'path': workflow, 'event': event,
                 'head_branch': native.BRANCH,
                 'status': 'completed', 'conclusion': 'success'},
                {'id': job, 'run_id': run, 'head_sha': native.SOURCE,
                 'name': name, 'status': 'completed', 'conclusion': 'success'},
            ]

        for event in ('workflow_dispatch', 'pull_request'):
            with self.subTest(reader='compiler', event=event):
                values = official(compiler.RUN, compiler.JOB,
                    '.github/workflows/rust-owned-thread-inputs.yml',
                    'Compile exact Rust context utility and owned thread sysroot', event)
                with tempfile.TemporaryDirectory() as temporary:
                    destination = Path(temporary) / 'not-created'
                    with patch.object(compiler, 'api', side_effect=values) as api:
                        with self.assertRaisesRegex(WorkflowError, 'rust-thread-retained-official-compiler-origin'):
                            compiler.prepare(destination)
                        self.assertEqual(api.call_count, 2)
                    self.assertFalse(destination.exists())
            with self.subTest(reader='native', event=event):
                values = official(native.RUN, native.JOB,
                    '.github/workflows/host-codec-memory.yml',
                    native.READER.job_name, event)
                with patch('tools.sdk_native_products_reader.api', side_effect=values) as api:
                    with self.assertRaisesRegex(WorkflowError, 'sdk-native-official-producer'):
                        native.READER._official_artifact()
                    self.assertEqual(api.call_count, 2)

    def test_retained_original_pair_refuses_foreign_core_envelope_and_double_framing(self):
        self.assertEqual(package.PREVIOUS_PINS['raw-core.wasm'],
                         package.HISTORICAL_PINS['raw-core.wasm'])
        self.assertEqual(package.LATEST_PREVIOUS_PINS['raw-core.wasm'],
                         (262561, '1016bc74d96585be6943d2b1396cf79ebd8f1fa66828a321d2ee251827431bcc'))
        self.assertEqual(package.HOSTED_PREVIOUS_PINS['raw-core.wasm'],
                         (262853, 'ae5b68cec5fa2d68cdd65eb669844e0d2dd75d8a3fc7563d8fc0a272866b9c7b'))
        self.assertNotEqual(package.PINS['raw-core.wasm'], package.PREVIOUS_PINS['raw-core.wasm'])
        self.assertNotEqual(package.PINS['raw-core.wasm'], package.LATEST_PREVIOUS_PINS['raw-core.wasm'])
        self.assertNotEqual(package.PINS['raw-core.wasm'], package.HOSTED_PREVIOUS_PINS['raw-core.wasm'])
        self.assertNotEqual(package.PINS['source-inputs.json'], package.PREVIOUS_PINS['source-inputs.json'])
        base = ROOT / 'crates/latent-component-threading/src/rust_catalogue'
        original = (base / 'catalogue-original-core.wasm').read_bytes()
        component = (base / 'catalogue-normal-component.wasm').read_bytes()
        framed = package.wrap_original(original, component)
        self.assertEqual(package.WRAPPED, {'bytes': len(framed), 'sha256': digest(framed)})
        self.assertTrue(framed.startswith(component))
        for old, normal in ((original[:-1] + bytes([original[-1] ^ 1]), component),
                            (original, component[:-1] + bytes([component[-1] ^ 1])),
                            (original, framed), (b'', component)):
            with self.subTest(original=len(old), component=len(normal)):
                with self.assertRaisesRegex(WorkflowError, 'rust-thread-original-component-pair'):
                    package.wrap_original(old, normal)

    def test_explicit_rust_policy_keeps_four_imports_and_refuses_implicit_budget_or_layout(self):
        settings = {'workers': {'runtime': 1, 'control': 1},
            'audit': {'records': 1024, 'diskBytes': 16777216},
            'cells': [{'capacity': 1, 'queueCapacity': 2, 'maximumMemoryBytes': 33554432}],
            'providers': {'bindings': [{'name': 'existing-http'}]}}
        capsule = {'imports': [{'contract': name, 'optional': False} for name in package.IMPORTS],
            'execution': {'threading': 'cooperative',
                'limits': {'memoryBytes': 33554432, 'wallTimeLimitMillis': 5000}}}
        configured = node.configure(copy.deepcopy(settings), capsule)
        self.assertEqual(configured['audit'], settings['audit'])
        limits = {**node.LIMITS, 'timers': 0}
        timer = node.configure(copy.deepcopy(settings), capsule, runtime_limits=limits)
        self.assertEqual(timer['audit'], {'records': 4096, 'diskBytes': 67108864})
        self.assertEqual(timer['providers']['activationRuntime']['limits'], limits)
        self.assertEqual(timer['cells'], settings['cells'])
        self.assertEqual(configured['engine']['threadingProfile'], package.PROFILE)
        # Preserve all four original source declarations as evidence, while the
        # authenticated final component (and its least-authority policy) has three.
        self.assertEqual(len(package.SOURCE_IMPORTS), 4)
        self.assertTrue(all(('import ' + name + ';').encode() in package.ORIGINAL_WIT
                            for name in package.SOURCE_IMPORTS))
        self.assertEqual(len(configured['providers']['bindings']), 4)
        self.assertEqual(configured['providers']['activationRuntime']['limits'], node.LIMITS)
        self.assertEqual(set(node.PROVIDERS), set(package.IMPORTS))
        runtime = configured['providers']['activationRuntime']['identity']
        self.assertNotIn('clockWall', configured['providers'])
        self.assertNotIn(package.SOURCE_IMPORTS[3], node.PROVIDERS)
        for name in ('clockMonotonic',):
            clock = configured['providers'][name]['identity']
            self.assertNotEqual((runtime['tenant'], runtime['service']), (clock['tenant'], clock['service']))
            binding = next(row for row in configured['providers']['bindings'] if row['name'] == name)
            self.assertEqual(binding['providerService'], clock['service'])
        for field, value in (('memoryBytes', 4194304), ('wallTimeLimitMillis', 1000)):
            changed = copy.deepcopy(capsule)
            changed['execution']['limits'][field] = value
            with self.assertRaisesRegex(WorkflowError, 'explicit-signed-qualification-envelope'):
                node.configure(copy.deepcopy(settings), changed)
        changed = copy.deepcopy(capsule)
        changed['imports'].pop()
        with self.assertRaisesRegex(WorkflowError, 'three-actual-component-imports'):
            node.configure(copy.deepcopy(settings), changed)
        changed = copy.deepcopy(capsule)
        changed['imports'].append({'contract': package.SOURCE_IMPORTS[3], 'optional': False})
        with self.assertRaisesRegex(WorkflowError, 'three-actual-component-imports'):
            node.configure(copy.deepcopy(settings), changed)
        configured = copy.deepcopy(settings)
        configured['cells'][0]['capacity'] = 2
        with self.assertRaisesRegex(WorkflowError, 'original-one-cell-envelope'):
            node.configure(configured, capsule)


if __name__ == '__main__':
    unittest.main()
