"""The shipped C link inputs are a fixed subset of the pinned Zig build."""
from pathlib import Path
import tempfile
import unittest

from tools.build_observation import file_identity
from tools.c_guest import zig_reactor
from tools.c_guest.compiler import Compiler


class ReactorTests(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.root = Path(tree.name)
        self.objects = self.root / "o"
        self.sdk = self.root / "sdk"
        self.target = self.sdk / "zig-reactor"
        self.sdk.mkdir()
        self.paths = {"zig": self.root / "zig/zig", "wit-bindgen": self.sdk / "bin/wit-bindgen",
                      "wasm-tools": self.sdk / "bin/wasm-tools"}
        for file in ("crt1-reactor.o", "libcompiler_rt.a", "libzigc.a", "libc.a", "extra.a", "probe.o"):
            self.write("original", file, file.encode())

    def write(self, entry, file, data):
        directory = self.objects / entry
        directory.mkdir(parents=True, exist_ok=True)
        (directory / file).write_bytes(data)

    def test_only_the_four_runtime_inputs_are_linked_in_order(self):
        self.write("other", "crt1-reactor.o", b"crt1-reactor.o")
        zig_reactor.collect(self.objects, self.target)
        inputs, flags = zig_reactor.installed(self.paths)
        self.assertEqual([p.name for p in inputs.values()],
                         ["crt1-reactor.o", "libc.a", "libzigc.a", "libcompiler_rt.a"])
        self.assertEqual(flags[0], "-nostdlib")
        self.assertEqual([Path(flags[n]).name for n in (2, 4, 6, 8)],
                         ["wasm-wasi-musl", "generic-musl", "wasm32-wasi-any", "any-wasi-any"])
        self.assertEqual(flags[9:], list(map(str, inputs.values())))
        self.assertEqual(set(self.target.iterdir()), set(inputs.values()))

    def test_ambiguous_capture_does_not_choose_an_archive(self):
        self.write("other", "libc.a", b"unrelated")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            zig_reactor.collect(self.objects, self.target)

    def test_changed_installation_rejected(self):
        zig_reactor.collect(self.objects, self.target)
        (self.target / "libc.a").unlink()
        (self.target / "fake.a").write_bytes(b"another")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            zig_reactor.installed(self.paths)

    def test_archive_replacement_changes_the_observed_material(self):
        zig_reactor.collect(self.objects, self.target)
        compiler = Compiler.__new__(Compiler)
        compiler.isolation = None
        self.assertEqual(compiler.reactor_flags, ())
        compiler.paths = dict(self.paths)
        compiler.materials = {}
        compiler.select_kit_reactor()
        self.assertEqual(len(compiler.materials), 4)
        name = "c-wasi-libc"
        archive = compiler.paths[name]
        self.assertEqual(compiler.materials[name], file_identity(archive, name))
        archive.write_bytes(b"libX.a")
        self.assertNotEqual(compiler.materials[name], file_identity(archive, name))

    def test_captured_dependency_build_cannot_add_kit_archives(self):
        compiler = Compiler.__new__(Compiler)
        compiler.isolation = object()
        with self.assertRaisesRegex(ValueError, "unexpected"):
            compiler.select_kit_reactor()
