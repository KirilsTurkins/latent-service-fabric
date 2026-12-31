"""Capacity profile boundaries and failure retention; no simulated guest qualification."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import dotnet_managed_capacity_node as node
from tools.phase2_operator_process import WorkflowError


class ManagedCapacityTests(unittest.TestCase):
    def test_selected_ceilings_only_narrow_original_queue_and_native_owners(self):
        original = {'tasks': 8, 'executors': 2, 'queuedWork': 8, 'waits': 16,
            'timers': 8, 'results': 8, 'nativeOwners': 8}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'node.json'
            source = {'providers': {'activationRuntime': {'limits': original}, 'http': {'unchanged': True}},
                'execution': {'maximumWallTimeMillis': 120000}, 'memory': 134217728}
            for native in (0, 1, 2):
                path.write_text(json.dumps(source), encoding='utf8')
                with patch.object(node.base, 'configuration', return_value=path):
                    selected = node.configuration(path.parent, None,
                        type('Peer', (), {'observation': lambda _: {'origins': []}, 'provider_destinations': lambda _: []})(), None, native)
                actual = json.loads(selected.read_text(encoding='utf8'))
                expected = copy.deepcopy(source)
                expected['providers']['activationRuntime']['limits'] = {**node.LIMITS, 'nativeOwners': native}
                self.assertEqual(actual, expected)
            for bad in (True, -1, 3, '1', None):
                with self.subTest(bad=bad), self.assertRaises((WorkflowError, ValueError)):
                    node.configuration(path.parent, None, None, None, bad)

    def test_timer_birth_and_return_sequences_prove_individual_original_instances(self):
        eight = '1:timers:8:1,2,3,4,5,6,7,8:7,6,5,4,3,2,1,0:refused:reused:fresh'
        seven = '1:timers:7:2,3,4,5,6,7,8:7,6,5,4,3,2,1:refused:reused:fresh'
        self.assertEqual(node.timers(eight)['individualTimers'], 8)
        self.assertEqual(node.timers(seven)['individualTimers'], 7)
        for bad in (eight.replace('1,2,3,4,5,6,7,8', '1,2,3,4,5,6,7,7'),
                    eight.replace('7,6,5,4,3,2,1,0', '7,6,6,4,3,2,1,0'),
                    eight.replace(':8:', ':True:'), eight.replace(':refused:', ':accepted:'),
                    eight.replace(':1,2', ':01,2'), eight+':extra'):
            with self.subTest(bad=bad), self.assertRaises((WorkflowError, ValueError)):
                node.timers(bad)

    def test_capacity_plan_pairs_each_pressure_case_with_a_fresh_call(self):
        plan = node.case_plan(2)
        self.assertEqual([mode for _, mode in plan], [0, 7, 1, 7, 2, 7, 3, 7, 4, 7, 5, 7, 6, 7])
        self.assertEqual([label + '-fresh' for label, _ in plan[::2]],
                         [label for label, _ in plan[1::2]])
        self.assertEqual(node.case_plan(0), [('capacity-0-0-7', 7)])
        self.assertEqual(node.case_plan(1), [('capacity-1-0-7', 7), ('capacity-1-1-7', 7)])
        for limit in (True, -1, 3):
            with self.subTest(limit=limit), self.assertRaises(WorkflowError):
                node.case_plan(limit)


    def test_runner_stops_on_failure_and_only_accepts_the_complete_plan(self):
        from contextlib import ExitStack, nullcontext
        from types import SimpleNamespace
        from tools.rust_capsule_project import read_json

        def exercise(fail):
            calls = []; peers = []
            class Peer:
                def __init__(self, *_args, **_kwargs):self.index = len(peers); peers.append(self)
                def origin(self):return {}
                def close(self):
                    count = 1 if self.index == 0 else 0
                    return {'startedRequests': count, 'acceptedConnections': count, 'openConnections': 0,
                        'rejectedRequests': 0, 'committedMutations': 0}
            class Client:
                def __init__(self, *_args, **_kwargs):pass
                def call(self, *_args, **_kwargs):
                    return {'data': {'operation': {'publication': {'id': 'stub'}}}}
            def invoke(_client, _node, _target, _peer, _probe, mode, label, **kwargs):
                calls.append((label, mode, kwargs))
                if fail and mode == 3:raise ValueError('capacity-trap')
                return {'case': label, 'receipt': {'path': 'controls/'+label+'.json'}}
            target = {'name': 'fixture', 'generation': 1}
            replacements = [(node.shared, 'identities', lambda _x: {'component.wasm': {'sha256': 'stub'}}),
                (node, 'file_identity', lambda *_args: {'sha256': 'stub', 'bytes': 1}),
                (node, 'run_bounded_result', lambda *_args, **_kwargs: SimpleNamespace(returncode=0)),
                (node, 'build_environment', lambda *_args: {}), (node, 'owned_cancellation', lambda: nullcontext(None)),
                (node, 'Peer', Peer), (node, 'cleanup_owner', lambda *_args: None),
                (node, 'RecordingClient', Client), (node, 'configuration', lambda *_args: Path('stub')),
                (node, 'connect', lambda *_args: SimpleNamespace(startup_record={'providers': {}})),
                (node, 'Probe', lambda *_args: object()), (node, 'prepare', lambda *_args: {}),
                (node, 'deploy', lambda *_args, **_kwargs: target), (node.base, 'grants', lambda *_args: ({}, [])),
                (node, 'invoke', invoke), (node, 'sample', lambda *_args: {}),
                (node, 'delete_all', lambda *_args: None), (node, 'stop', lambda *_args: None),
                (node, 'stopped_record', lambda *_args: {'reaped': True, 'record': {'clean': True}}),
                (node, 'validate_peer', lambda *_args: None)]
            with tempfile.TemporaryDirectory() as temporary, ExitStack() as patches:
                for owner, name, replacement in replacements:
                    patches.enter_context(patch.object(owner, name, replacement))
                output = Path(temporary)/'campaign'
                native = {key: Path(key) for key in ('capsule_authoring', 'latent', 'latentd')}
                if fail:
                    with self.assertRaisesRegex(ValueError, 'capacity-trap'):
                        node.run(Path('artifact'), native, output, deadline=10**20)
                    stage = 'capacity-2-3-3'
                    self.assertEqual(read_json(output/'FAILED.json')['stage'], stage)
                    self.assertFalse((output/'qualification.json').exists())
                    self.assertFalse(any(label == stage+'-fresh' for label, _, _ in calls))
                    return
                result = node.run(Path('artifact'), native, output, deadline=10**20)
                self.assertEqual(result['invocations'], 17)
                self.assertEqual(len(result['cases']), 17)
                self.assertEqual(sum(call['installation_refusal'] for _, _, call in calls), 1)
        exercise(False)
        exercise(True)

    def row(self):
        return {'processReaped': True, 'exitCode': 0, 'decoded': ['1:'+node.EXPECTED[0]],
            'response': {'outcomeKnown': True, 'category': 'success', 'data': {'resolvedRevision': {'exact': True},
                'consumption': {'outboundRequests': '0', 'cpuFuel': '17', 'peakMemoryBytes': '100'}}}}

    def test_results_bind_original_budget_revision_and_managed_oracle(self):
        row = self.row(); budget = {'cpuFuel': 1000000000, 'memoryBytes': 134217728}
        node.checked(row, 0, {'exact': True}, budget)
        for mutate in (lambda r: r.update(processReaped=False),
                       lambda r: r.update(decoded=['1:tasks:accepted']),
                       lambda r: r['response'].update(outcomeKnown=False),
                       lambda r: r['response']['data'].update(resolvedRevision={}),
                       lambda r: r['response']['data']['consumption'].update(outboundRequests='1'),
                       lambda r: r['response']['data']['consumption'].update(cpuFuel=True)):
            changed = copy.deepcopy(row); mutate(changed)
            with self.assertRaises((WorkflowError, ValueError)):
                node.checked(changed, 0, {'exact': True}, budget)

    def test_zero_native_terminal_never_becomes_typed_exception_or_application_success(self):
        row = self.row(); row.update(exitCode=4, decoded=[])
        row['response'].update(category='platform-failure', error={'code': 'guest-trap'})
        budget = {'cpuFuel': 1000000000, 'memoryBytes': 134217728}
        result = node.checked(row, 7, {'exact': True}, budget, installation_refusal=True)
        self.assertFalse(result['originalManagedExceptionTransported'])
        self.assertFalse(result['diagnosticCauseIndependentlyTyped'])
        for code in ('resource-exhausted', 'permission-denied', 'deadline-exceeded'):
            changed = copy.deepcopy(row); changed['response']['error']['code'] = code
            with self.subTest(code=code), self.assertRaises((WorkflowError, ValueError)):
                node.checked(changed, 7, {'exact': True}, budget, installation_refusal=True)
        with self.assertRaises((WorkflowError, ValueError)):
            node.checked(row, 7, {'exact': True}, budget)

    def test_partial_failure_is_retained_and_cleanup_cannot_replace_primary_exception(self):
        original = ValueError('synthetic public primary')
        class Owner:
            def exited(self): raise original
        class Process:
            owner = Owner()
            def close(self): raise RuntimeError('synthetic cleanup')
        class Client:
            deadline = 10**20
            evidence = Path('unused-control-directory')
        peer = type('Peer', (), {'observation': lambda _: {'requests': []}, 'origin': lambda _: {'host': '127.0.0.1', 'port': 1}})()
        with patch.object(node, 'selected_revision', return_value={}), patch.object(node, 'start_call', return_value=Process()), \
                patch.object(node, 'retain_partial') as retained, patch.object(node, 'write_json'):
            with self.assertRaises(ValueError) as caught:
                node.invoke(Client(), None, {}, peer, None, 0, 'control')
        self.assertIs(caught.exception, original)
        retained.assert_called_once()

    def test_periodic_closed_diagnostic_is_never_a_qualified_capacity_outcome(self):
        budget = {'cpuFuel': 1000000000, 'memoryBytes': 134217728}
        row = self.row(); row['decoded'] = ['1:'+node.EXPECTED[3]]
        node.checked(row, 3, {'exact': True}, budget)
        for value in ('periodic:diagnostic:2:fixture-assertion',
                      'periodic:diagnostic:6:admission-refused',
                      'periodic:diagnostic:7:unknown'):
            failed = copy.deepcopy(row); failed['decoded'] = ['1:'+value]
            with self.subTest(value=value), self.assertRaises(WorkflowError):
                node.checked(failed, 3, {'exact': True}, budget)


if __name__ == '__main__':
    unittest.main()
