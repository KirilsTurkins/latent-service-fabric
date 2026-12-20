"""The existing native startup report survives reader failure without raw text."""
from contextlib import nullcontext
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import node_startup_observation as observation
from tools import phase2_operator_process as process
from tools import qualify_go_node_stop as reference


def report():
    return {'schemaVersion': observation.SCHEMA, 'startupSucceeded': False,
        'terminalFailure': {'owner': 'platform', 'reason': 'unavailable'},
        'observations': [{'stage': 'auditCatalog',
            'failure': {'owner': 'storage', 'reason': 'corrupt'}}],
        'truncated': False, 'shutdown': None}


def encoded(value=None):
    return json.dumps(report() if value is None else value).encode() + b'\n'


class SupervisorStartupObservation(unittest.TestCase):
    def output(self, stderr, stdout=b"", *, retain=True):
        from tools.dev_workflow import node_output

        # Use the same stream decoder on every frontend platform. Fragment
        # records across reads and finish each pipe with its own EOF.
        child = SimpleNamespace(stdout=object(), stderr=object())

        def chunks(process):
            for stream, data in ((process.stderr, stderr), (process.stdout, stdout)):
                for offset in range(0, len(data), 97):
                    yield stream, data[offset:offset + 97]
                yield stream, b""

        with patch.object(node_output, "pipe_chunks", chunks):
            output = node_output.NodeOutput(child, ["private-token"] if retain else None)
            output.finish()
            return output

    def drain(self, stderr, stdout=b""):
        return self.output(stderr, stdout).startup_failure()

    def test_only_a_live_child_reporting_the_configured_listener_can_start_readiness(self):
        import time
        from tools.dev_workflow.common import DevError

        config = {"nodeId": "owned", "bind": "127.0.0.1:38081"}
        event = {"schemaVersion": "latent.standalone.status.v1", "event": "started",
                 "nodeId": config["nodeId"], "endpoint": config["bind"], "providers": [{"kind": "http"}]}
        deadline = time.monotonic() + 10
        for kind in ("started", "ready"):
            output = self.output(b"private-token\n", encoded(dict(event, event=kind)), retain=False)
            self.assertEqual(output.bound(config, lambda: False, deadline), event["providers"])
            self.assertEqual(output.logs(), "")
            with self.assertRaisesRegex(DevError, "owned-runtime-exited"):
                output.bound(config, lambda: True, deadline)
        for stderr, stdout in ((encoded(event), b""), (b"", encoded(event)[:-1]),
                               (b"", encoded(dict(event, nodeId="different"))),
                               (b"", encoded(dict(event, endpoint="127.0.0.1:38082")))):
            with self.subTest(stdout=stdout), self.assertRaisesRegex(DevError, "node-startup-identity"):
                self.output(stderr, stdout).bound(config, lambda: False, deadline)

    def test_only_the_closed_report_survives_the_node_exit(self):
        raw = b"private-token\n" + encoded() + b"latentd: startup: unavailable\n"
        self.assertEqual(self.drain(raw), report())
        self.assertIsNone(self.drain(b"", raw))

    def test_protected_startup_and_event_binding_refusals_remain_closed(self):
        for reason in ("admission-restart-clock-floor", "configured-bindings-differ-from-durable-definitions",
                       "requirements-missing", "requirements-mismatch", "contract-mismatch",
                       "provider-mismatch", "credential-mismatch"):
            with self.subTest(reason=reason):
                value = report()
                row = value["observations"][0]
                value["terminalFailure"] = {"owner": "authority", "reason": reason}
                stage = "supplyChainCatalog" if reason.startswith("admission-") else "effectAuthority"
                row.update(stage=stage, failure=value["terminalFailure"])
                self.assertEqual(self.drain(encoded(value)), value)
                row["failure"]["reason"] += ":private"
                self.assertIsNone(self.drain(encoded(value)))

    def test_ambiguous_truncated_oversized_and_post_ready_reports_are_omitted(self):
        for raw in (encoded() * 2, encoded()[:-1], encoded() + b"truncated",
                    encoded() + b"x" * 17000 + b"\n", b"a private line\n" * 18000 + encoded(),
                    encoded({**report(), "message": "private-token"})):
            with self.subTest(length=len(raw)):
                self.assertIsNone(self.drain(raw))
        ready = b'{"schemaVersion":"latent.standalone.status.v1","event":"started"}\n'
        self.assertIsNone(self.drain(encoded(), ready))


class NodeStartupObservation(unittest.TestCase):
    def test_closed_native_report_is_distinct_from_legacy_single_line_and_has_no_success_credit(self):
        raw = encoded() + b'latentd: startup: unavailable\n'
        self.assertEqual(process.startup_diagnostic(raw), 'unavailable')
        self.assertEqual(observation.observe(raw), {
            'status': 'observed', 'qualification': False, 'report': report()})
        self.assertEqual(process.startup_diagnostic(b'latentd: startup: unavailable\n'),
                         'startup-unavailable')

    def test_container_clock_refusal_requires_the_matching_stage_report_and_terminal_line(self):
        from tools.container_runtime.qualification_probes import rejected_corrupt_clock

        failure = {'owner': 'platform', 'reason': 'corrupt-artifact'}
        row = {'stage': 'supplyChainCatalog', 'failure': failure}
        value = {**report(), 'terminalFailure': failure, 'observations': [row]}
        terminal = b'latentd: startup: corrupt-artifact\n'
        valid = encoded(value) + terminal
        self.assertTrue(rejected_corrupt_clock(valid))
        for raw in (terminal, encoded(value), terminal + encoded(value), valid + terminal,
                    encoded(value) + b'latentd: startup: unavailable\n', b'other\n' + valid,
                    encoded({**value, 'truncated': True}) + terminal,
                    encoded({**value, 'terminalFailure': report()['terminalFailure']}) + terminal,
                    encoded({**value, 'observations': [row, row]}) + terminal,
                    encoded({**value, 'observations': [{**row, 'stage': 'auditCatalog'}]}) + terminal,
                    encoded({**value, 'observations': [{**row, 'failure': report()['terminalFailure']}]}) + terminal):
            with self.subTest(raw=raw):
                self.assertFalse(rejected_corrupt_clock(raw))

    def test_unknown_private_extra_and_wrong_numeric_or_owner_fields_fail_closed(self):
        values = []
        for key, value in [('private', 'private-fixture-secret'), ('startupSucceeded', 0),
                           ('truncated', 0), ('shutdown', {}), ('schemaVersion', 'private-schema')]:
            selected = report(); selected[key] = value; values.append(selected)
        for key, value in [('owner', 'private'), ('reason', 'private'), ('private', 'secret')]:
            selected = report(); selected['terminalFailure'][key] = value; values.append(selected)
        for key, value in [('stage', 'privateStage'), ('stage', []), ('private', 'secret')]:
            selected = report(); selected['observations'][0][key] = value; values.append(selected)
        selected = report(); selected['observations'][0]['failure']['private'] = 'secret'; values.append(selected)
        selected = report(); selected['observations'][0]['failure']['reason'] = 'private'; values.append(selected)
        for value in values:
            with self.subTest(value=value):
                actual = observation.observe(encoded(value))
                self.assertEqual(actual, {'status': 'unavailable', 'qualification': False})
                self.assertNotIn('secret', json.dumps(actual))

    def test_duplicate_reports_keys_partial_truncated_and_excessive_reports_are_not_evidence(self):
        selected = report(); selected['truncated'] = True
        too_many = report(); too_many['observations'] *= 33
        duplicate = encoded().replace(b'"truncated": false', b'"truncated": false, "truncated": false')
        for raw in (b'', encoded() + encoded(), duplicate, encoded()[:-5], encoded(selected),
                    encoded(too_many), b'x' * 262145, b'x' * 16385 + encoded(), None):
            with self.subTest(size=len(raw) if raw is not None else None):
                self.assertEqual(observation.observe(raw), {'status': 'unavailable', 'qualification': False})

    def test_ordinary_stderr_does_not_enter_the_closed_observation(self):
        raw = b'private fixture path or credential\n' + encoded() + b'private output\n'
        actual = observation.observe(raw)
        self.assertEqual(actual['report'], report())
        self.assertNotIn('private', json.dumps(actual))

    def test_actual_process_startup_exit_keeps_error_and_attaches_closed_report(self):
        node = SimpleNamespace(drain=lambda: None, buffers=[bytearray(), bytearray(encoded())],
                               owner=SimpleNamespace(exited=lambda: True))
        with patch.object(process.time, 'monotonic', return_value=1.0):
            with self.assertRaisesRegex(process.WorkflowError, '^node-startup-exit-unavailable$') as failed:
                process.Process.line(node, 2.0)
        self.assertEqual(getattr(failed.exception, 'startup_failure', None), {
            'status': 'observed', 'qualification': False, 'report': report()})

    def test_go_failed_programme_retains_closed_startup_report_and_original_failure(self):
        error = process.WorkflowError('node-startup-exit-unavailable')
        error.startup_failure = observation.observe(encoded())
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            client = SimpleNamespace(environment={})
            with patch.object(reference, 'RecordingClient', return_value=client), \
                    patch.object(reference, 'owned_cancellation', return_value=nullcontext(None)), \
                    patch.object(reference, 'configuration', return_value=output / 'node.json'), \
                    patch.object(reference, 'connect', side_effect=error):
                with self.assertRaises(process.WorkflowError) as failed:
                    reference.programme({'latent': Path('latent'), 'latentd': Path('latentd')},
                        output, output, positive_timers=True)
            self.assertIs(failed.exception, error)
            retained = json.loads((output / 'pending/FAILED.json').read_bytes())
            self.assertEqual(retained['failedNodeStartup'], error.startup_failure)
            self.assertEqual(retained['status'], 'failed')
            self.assertNotIn('restart', retained)


if __name__ == '__main__':
    unittest.main()
