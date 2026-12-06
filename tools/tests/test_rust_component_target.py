"""Exercise the reviewed Rust target through project creation, compilation and Cargo resolution."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import rust_application_dependencies as dependencies
from tools import rust_capsule_build as compiler
from tools import rust_capsule_project as project
from tools import rust_standard_logging_inputs as runtime


class ComponentTargetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = project.create(self.root / 'application', 'greeting')
        self.files = project.snapshot(self.project)

    def test_existing_project_and_historical_tool_lock_keep_the_same_target(self):
        config = json.loads(self.files['capsule-project.json'])
        self.assertNotIn('target', config)
        pins = json.loads(self.files['sdk-lock.json'])
        pins['toolchain']['rust'].pop('component-target', None)
        files = {**self.files, 'sdk-lock.json': json.dumps(pins).encode()}
        self.assertEqual(compiler.validate_project(files)[0], config)

    def test_owned_thread_project_records_its_target_and_preserves_older_manifests(self):
        owner = project.create(self.root / 'workers', 'greeting', runtime_profile=runtime.THREAD)
        files = project.snapshot(owner)
        config, _ = compiler.validate_project(files)
        self.assertEqual(config['target'], project.COMPONENT_TARGET)
        self.assertEqual(config['runtimeProfile'], runtime.THREAD)
        del config['target']
        files['capsule-project.json'] = json.dumps(config).encode()
        self.assertEqual(compiler.validate_project(files)[0], config)

    def test_wasi_socket_selects_the_shipped_target_and_declares_its_host_interfaces(self):
        owner = project.create(self.root / 'sockets', 'greeting', runtime_profile=runtime.WASI_TCP)
        files = project.snapshot(owner)
        config, _ = compiler.validate_project(files)
        self.assertEqual(config['target'], 'wasm32-wasip2')
        self.assertEqual(config['runtimeProfile'], runtime.WASI_TCP)
        for interface in (b'latent:network/streams@0.1.0', b'latent:network-nonblocking/streams@0.2.0',
                          b'latent:clock/monotonic@0.1.0', b'latent:random/random@0.1.0'):
            self.assertIn(b'import ' + interface, files['wit/world.wit'])
        self.assertIn(b'greet: async func(', files['wit/world.wit'])
        config['target'] = project.COMPONENT_TARGET
        files['capsule-project.json'] = json.dumps(config).encode()
        with self.assertRaisesRegex(ValueError, 'cargo-target-profile-not-maintained'):
            compiler.validate_project(files)

    def test_project_and_captured_graph_reject_host_and_unqualified_component_targets(self):
        path = self.project / 'capsule-project.json'
        config = project.read_json(path)
        candidate = self.root / 'candidate'
        with patch.object(dependencies, 'run_bounded', side_effect=AssertionError('Cargo launched')):
            for target in ('x86_64-unknown-linux-gnu', 'wasm32-wasip2', 'targets/guest.json', None):
                with self.subTest(target=target):
                    path.write_bytes(project.canonical({**config, 'target': target}))
                    with self.assertRaisesRegex(ValueError, 'cargo-target-profile-not-maintained'):
                        compiler.validate_project(project.snapshot(self.project))
                    with self.assertRaisesRegex(ValueError, 'cargo-target-profile-not-maintained'):
                        dependencies.resolve(self.project, candidate)
                    path.write_bytes(project.canonical(config))
                    with self.assertRaisesRegex(ValueError, 'cargo-target-profile-not-maintained'):
                        dependencies.resolve(self.project, candidate, selection={'target': target})
                    self.assertFalse(candidate.exists())

    def test_changed_toolchain_target_and_override_files_are_rejected(self):
        pins = json.loads(self.files['sdk-lock.json'])
        pins['toolchain']['rust']['component-target'] = 'x86_64-unknown-linux-gnu'
        files = {**self.files, 'sdk-lock.json': json.dumps(pins).encode()}
        with self.assertRaisesRegex(ValueError, 'rust-sdk-component-target-differs-from-maintained-target'):
            compiler.validate_project(files)
        (self.project / 'sdk-lock.json').write_bytes(files['sdk-lock.json'])
        with self.assertRaisesRegex(ValueError, 'rust-sdk-component-target-differs-from-maintained-target'):
            dependencies.resolve(self.project, self.root / 'candidate')
        for path in ('.cargo/config.toml', '.cargo/config'):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'Cargo configuration overrides'):
                compiler.validate_project({**self.files, path: b'[build]\ntarget="x86_64-unknown-linux-gnu"\n'})


if __name__ == '__main__':
    unittest.main()
