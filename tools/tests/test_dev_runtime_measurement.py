"""One original invocation bracketed by authenticated, read-only observations."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tools.dev_workflow import cli, common, runtime_measurement as measurement
from tools.dev_workflow.runtime_costs import FIELDS, MEMORY
from tools.sdk_dependency_qualification import first_ownership


class RuntimeMeasurement(unittest.TestCase):
    def test_process_interval_rejects_restarts_and_suppresses_private_fields(self):
        pages = dict(residentBytes=4096, privateBytes=3072, sharedBytes=1024, swapBytes=0,
                     proportionalBytes=3072, anonymousBytes=2048, extra="not-public")
        base = dict(processInstance="a" * 32, rssBytes=4096, peakRssBytes=8192, threads=4,
                    residentPages=pages, extra="not-public")
        with patch("tools.dev_workflow.service.request", side_effect=[
                base, dict(base, threads=5), dict(base, processInstance="b" * 32),
                dict(base, residentPages=dict(pages, privateBytes=0)),
                dict(base, threads=True), OSError("not-public")]):
            first = measurement.process_sample(None)
            sample = measurement.process_interval(first, measurement.process_sample(None))
            self.assertEqual((sample["scope"], sample["before"]["threads"], sample["after"]["threads"]),
                             ("node-process", 4, 5))
            self.assertNotIn("not-public", repr(sample))
            self.assertNotIn("processInstance", repr(sample))
            changed = measurement.process_interval(first, measurement.process_sample(None))
            self.assertEqual(changed["reason"], "runtime-measurement-process-changed")
            for _ in range(3):
                result = measurement.process_interval(first, measurement.process_sample(None))
                self.assertEqual(result["reason"], "runtime-measurement-process-unavailable")

    def test_node_residency_is_independent_of_broker_availability(self):
        from tools.sdk_dependency_qualification import resident_pages
        from tools.sdk_pr_qualification import resident_table
        samples = {key: dict(residentBytes=4096, privateBytes=3072, sharedBytes=1024, swapBytes=0,
                             proportionalBytes=3072, anonymousBytes=2048) for key in ('first', 'warm', 'plain')}
        runtime = dict(residentPages=resident_pages(samples))
        signed = dict(status='passed', builds={'initial': dict(runtime=runtime)})
        report = {'languages': {'typescript': signed}}
        self.assertIn('| typescript | initial | plain | 4 | 3 | 3 | 1 | 2 | 0 |', resident_table(report))
        with patch.dict(signed, status='pending'):
            self.assertEqual(resident_table(report), [])
        for change in (dict(privateBytes=0), dict(proportionalBytes=4097), dict(swapBytes=True),
                       dict(anonymousBytes=1), dict(pid=1)):
            with patch.dict(samples['first'], change), self.assertRaises(ValueError):
                resident_pages(samples)
        del samples['plain']
        with self.assertRaises(ValueError):
            resident_pages(samples)

    def test_retirement_table_keeps_missing_release_times_distinct_from_idle_tenant(self):
        from tools.dev_workflow.runtime_costs import KINDS
        from tools.sdk_dependency_qualification import tenant_retirement
        from tools.sdk_pr_qualification import retirement_table

        tenant = dict(scope='tenant', executionPermission=False, outcome='tenant-sessions-idle',
                      observations=2, sessions='0', occupiedSessionSlots='0', roots='0', liveChildren='0',
                      delegatedBytes='0', retiredWithResources='0', outstandingLedgers='0',
                      resources={kind: dict(held='0', fullRoots='0') for kind in KINDS},
                      memory=dict(confirmedNativeBytes='0', reservedNativeBytes='0',
                                  pendingGrowthBytes='0', runtimePeakSumBytes='0'))
        runtime = dict(tenantAfterWarm=tenant_retirement(tenant))
        report = {'languages': {'rust': dict(status='passed', builds={'initial': dict(runtime=runtime)})}}
        self.assertIn('| rust | initial | n/a | n/a | n/a | n/a | 2 | 0 |', retirement_table(report))
        runtime['firstOwnership'] = {'releaseObservation': dict(samples=3, elapsedMicros=56800)}
        self.assertIn('| rust | initial | 3 | 56.80 | n/a | n/a | 2 | 0 |', retirement_table(report))
        with patch.dict(tenant, outstandingLedgers='1'), self.assertRaises(ValueError):
            tenant_retirement(tenant)

    def test_control_uses_the_same_grants_and_revision_in_a_fresh_activation(self):
        from tools import dev_node_application_probe as probe
        from tools.sdk_dependency_qualification import plain_control
        from tools.sdk_pr_qualification import same_component_table
        with tempfile.TemporaryDirectory() as root:
            location = Path(root) / 'tests'
            location.mkdir()
            case = {'id': 'dependency-output', 'execution': {'grants': ['one']}, 'timeoutMillis': 12000}
            target = location / 'scenarios.json'
            target.write_bytes(common.encode({'scenarios': [case]}))
            probe.add_plain_control(Path(root))
            original, plain = common.decode(target.read_bytes())['scenarios']
            self.assertEqual(original, case)
            self.assertEqual(plain['execution'], case['execution'])
            self.assertEqual(plain['timeoutMillis'], case['timeoutMillis'])
            self.assertEqual((Path(root) / plain['input']).read_bytes(), b'["CTL"]')
            self.assertEqual((Path(root) / plain['expect']['payload']).read_bytes(), b'[{"ok":"CTL"}]')
        usage = {'cpuFuel': '12', 'peakMemoryBytes': '64', 'wallTimeMicros': '20',
                 'childCalls': '0', 'outboundRequests': '0'}
        row = {'id': probe.PLAIN_CASE, 'targetMatches': True, 'outcomeKnown': True, 'category': 'success',
               'status': 'passed', 'activationId': 'new', 'inputSha256': common.digest(probe.PLAIN_INPUT),
               'payloadSha256': common.digest(probe.PLAIN_OUTPUT), 'resolvedRevision': 'rev', 'consumption': usage}
        component = 'sha256:' + 'a' * 64
        identity = {'source': 'source', 'artifacts': {'component': component}, 'testSigning': 'signed',
                    'expectedRevision': 'rev'}
        response = {'selection': [probe.PLAIN_CASE], 'results': [row], 'identity': identity,
                    'environment': 'node', 'passed': True, 'cleanup': 'invocation-results-received-node-retained',
                    'pendingOperation': None, 'invocationClientMicros': {probe.PLAIN_CASE: 72}}
        warm = {'identity': identity, 'results': [{'resolvedRevision': 'rev', 'activationId': 'warm'}]}
        first = {'results': [{'activationId': 'cold'}]}
        sample = probe.plain_control(first, warm, response)
        checked = plain_control(sample, component, False)
        build = {'component': component, 'runtime': {'plainControl': checked, 'warmClientMicros': 94,
                 'warmConsumption': checked['consumption']}}
        table = same_component_table({'languages': {'rust': {'status': 'passed', 'builds': {'initial': build}}}})
        self.assertEqual(sum(line.startswith('| rust |') for line in table), 2)
        for field, value in (('activationId', 'cold'), ('resolvedRevision', 'other'), ('payloadSha256', 'changed')):
            with patch.dict(row, {field: value}), self.assertRaises(common.DevError):
                probe.plain_control(first, warm, response)
        with self.assertRaises(ValueError):
            plain_control(sample, 'different', False)
        with self.assertRaises(ValueError):
            plain_control(sample, component, True)

    def setUp(self):
        self.target = {"deployment": "guest"}
        self.revision = {"publicationId": "pub", "routeGeneration": "7", "releaseDigest": "sha256:component"}
        self.counters = dict.fromkeys((*FIELDS, *MEMORY, "broker_sessions"), "0")
        self.counters.update(broker_session_limit="128", broker_reusable_session_slots="128")
        self.page = {"executionPermission": False,
                     "revision": {"deploymentId": "guest", "componentDigest": "sha256:component",
                                  "publicationId": "pub", "routeGeneration": "7"},
                     "nodeUsage": {"scope": "node", "unavailable": [], "counters": self.counters}}
        self.client = Mock()
        self.client.call.return_value = {"category": "success", "outcomeKnown": True, "data": self.page}

    def test_explicit_node_test_or_watch_only(self):
        for command in (["test", "--environment", "node", "--select", "one"],
                        ["up", "--watch", "--test-select", "one"]):
            args = ["dev", *command, "--workspace", "test-one"]
            self.assertFalse(cli.parser().parse_args(args).measure_runtime)
            self.assertTrue(cli.parser().parse_args([*args, "--measure-runtime"]).measure_runtime)
        for selection, signed, phase4 in (([], True, False), (["a"] * 2, True, False),
                (list(map(str, range(17))), True, False), (["one"], False, False), (["one"], True, True)):
            with self.assertRaises(common.DevError):
                measurement.prepare(self.client, selection, signed, phase4)
        with tempfile.TemporaryDirectory() as root:
            self.client.config = Path(root) / 'config'
            self.client.config.write_bytes(b"selected")
            measurement.prepare(self.client, ["one"], True, False)
            self.client.pin_config.assert_called_once_with(common.digest(b"selected"))
        self.client.call.assert_not_called()

    def test_first_call_charges_and_retirement_exclude_process_totals(self):
        args = self.client, self.target, self.revision
        self.counters.update(broker_memory_registered="10", broker_memory_released="10",
                             broker_store_reuse_reports="10", closed_runtime_tasks_peak_sum="19")
        before = measurement.boundary(*args)
        self.counters.update(broker_memory_registered="11", broker_memory_released="11",
                             broker_store_reuse_reports="11", closed_runtime_tasks_peak_sum="21",
                             closed_runtime_retired_roots="1", broker_native_reserved_peak_sum="4096",
                             broker_native_confirmed_peak_sum="2048", broker_stack_maps="2",
                             broker_stack_unmaps="2", broker_stack_mapped_bytes="128", broker_stack_unmapped_bytes="128")
        observed = measurement.finish(*args, before)
        row = first_ownership(observed)
        self.assertEqual(row["nativeMemory"]["confirmedPeakSumBytes"], 2048)
        self.assertEqual(row["peakSums"]["tasks"], 2)
        self.assertEqual(row["guardedStacks"]["mappings"], 2)
        self.assertEqual(row["releaseObservation"]["samples"], 1)
        self.assertNotIn("broker_memory_registered", str(observed))
        with patch.dict(observed["nativeMemory"], releasedLedgers=0), self.assertRaises(ValueError):
            first_ownership(observed)
        pending = common.DevError("runtime-measurement-pending-release")
        with patch.object(measurement, 'boundary', side_effect=[pending, measurement.boundary(*args)]), \
                patch.object(measurement.time, 'sleep') as sleep:
            delayed = measurement.finish(*args, before)
            self.assertEqual(delayed.pop('releaseObservation')['samples'], 2)
            self.assertEqual(delayed, {key: value for key, value in observed.items() if key != 'releaseObservation'})
            sleep.assert_called_once()
        with patch.object(measurement.time, 'monotonic', side_effect=[0, 0, 5]), \
                patch.dict(self.counters, broker_memory_released="10"):
            self.assertEqual(measurement.finish(*args, before)["reason"], pending.code)
        for key, value in (("broker_memory_released", "12"), ("broker_sessions", "1"),
                           ("broker_stack_maps", "3"), ("broker_store_reuse_reports", "12"),
                           ("broker_store_quarantine_reports", "1"), ("broker_session_limit", "00")):
            with patch.dict(self.counters, {key: value}):
                self.assertEqual(measurement.finish(*args, before)["status"], "unavailable")
        with patch.dict(self.page["revision"], routeGeneration="8"), self.assertRaises(common.DevError):
            measurement.boundary(*args)
        self.client.call.side_effect = OSError("private")
        missing = measurement.finish(*args, before)
        self.assertNotIn("private", str(missing))
        self.assertEqual(missing["status"], "unavailable")
        self.assertTrue(all(call.args[:2] == ("capability", "list") for call in self.client.call.call_args_list))
