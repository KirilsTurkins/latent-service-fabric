"""Normal source capture/selection controls; no compiled Rust runtime is claimed."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools import application_dependencies as dependencies
from tools import rust_capsule_build as build, rust_capsule_project as project
from tools import rust_standard_logging_inputs as standard
from tools import rust_standard_thread_capture as capture
from tools import rust_owned_thread_component as component
from tools.application_dependency_store import tree_identity
from tools.build_snapshot import canonical, digest
from tools.dev_workflow.common import DevError, encode


class StandardThreadCapture(unittest.TestCase):
    def package(self):
        root = project.ROOT / 'sdk/rust-standard-runtime/upstream/futures-executor-0.3.31'
        # Authentic selector/support preimages plus a source-only manifest
        # fixture. This is not a complete compiled published-crate control.
        files = {name: (root / name).read_bytes() for name in capture.profile.EXECUTOR_ORIGINALS}
        files['Cargo.toml'] = b'[package]\nname="futures-executor"\nversion="0.3.31"\n'
        files['.cargo-checksum.json'] = canonical({
            'package': capture.profile.EXECUTOR_ARCHIVE_SHA256,
            'files': {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}})
        return files

    def artifact(self):
        return {'id': 'ordinary-runtime', 'role': 'runtime', 'format': 'directory',
                'mount': 'dependencies/cargo-vendor/futures-executor', 'source': {'path': 'original'},
                'dependencies': [], 'metadata': {'ecosystem': 'cargo', 'package': 'futures-executor',
                    'version': '0.3.31', 'vendorChecksum': {'package': capture.profile.EXECUTOR_ARCHIVE_SHA256}}}

    def test_timer_capture_preserves_optional_cargo_comment_and_rechecks_every_file(self):
        from tools import rust_standard_timer_profile as timer

        src = project.ROOT / 'sdk/rust-standard-runtime/upstream/futures-timer-3.0.4/src/lib.rs'
        contents = {'src/lib.rs': src.read_bytes(), 'README.md': b'original package readme\n'}
        hashes = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()}
        row = self.artifact()
        row['metadata'].update(package=timer.PACKAGE, version=timer.VERSION,
                               vendorChecksum={'package': timer.ARCHIVE_SHA256})
        for extra in ({}, {'$comment': 'Cargo vendor informational field'}):
            checksum = {'package': timer.ARCHIVE_SHA256, 'files': hashes, **extra}
            files = {**contents, '.cargo-checksum.json': canonical(checksum)}
            changes, material = capture.captured_changes(row, files, standard.THREAD)
            recorded = json.loads(changes['.cargo-checksum.json'])
            self.assertEqual(recorded.get('$comment'), extra.get('$comment'))
            self.assertEqual(recorded['files']['README.md'], hashes['README.md'])
            self.assertEqual(recorded['files']['src/lib.rs'], hashlib.sha256(changes['src/lib.rs']).hexdigest())
            self.assertEqual(material['archiveSha256'], timer.ARCHIVE_SHA256)
            with self.assertRaisesRegex(DevError, 'rust-timer-captured-vendor-checksum'):
                capture.captured_changes(row, {**files, 'README.md': b'changed'}, standard.THREAD)
        for extra in ({'$comment': False}, {'different': 'field'}):
            invalid = canonical({'package': timer.ARCHIVE_SHA256, 'files': hashes, **extra})
            with self.assertRaisesRegex(DevError, 'rust-timer-vendor-checksum-shape'):
                timer.checked_files({**contents, '.cargo-checksum.json': invalid})

    def test_real_generic_replacement_capture_materializes_and_rechecks_inline_runtime_from_original_cas(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); files = self.package(); row = self.artifact()
            changes, material = capture.captured_changes(row, files, standard.THREAD)
            self.assertEqual(set(changes), {'src/lib.rs', '.cargo-checksum.json'})
            self.assertFalse(material['canonicalThreadRuntimeQualified'])
            self.assertFalse(material['privateExecutorGraphAuthenticated'])
            for name, raw in files.items():
                path = root / 'original' / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw)
            rows = lambda values: [{'path': name, 'digest': digest(raw), 'size': len(raw)}
                                   for name, raw in sorted(values.items())]
            transformed = []
            for name, raw in changes.items():
                path = root / 'replacement' / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw)
                transformed.append({'path': name, 'inputDigest': digest(files[name]),
                    'source': 'replacement/' + name, 'outputDigest': digest(raw)})
            manifest = {'formatVersion': 1, 'language': 'rust', 'selection': {'runtimeProfile': standard.THREAD},
                'nativeLocks': [], 'artifacts': [row], 'transformations': [{
                    'id': 'selected-ordinary-runtime', 'artifact': row['id'],
                    'inputDigest': tree_identity(rows(files)), 'outputDigest': tree_identity(rows({**files, **changes})),
                    'files': transformed, 'tool': {'name': 'selected-runtime-source'},
                    'selection': {'runtimeThreadPort': material}}]}
            (root / dependencies.MANIFEST).write_bytes(canonical(manifest))
            locked = dependencies.capture(root)
            (root / dependencies.LOCK).write_bytes(canonical(locked))
            verified = dependencies.verify_inputs(root, 'rust')
            capture.verify_capture(verified, standard.THREAD)
            recorded = verified.lock['transformations'][0]['selection']['runtimeThreadPort']
            current = recorded['recipeDigest']
            recorded['recipeDigest'] = capture.PRE_TIMER_EXECUTOR_RECIPE
            capture.verify_capture(verified, standard.THREAD)
            recorded['version'] = '0.0.0'
            with self.assertRaisesRegex(DevError, 'rust-thread-captured-runtime-recipe-drift'):
                capture.verify_capture(verified, standard.THREAD)
            recorded['version'] = capture.profile.EXECUTOR_VERSION
            recorded['recipeDigest'] = current
            work, output = root / 'work', root / 'output'; work.mkdir(); output.mkdir()
            closure = dependencies.prepare(root, work, output, 'rust')
            closure.check_unchanged()
            selected = work / row['mount']
            self.assertEqual({path.relative_to(selected).as_posix() for path in selected.rglob('*') if path.is_file()}, set(files))
            self.assertEqual((selected / 'src/lib.rs').read_bytes(), changes['src/lib.rs'])
            for name in ('src/thread_pool.rs', 'src/unpark_mutex.rs', 'src/enter.rs'):
                self.assertEqual((selected / name).read_bytes(), files[name])
            with self.assertRaisesRegex(DevError, 'without-selected-profile'):
                capture.verify_capture(verified, standard.CLOSED)
            # A caller-changed output CAS object cannot reuse the recorded
            # source recipe or turn this source result into runtime authority.
            target = next(item for item in verified.lock['artifacts'][0]['files'] if item['path'] == 'src/lib.rs')
            target.update(verified.store.put(changes['src/lib.rs'] + b'changed'))
            with self.assertRaisesRegex(DevError, 'output-drift'):
                capture.verify_capture(verified, standard.THREAD)

    def test_unselected_local_same_name_unknown_version_and_vendor_tampering_do_not_gain_port(self):
        row = self.artifact(); files = self.package()
        self.assertEqual(capture.captured_changes(row, files, standard.CLOSED), ({}, None))
        local = self.artifact(); local['metadata'].pop('vendorChecksum')
        self.assertEqual(capture.captured_changes(local, files, standard.THREAD), ({}, None))
        for change in ('version', 'archive', 'checksum', 'source'):
            row = self.artifact(); altered = dict(files)
            if change == 'version': row['metadata']['version'] = '0.3.32'
            elif change == 'archive': row['metadata']['vendorChecksum']['package'] = '0' * 64
            elif change == 'checksum': altered['.cargo-checksum.json'] = b'{}'
            else: altered['src/unpark_mutex.rs'] += b'changed'
            with self.subTest(change=change), self.assertRaises(DevError):
                capture.captured_changes(row, altered, standard.THREAD)

    def test_ordinary_creator_keeps_application_source_limits_and_grants_while_component_gate_stays_closed(self):
        self.assertEqual(capture.APPLICATION_PROFILE, standard.THREAD)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = project.create(root / 'original', 'greeting', 'ordinary-source')
            selected = project.create(root / 'selected', 'greeting', 'ordinary-source', runtime_profile=standard.THREAD)
            before, after = project.snapshot(original), project.snapshot(selected)
            descriptor, _ = build.validate_project(after)
            self.assertEqual(descriptor['runtimeProfile'], standard.THREAD)
            opening = b'wit_bindgen::generate!({'
            # Exact generator configuration is the sole source change; the
            # ordinary application function and all public calls stay intact.
            self.assertEqual(after['src/lib.rs'], before['src/lib.rs'].replace(
                opening, opening + b' generate_all,', 1))
            self.assertEqual(after['src/lib.rs'].split(b'#[cfg(target_arch', 1)[0],
                             before['src/lib.rs'].split(b'#[cfg(target_arch', 1)[0])
            self.assertIn(b'wit-bindgen = "=0.64.1"', before['Cargo.toml'])
            self.assertEqual(after['Cargo.toml'], before['Cargo.toml'].replace(
                b'wit-bindgen = "=0.64.1"', b'wit-bindgen = "=0.63.0"'))
            self.assertIn(b'name = "wit-bindgen"\nversion = "0.63.0"', after['Cargo.lock'])
            self.assertNotIn(b'version = "0.64.1"', after['Cargo.lock'])
            self.assertEqual(descriptor['limits'], json.loads(before['capsule-project.json'])['limits'])
            self.assertNotIn('grants', descriptor)
            for name in ('latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0',
                         'latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0'):
                self.assertEqual(after['wit/world.wit'].count(('import ' + name + ';').encode()), 1)
            with self.assertRaisesRegex(ValueError, 'private-executor-and-canonical-graph-unqualified'):
                component.select({'privateExecutorGraphAuthenticated': True}, root / 'absent-rustc')

    def test_thread_prepared_input_keeps_exact_current_recipe_flags_and_source_only_status(self):
        from tools.tests.test_rust_standard_logging import StandardLogging
        from tools import rust_standard_sysroot_build as std
        fixture = StandardLogging()
        with tempfile.TemporaryDirectory() as directory:
            prepared, compiler, value = fixture.prepared(Path(directory))
            original_flags = json.loads(standard.Prepared(prepared, compiler).arguments()[1].split('=', 1)[1])
            self.assertEqual(original_flags, ['--sysroot=' + str(prepared / 'sysroot')])
            from tools.build_observation import file_identity
            from tools.captured_compiler_isolation import distribution
            toolchain = Path(directory) / 'toolchain'
            selected_compiler = toolchain / 'bin/rustc'
            selected_compiler.parent.mkdir(parents=True)
            selected_compiler.write_bytes(compiler.read_bytes())
            compiler = selected_compiler
            value['tools']['rustc'] = file_identity(compiler, 'rustc')
            value['compilerDistributionDigest'] = digest(encode(distribution(toolchain)))
            value.update(profile=std.THREAD_PROFILE, standardStdio='explicit-unsupported-v1',
                standardThreads=capture.profile.PROFILE, standardThreadSourceSelected=True,
                standardThreadRuntimeQualified=False,
                recipeDigest=digest(project.inventory({name: (project.ROOT / name).read_bytes()
                    for name in std.recipe(threads=True)})))
            from tools.rust_thread_path_remap import standard_flags, APPLICATION, source_mapping
            value['rustEncodedFlags'], value['threadSourcePathRemap'] = standard_flags(Path(directory), std.FLAGS)
            fixture.publish(prepared, value)
            selected = standard.Prepared(prepared, compiler, standard.THREAD)
            selected.check()
            with self.assertRaisesRegex(DevError, 'actual-application-source-required'):
                selected.arguments()
            arguments = selected.arguments(source_root=Path(directory))
            flags = json.loads(arguments[1].split('=', 1)[1])
            self.assertEqual(flags[0], '--sysroot=' + str(prepared / 'sysroot'))
            self.assertEqual(flags[1], source_mapping(Path(directory), APPLICATION)['argument'])
            self.assertEqual(flags[2], '-Clink-arg=--no-stack-first')
            self.assertEqual(flags[3:5], ['-Clink-arg=-z', '-Clink-arg=stack-size=1114112'])
            self.assertEqual(arguments[2:], ['--config', 'profile.release.lto=false'])
            original = value['rustEncodedFlags']
            for changed in (original[:-1], [*original[:-1], '--remap-path-prefix=foreign=/lsf/rust/library']):
                value['rustEncodedFlags'] = changed
                fixture.publish(prepared, value)
                with self.assertRaisesRegex(DevError, 'remap-receipt-arguments'):
                    standard.Prepared(prepared, compiler, standard.THREAD)
            value['rustEncodedFlags'] = original
            self.assertIn('-Clink-arg=--export=__lsf_rust_owned_thread_entry', flags)
            self.assertTrue(set(capture.RECIPE) <= set(standard.source_build_inputs(standard.THREAD)))
            for key, changed in (('recipeDigest', digest(b'older recipe')),
                                 ('standardThreadRuntimeQualified', True), ('standardThreadSourceSelected', False)):
                altered = {**value, key: changed}; fixture.publish(prepared, altered)
                with self.subTest(key=key), self.assertRaises(DevError):
                    standard.Prepared(prepared, compiler, standard.THREAD)


if __name__ == '__main__': unittest.main()
