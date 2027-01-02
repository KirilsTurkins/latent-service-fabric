"""The fixed native stream fixture is prepared explicitly and checked without rebuilding."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import prepare_workspace_stream as stream


class WorkspaceStreamTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.directory = self.root / "target/make test/stream"
        self.wat = self.root / stream.WAT
        self.wat.parent.mkdir(parents=True)
        self.wat.write_bytes(b"(component)")
        (self.root / "tools").mkdir()
        (self.root / "tools/toolchain.toml").write_text('[contracts]\nwasm-tools = "1.256.0"\n')
        self.enterContext(patch.object(stream, "ROOT", self.root))
        self.output = self.enterContext(patch.object(stream.subprocess, "check_output",
                                                    side_effect=self.probe))
        self.compiler = self.enterContext(patch.object(stream.subprocess, "run",
                                                      side_effect=self.compile_fixture))
        self.version = "wasm-tools 1.256.0 (build)"

    def test_fixture_identity_is_bounded_and_changes_are_observed(self):
        path = self.root / "fixture.wasm"
        for raw in (b"", b"not-a-wasm-component", b"\0asm" + b"0" * 65536):
            path.write_bytes(raw)
            with self.assertRaises((ValueError, OSError)):
                stream.fixture_identity(path)
        path.write_bytes(b"\0asm" + b"\x00" * 12)
        first = stream.fixture_identity(path)
        path.write_bytes(b"\0asm" + b"\x01" * 12)
        self.assertNotEqual(stream.fixture_identity(path), first)

    def probe(self, argv, **kwargs):
        if argv == ["git", "cat-file", "blob", "HEAD:" + stream.WAT]:
            return b"(component)"
        self.assertEqual(argv, ["wasm-tools", "--version"])
        return self.version

    def compile_fixture(self, argv, **kwargs):
        self.assertEqual(argv[:3], ["wasm-tools", "parse", "-o"])
        self.assertTrue(kwargs["check"])
        self.assertEqual(kwargs["input"], b"(component)")
        Path(argv[3]).write_bytes(b"\0asm\r\0\1\0test")

    def test_check_never_builds_and_prepare_reuses_intact_inputs(self):
        with self.assertRaisesRegex(ValueError, "workspace-prepare"):
            stream.stream_component(self.directory, prepare=False)
        self.assertFalse(self.directory.exists())
        self.compiler.assert_not_called()
        component = stream.stream_component(self.directory, prepare=True)
        self.version = "unavailable"
        for prepare in (False, True):
            self.assertEqual(stream.stream_component(self.directory, prepare=prepare), component)
        self.compiler.assert_called_once()
        self.assertEqual(sum(call.args[0][0] == "wasm-tools" for call in self.output.call_args_list), 1)

    def test_invalid_inputs_cannot_be_reused_or_silently_overwritten(self):
        component = stream.stream_component(self.directory, prepare=True)
        component.write_bytes(b"\0asm\r\0\1\0changed")
        for prepare in (False, True):
            with self.assertRaisesRegex(ValueError, "stream fixture changed"):
                stream.stream_component(self.directory, prepare=prepare)
        self.compiler.assert_called_once()
        self.assertTrue(component.read_bytes().endswith(b"changed"))

    def test_refuse_dirty_source_wrong_compiler_or_foreign_destination(self):
        with self.assertRaisesRegex(ValueError, "under target"):
            stream.stream_component(self.root / "unrelated", prepare=True)
        self.version = "wasm-tools 1.256.01"
        with self.assertRaisesRegex(ValueError, "requires wasm-tools 1.256.0"):
            stream.stream_component(self.directory, prepare=True)
        self.wat.write_bytes(b"(component (type (list u32)))")
        with self.assertRaisesRegex(ValueError, "committed"):
            stream.stream_component(self.directory, prepare=True)
        self.assertFalse(self.directory.exists())
        self.compiler.assert_not_called()
