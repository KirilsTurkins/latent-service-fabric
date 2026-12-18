"""Synthetic conductor orchestration; no browser, guest, grant or physical owner proof."""
from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import signal
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from tools.stateful_reference_browser_protocol import BrowserProtocolError, MAX_MESSAGE_BYTES
from tools.tests.test_stateful_reference_browser_protocol import fixture, phase_messages, sha


class WorkflowFailure(RuntimeError):
    pass


class Scenario:
    def __init__(self, count=1):
        self.sources, self.receipt = fixture(count)
        self.count = count
        self.trace, self.evidence, self.attestations = [], [], []
        self.messages = [message for row in self.receipt["observations"] for message in phase_messages(row)]
        self.returncode, self.trailing, self.finished = 0, b"", True
        self.close_error = self.read_error = self.source_error = None
        self.attest_error = self.fail_language = None
        self.pad_receipt = False
        self.process = None

    def input(self):
        plans = []
        for i, source in enumerate(self.sources):
            entities = {entity: {"directory": "/synthetic/" + source["language"] + "/" + entity,
                                 "publication": source["publication"] if entity == "alice" else "publication:" + sha(800 + i),
                                 "resultPolicy": "draft-result", "statePolicies": ["draft-state"], "grants": []}
                        for entity in ("alice", "bob")}
            plans.append({"language": source["language"], "entities": entities})
        return {"schemaVersion": "latent.stateful-reference.conductor-input.v1", "scope": self.receipt["scope"],
                "cli": "/synthetic/latent", "node": "/synthetic/node", "operatorConfiguration": "/synthetic/operator.json",
                "aliceConfiguration": "/synthetic/alice.json", "backends": plans,
                "browser": {"origin": "http://stateful.localhost:19092", "toolchain": "/synthetic/toolchain",
                            "chrome": "/synthetic/chrome", "frontend": {"client": {"digest": sha(42)}}, "users": []}}

    def load(self):
        scenario = self

        def require(condition, reason):
            if not condition:
                raise WorkflowFailure(reason)

        def write_json(path, value):
            with path.open("xb") as stream:
                stream.write(json.dumps(value).encode())
            path.chmod(0o600)

        def fresh(path):
            path.mkdir()
            return path

        class Backend:
            @classmethod
            def read(cls, language, entity, directory, publication):
                if scenario.source_error:
                    raise scenario.source_error
                value = deepcopy(next(row for row in scenario.sources if row["language"] == language))
                value.update(entity=entity, publication=publication)
                return SimpleNamespace(language=language, entity=entity, publication=publication,
                                       observation=lambda: deepcopy(value))

        class Evidence:
            def __init__(self, path):
                self.path = path
            def record(self, name, value):
                scenario.trace.append("evidence-" + name)
                scenario.evidence.append((name, deepcopy(value)))
            def summary(self):
                return {"count": len(scenario.evidence)}

        class Client:
            def __init__(self, executable, directory, cancellation, deadline, evidence, **kwargs):
                self.calls, self.directory, self.evidence = 0, directory, evidence

        def select(client, backend, **kwargs):
            scenario.trace.append("select-" + backend.language)
            client.calls += 13 if kwargs.get("install_triggers", True) else 3
            return {"language": backend.language, "entity": backend.entity}

        def attest_originals(client, backend, observed):
            scenario.trace.append("attest-" + backend.language)
            scenario.attestations.append(backend.language)
            # Four original commands and six effect lookups per language.
            for _ in range(10):
                client.calls += 1
                require(client.calls <= 256, "per-client-call-limit")
                client.evidence.record(f"cli-{client.calls:03d}-process", {"synthetic": True})
            if scenario.attest_error and backend.language == scenario.fail_language:
                raise scenario.attest_error
            return [{"synthetic": True}]

        class Process:
            def __init__(self, argv, cwd, environment, cancellation, maximum):
                require(maximum == 262144, "unchanged-output-budget")
                actual_inputs = json.loads(Path(argv[-1]).read_bytes())
                require(actual_inputs["backends"] == scenario.sources, "exact-source-pins")
                frames = [json.dumps(value).encode() + b"\n" for value in scenario.messages]
                final = json.dumps(scenario.receipt).encode()
                if scenario.pad_receipt:
                    require(len(final) <= MAX_MESSAGE_BYTES, "synthetic-receipt-bound")
                    final += b" " * (MAX_MESSAGE_BYTES - len(final))
                frames.append(final + b"\n" + scenario.trailing)
                wire = b"".join(frames)
                self.chunks = [wire[i:i + 4096] for i in range(0, len(wire), 4096)]
                self.buffers = [bytearray(), bytearray(b"Authorization: Bearer synthetic-secret")]
                self.streams = [object(), None]
                self.closed, self.total = False, len(self.buffers[1])
                self.owner = SimpleNamespace(process=SimpleNamespace(pid=12345678), exited=lambda: False, finished=False)
                scenario.process = self
            def drain(self):
                if scenario.read_error:
                    raise scenario.read_error
                if self.chunks:
                    data = self.chunks.pop(0)
                    self.total += len(data)
                    self.buffers[0].extend(data)
                else:
                    self.streams[0] = None
            def complete(self, deadline):
                scenario.trace.append("complete-process")
                while self.chunks:
                    self.drain()
                self.owner.finished = scenario.finished
                return SimpleNamespace(returncode=scenario.returncode, stdout=bytes(self.buffers[0]),
                                       stderr=bytes(self.buffers[1]))
            def close(self):
                scenario.trace.append("close-process")
                self.closed, self.owner.finished = True, scenario.finished
                if scenario.close_error:
                    raise scenario.close_error

        modules = {}
        definitions = {
            "tools.build_observation": {"build_environment": lambda _: {}},
            "tools.build_process_signals": {"owned_cancellation": lambda: nullcontext(object())},
            "tools.java_transaction_qualification.evidence": {"Evidence": Evidence, "RecordingClient": Client},
            "tools.phase2_operator_process": {"Process": Process, "require": require, "write_json": write_json},
            "tools.rust_capsule_project": {"fresh": fresh},
            "tools.stateful_reference_conductor": {"Backend": Backend, "attest_originals": attest_originals,
                "decode": json.loads, "prepare_frontend": lambda *_: {"synthetic": True},
                "regular": lambda parent, name, maximum: (parent / name).read_bytes(), "select": select},
            "tools.stateful_reference_deployment": {"HOST": "stateful.localhost:19092"},
        }
        for name, members in definitions.items():
            modules[name] = ModuleType(name)
            vars(modules[name]).update(members)
        source = Path(__file__).resolve().parents[1] / "run_stateful_reference_browser.py"
        spec = importlib.util.spec_from_file_location("tools._synthetic_browser_conductor_test", source)
        module = importlib.util.module_from_spec(spec)
        # Only the existing external process/operator boundaries are doubled.
        # The real run(), new parser, state machine and finalizer execute intact.
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(module)
        publish = module.write_receipt

        def traced_receipt(path, value):
            scenario.trace.append("write-receipt")
            publish(path, value)

        module.write_receipt = traced_receipt
        return module

    def execute(self):
        module = self.load()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "inputs.json", root / "run"
            source.write_text(json.dumps(self.input()))
            try:
                with patch.object(module.os, "kill") as kill:
                    module.run(source, output)
                self.signals = kill.call_args_list
            finally:
                path = output / "receipt.json"
                self.saved = json.loads(path.read_bytes()) if path.exists() else None
        return self.saved


class OrchestrationControls(unittest.TestCase):
    def test_report_supports_six_backend_inventory_without_widening_input_fixtures(self):
        module = Scenario().load()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "receipt.json"
            with self.assertRaisesRegex(BrowserProtocolError, "browser-receipt-byte-bound"):
                module.write_receipt(path, {"data": "x" * (1024 * 1024)})
            self.assertFalse(path.exists())
            record = {"data": "x" * 300000}
            module.write_receipt(path, record)
            self.assertEqual(json.loads(path.read_bytes()), record)
            with self.assertRaises(FileExistsError):
                module.write_receipt(path, {"data": "other"})

    def test_exact_single_and_full_six_phase_paths(self):
        for count in (1, 6):
            case = Scenario(count)
            case.pad_receipt = count == 6
            with self.subTest(count=count):
                saved = case.execute()
                self.assertTrue(saved["passed"] and saved["coreBrowserQualified"] and saved["browserProcessReaped"])
                self.assertFalse(saved["phase4ApplicationQualified"] or saved["retryAuthorized"])
                self.assertEqual(case.attestations, [row["language"] for row in case.sources])
                names = [name for name, _ in case.evidence if name.startswith("alice-cli-")]
                self.assertEqual(names, [f"alice-cli-{n:03d}-process" for n in range(1, count * 10 + 1)])
                self.assertEqual(len(case.signals), count)
                self.assertTrue(all(call.args == (12345678, signal.SIGUSR1) for call in case.signals))
                self.assertLess(case.trace.index("complete-process"), case.trace.index("attest-rust"))
                self.assertLess(case.trace.index("close-process"), case.trace.index("write-receipt"))
                self.assertNotIn("synthetic-secret", json.dumps((saved, case.evidence)))
                self.assertEqual(len(saved["remainingApplicationGates"]), 6)

    def test_bad_receipt_is_not_retained_or_attested(self):
        case = Scenario()
        case.receipt["observations"][0]["backendInput"]["componentDigest"] = sha(999)
        with self.assertRaisesRegex(BrowserProtocolError, "observation-backend"):
            case.execute()
        self.assertEqual(case.attestations, [])
        self.assertNotIn("browser-receipt", [name for name, _ in case.evidence])
        self.assertFalse(case.saved["passed"] or case.saved["coreBrowserQualified"])
        self.assertEqual(case.saved["failureStage"], "browser-receipt")
        self.assertTrue(case.saved["browserProcessReaped"])

    def test_phase_completion_cannot_substitute_originals(self):
        case = Scenario()
        case.messages[1]["originalCommandIds"].reverse()
        with self.assertRaisesRegex(BrowserProtocolError, "completion-originals"):
            case.execute()
        self.assertEqual(case.attestations, [])
        self.assertFalse(case.saved["passed"])

    def test_exit_trailing_bytes_or_unreaped_owner_stop_attestation(self):
        for name, value in (("returncode", 1), ("trailing", b"extra-untrusted-frame\n"), ("finished", False)):
            case = Scenario()
            setattr(case, name, value)
            with self.subTest(name=name), self.assertRaises(WorkflowFailure):
                case.execute()
            self.assertEqual(case.attestations, [])
            self.assertFalse(case.saved["passed"] or case.saved["coreBrowserQualified"])
            self.assertEqual(case.saved["failureStage"], "browser-retirement")
            self.assertNotIn("extra-untrusted-frame", json.dumps((case.saved, case.evidence)))

    def test_original_attestation_failure_keeps_actual_failing_language(self):
        case = Scenario(3)
        case.attest_error, case.fail_language = WorkflowFailure("synthetic-secret"), "c"
        with self.assertRaises(WorkflowFailure) as caught:
            case.execute()
        self.assertIs(caught.exception, case.attest_error)
        self.assertEqual(case.attestations, ["rust", "c"])
        self.assertEqual(case.saved["failureStage"], "original-attestation")
        self.assertEqual(case.saved["failureLanguage"], "c")
        self.assertFalse(case.saved["passed"])
        self.assertNotIn("synthetic-secret", json.dumps((case.saved, case.evidence)))

    def test_cancellation_keeps_primary_error_when_close_fails(self):
        case = Scenario()
        case.read_error, case.close_error = KeyboardInterrupt(), OSError("synthetic-secret")
        with self.assertRaises(KeyboardInterrupt) as caught:
            case.execute()
        self.assertIs(caught.exception, case.read_error)
        self.assertFalse(case.saved["passed"] or case.saved["coreBrowserQualified"])
        self.assertEqual(case.saved["browserCleanupFailureType"], "OSError")
        self.assertEqual(case.saved["failureType"], "KeyboardInterrupt")

    def test_cleanup_failure_revokes_completed_observations(self):
        case = Scenario()
        case.close_error = OSError("synthetic-secret")
        with self.assertRaises(OSError) as caught:
            case.execute()
        self.assertIs(caught.exception, case.close_error)
        self.assertEqual(case.attestations, ["rust"])
        self.assertFalse(case.saved["passed"] or case.saved["coreBrowserQualified"])
        self.assertEqual(case.saved["failureStage"], "browser-retirement")

    def test_source_failure_has_no_child_and_retains_refusal(self):
        case = Scenario()
        case.source_error = WorkflowFailure("synthetic-secret")
        with self.assertRaises(WorkflowFailure):
            case.execute()
        self.assertIsNone(case.process)
        self.assertFalse(case.saved["passed"] or case.saved["browserProcessReaped"])
        self.assertEqual(case.saved["failureStage"], "source-attestation")
        self.assertEqual(case.saved["failureLanguage"], "rust")
        self.assertNotIn("synthetic-secret", json.dumps(case.saved))


if __name__ == "__main__":
    unittest.main()
