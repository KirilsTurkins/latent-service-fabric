"""Exercise the reviewed Rust target through project creation, compilation and Cargo resolution."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import rust_application_dependencies as dependencies
from tools import rust_capsule_build as compiler
from tools import rust_capsule_project as project
from tools import rust_standard_logging_inputs as runtime
from tools import rust_wasi_socket as socket_runtime
from tools import rust_wasi_socket_compose as compose
from tools import dev_rust_socket_runtime as installed


class ComponentTargetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = project.create(self.root / 'application', 'greeting')
        self.files = project.snapshot(self.project)

    def test_assembled_sdk_shares_one_locked_fetch_and_contains_each_profile(self):
        from tools import dev_tool_distribution as distribution
        from tools.dotnet_guest import composer
        builds = []

        def prepare(destination, **options):
            builds.append(options)
            destination.mkdir()
            (destination / 'INSTALL-COMPLETE.json').write_text(json.dumps({'profile': options['profile']}))

        tools = {name: Path(name) for name in ('cargo', 'rustc', 'wasm-tools')}
        with patch.object(composer, 'download', return_value=b'composer') as download, \
                patch.object(socket_runtime, 'prepare', side_effect=prepare):
            providers = installed.build_sources(self.root / 'prepared', tools)
        download.assert_called_once_with()
        self.assertEqual(set(providers), runtime.WASI_SOCKETS)
        self.assertEqual([row['fetch'] for row in builds], [True] + [False] * (len(providers) - 1))
        self.assertEqual(len({row['cargo_home'] for row in builds}), 1)
        payload = self.root / 'payload'
        distribution.recipe(payload, 'rust', rust_socket_profiles=tuple(providers), rust_thread_runtime=True,
                            rust_socket_target_c=True)
        for module in ('rust_wasi_cc', 'dev_managed_tools'):
            self.assertTrue((payload / 'recipe/tools' / (module + '.py')).is_file())
        for profile in (*providers, runtime.TCP_NAMED):
            for name in runtime.source_build_inputs(profile):
                self.assertEqual((payload / 'recipe' / name).read_bytes(), (project.ROOT / name).read_bytes())

    def test_installed_standard_facilities_require_the_selected_receipt(self):
        from tools import dev_rust_thread_runtime as built
        payload = self.root / 'payload'
        self.assertEqual(built.compiler_options(payload, self.project), {})
        for profile in built.FACILITIES:
            with self.subTest(profile=profile):
                app = project.create(self.root / profile, 'greeting', runtime_profile=profile)
                root = payload / built.FACILITY_DIRECTORY / profile
                root.mkdir(parents=True)
                with self.assertRaisesRegex(ValueError, 'rust-standard-runtime-not-installed'):
                    built.compiler_options(payload, app)
                (root / 'std-sysroot-build.json').write_text('{}')
                self.assertEqual(built.compiler_options(payload, app), {'standard_runtime': root.resolve()})

    def test_installed_rebuilt_tcp_shares_only_the_sysroot_across_bridge_profiles(self):
        from tools import dev_rust_thread_runtime as built
        payload = self.root / 'payload'
        root = payload / built.TCP_DIRECTORY
        root.mkdir(parents=True)
        for profile in (runtime.TCP, runtime.TCP_NONBLOCKING, runtime.TCP_NAMED):
            app = project.create(self.root / profile, 'greeting', runtime_profile=profile)
            with self.assertRaisesRegex(ValueError, 'rust-tcp-runtime-not-installed'):
                built.compiler_options(payload, app)
            receipt = root / 'std-sysroot-build.json'
            receipt.write_text('{}')
            self.assertEqual(built.compiler_options(payload, app), {'standard_runtime': root.resolve()})
            receipt.unlink()
        wasi = project.create(self.root / 'wasi', 'greeting', runtime_profile=runtime.WASI_TCP)
        self.assertEqual(built.compiler_options(payload, wasi), {})

    def test_installed_socket_target_c_uses_shared_pin_and_unpacks_only_for_build_scripts(self):
        from tools import dev_managed_distribution as managed
        from tools.application_dependencies import LOCK
        from tools.guest_dependency_inputs import layout

        def fetch(archive, source):
            self.assertIs(source, managed.SOURCES['wasi-sdk'])
            archive.write_bytes(b'wrong release')

        with self.assertRaisesRegex(ValueError, 'managed-upstream-digest'):
            installed.fetch_target_c(self.root, fetch)

        def stage(source, root):
            root.mkdir()
            (root / 'VERSION').write_bytes(b'29')

        payload = self.root / 'payload'
        (payload / installed.DIRECTORY / runtime.WASI_TCP).mkdir(parents=True)
        with patch('tools.rust_wasi_cc.stage', side_effect=stage):
            installed.prepare_target_c(payload, self.root)
        self.assertTrue((payload / 'licenses/wasi-sdk-29/llvm-LICENSE.TXT').is_file())
        app = project.create(self.root / 'tcp', 'greeting', runtime_profile=runtime.WASI_TCP)
        owner, _, _ = layout(app, 'rust')
        cache = self.root / 'cache'
        cache.mkdir()
        (owner / LOCK).write_text('{"executableInputs":[]}')
        self.assertNotIn('wasi_sdk', installed.compiler_options(payload, app, cache, lambda: None))
        self.assertFalse(list(cache.iterdir()))
        (owner / LOCK).write_text('{"executableInputs":["build.rs"]}')
        selected = installed.compiler_options(payload, app, cache, lambda: None)
        self.assertEqual((selected['wasi_sdk'] / 'VERSION').read_bytes(), b'29')

    def test_installed_socket_provider_follows_the_declared_project_profile(self):
        payload = self.root / 'payload'
        cache = self.root / 'cache'
        self.assertEqual(installed.compiler_options(payload, self.project, cache, lambda: None), {})
        providers = []
        for profile in sorted(runtime.WASI_SOCKETS):
            provider = payload / installed.DIRECTORY / profile
            provider.mkdir(parents=True)
            (provider / 'INSTALL-COMPLETE.json').write_text(json.dumps({'profile': profile}))
            providers.append(provider)
            owner = project.create(self.root / profile, 'greeting', runtime_profile=profile)
            self.assertEqual(installed.compiler_options(payload, owner, cache, lambda: None),
                             {'standard_runtime': provider})
        self.assertEqual(installed.sources(providers), {path.name: path for path in providers})
        with self.assertRaisesRegex(ValueError, 'duplicate prepared'):
            installed.sources([providers[0], providers[0]])
        providers[-1].rename(self.root / 'moved-provider')
        with self.assertRaisesRegex(ValueError, 'installed Rust socket provider missing'):
            installed.compiler_options(payload, owner, cache, lambda: None)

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
        self.assertEqual(config['limits']['outboundRequests'], 1)
        for interface in (b'latent:network/streams@0.1.0', b'latent:network-nonblocking/streams@0.2.0',
                          b'latent:clock/monotonic@0.1.0', b'latent:random/random@0.1.0'):
            self.assertIn(b'import ' + interface, files['wit/world.wit'])
        self.assertIn(b'greet: async func(', files['wit/world.wit'])
        config['target'] = project.COMPONENT_TARGET
        files['capsule-project.json'] = json.dumps(config).encode()
        with self.assertRaisesRegex(ValueError, 'cargo-target-profile-not-maintained'):
            compiler.validate_project(files)

    def test_wall_clock_and_system_entropy_are_a_separate_wasi_selection(self):
        for profile in sorted(runtime.WASI_SOCKETS):
            with self.subTest(profile=profile):
                app = project.create(self.root / profile, 'greeting', runtime_profile=profile)
                files = project.snapshot(app)
                config, _ = compiler.validate_project(files)
                self.assertEqual((config['runtimeProfile'], config['target']), (profile, 'wasm32-wasip2'))
                wall = b'import latent:clock/wall@0.1.0;'
                self.assertEqual(wall in files['wit/world.wit'], profile in runtime.WASI_WITH_WALL)
                for capability in ('random/random', 'clock/monotonic'):
                    self.assertIn(('import latent:' + capability + '@0.1.0;').encode(), files['wit/world.wit'])
                source = self.root / ('provider-' + profile)
                socket_runtime.stage(source, profile=profile)
                self.assertEqual(wall in (source / 'wit/world.wit').read_bytes(), profile in runtime.WASI_WITH_WALL)
                self.assertEqual((source / 'src/granted_time_random.rs').exists(), profile in runtime.WASI_WITH_WALL)
                poll = socket_runtime.SDK + '/poll.rs'
                self.assertIn(poll, socket_runtime.recipe_files(profile))
                activation = b'import latent:runtime/activation@0.1.0;'
                for world in (files['wit/world.wit'], (source / 'wit/world.wit').read_bytes()):
                    self.assertEqual(activation in world, profile in runtime.WASI_WITH_TIMERS)
                if profile in runtime.WASI_WITH_TIMERS:
                    self.assertIn(b'crate::timer_wait::until', (source / 'src/poll.rs').read_bytes())
                    self.assertIn(b'activation::wait_for', (source / 'src/timer_wait.rs').read_bytes())
                    with self.assertRaisesRegex(ValueError, 'socket-version'):
                        socket_runtime.build_type(profile, version=2)
                else:
                    self.assertEqual((source / 'src/poll.rs').read_bytes(), (project.ROOT / poll).read_bytes())
                self.assertNotIn(socket_runtime.SHARED + '/socket/poll.rs', socket_runtime.recipe_files(profile))

    def test_original_numeric_kit_requires_its_original_provider_composer_and_profile(self):
        current = {'profile': runtime.WASI_TCP, 'recipeDigest': 'current', 'component': 'numeric', 'composer': 'wac'}
        original = {**current, 'recipeDigest': socket_runtime.ORIGINAL_NUMERIC_RECIPE}
        def verify(profile, receipt, actual):
            kit = SimpleNamespace(path=self.root, profile=profile, receipt=receipt)
            with patch.object(compose, 'observe', return_value=dict(actual)) as observe, patch.object(compose, 'read_json', return_value=receipt):
                compose.Runtime.check(kit)
            version = compose.recipe_version(profile, receipt['recipeDigest'])
            observe.assert_called_once_with(self.root, profile=profile, version=version)
            self.assertEqual(compose.Runtime.build_type.fget(kit), socket_runtime.build_type(profile, version=version))
        verify(runtime.WASI_TCP, current, current)
        verify(runtime.WASI_TCP, original, current)
        self.assertEqual(set(compose.V3_BEFORE_BINDGEN_UPDATE), runtime.WASI_SOCKETS)
        for profile, recipe in compose.V3_BEFORE_BINDGEN_UPDATE.items():
            selected = {**current, 'profile': profile}
            self.assertEqual(compose.recipe_version(profile, recipe), 3)
            self.assertEqual(compose.recipe_version(profile, 'current'), 4)
            self.assertTrue(socket_runtime.build_type(profile).endswith('/v4'))
            verify(profile, {**selected, 'recipeDigest': recipe}, selected)
        for profile, recipe in compose.V3_RECIPES.items():
            selected = {**current, 'profile': profile}
            verify(profile, {**selected, 'recipeDigest': recipe}, selected)
        for profile, recipe in compose.V2_RECIPES.items():
            selected = {**current, 'profile': profile}
            self.assertEqual(compose.recipe_version(profile, recipe), 2)
            verify(profile, {**selected, 'recipeDigest': recipe}, selected)
        previous = {
            runtime.WASI_TCP: {socket_runtime.ORIGINAL_NUMERIC_RECIPE,
                'sha256:e546be6c5f0b0957d2e28c32506b0d697fabb4b7fbcd1d66d7ce91ada110f52e',
                'sha256:25a9baf6c9b090ebdea77f4f20619adf57a8b7dfbd35a152ceec075129a3feb8',
                'sha256:0d4d78ce28017f1337e966e886883e407e4e7df10feed7a69bd9e29d0457cca8',
                'sha256:da56ee6d38baf0ffa26caf029ba8620b67a19ffe1b217a0a62184b057f3fec86'},
            runtime.WASI_WALL_ENTROPY: {'sha256:3e99c78b7a537e53065472f4df64c1afab801c22a3bec33cd20ebed2aabcd4b8',
                'sha256:063c68310da022d4ab8ef40ac1a52d0c109d91b1daa7b899ebaeb7def09aa228',
                'sha256:8f8cd1e74ad86b268f2f4c00f39ec8fb5c5f7d028a517657007b615f3a6b1c36',
                'sha256:538a4b970c84b6a3c62ce0db107394f9691a3c30fb45151537582e315fc92b7b'},
        }
        for profile, recipes in previous.items():
            selected = {**current, 'profile': profile, 'component': 'provider-' + profile}
            other = runtime.WASI_TCP if profile in runtime.WASI_WITH_WALL else runtime.WASI_WALL_ENTROPY
            for recipe in recipes:
                with self.subTest(profile=profile, recipe=recipe):
                    verify(profile, {**selected, 'recipeDigest': recipe}, selected)
                    with self.assertRaisesRegex(ValueError, 'prepared-runtime-changed'):
                        verify(other, {**selected, 'profile': other, 'recipeDigest': recipe}, {**selected, 'profile': other})
        for key in ('profile', 'recipeDigest', 'component', 'composer'):
            with self.subTest(changed=key), self.assertRaisesRegex(ValueError, 'prepared-runtime-changed'):
                verify(runtime.WASI_TCP, {**original, key: 'unrecognized'}, current)
        with self.assertRaisesRegex(ValueError, 'prepared-runtime-changed'):
            verify(runtime.WASI_WALL_ENTROPY, original, {**current, 'profile': runtime.WASI_WALL_ENTROPY})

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
