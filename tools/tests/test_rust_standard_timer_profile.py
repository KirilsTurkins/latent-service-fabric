"""Captured timer selectors and replay; these are not signed runtime evidence."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import application_dependencies as dependencies
from tools import rust_standard_thread_capture as capture
from tools import rust_standard_thread_profile as threads
from tools import rust_standard_timer_profile as timer
from tools.application_dependency_store import tree_identity
from tools.build_snapshot import canonical, digest
from tools.dev_workflow.common import DevError


def package():
    # The actual published selector preimage plus deliberately small source-only
    # vendor fixtures. No claim is made that this fixture is a complete crate.
    root = timer.ROOT / 'sdk/rust-standard-runtime/upstream/futures-timer-3.0.4'
    files = {name: (root / name).read_bytes() for name in timer.ORIGINALS}
    files['Cargo.toml'] = b'[package]\nname="futures-timer"\nversion="3.0.4"\n'
    files['src/native/mod.rs'] = b'// unchanged native fixture\n'
    files['src/wasm.rs'] = b'// unchanged wasm-bindgen fixture\n'
    return checksummed(files)


def checksummed(files):
    files = {name: raw for name, raw in files.items() if name != '.cargo-checksum.json'}
    checksum = {'package': timer.ARCHIVE_SHA256,
                'files': {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}}
    return {**files, '.cargo-checksum.json': canonical(checksum)}


def artifact():
    return {'id': 'ordinary-timer', 'role': 'runtime', 'format': 'directory',
            'mount': 'dependencies/cargo-vendor/futures-timer',
            'source': {'path': 'original'}, 'dependencies': [],
            'metadata': {'ecosystem': 'cargo', 'package': timer.PACKAGE,
                         'version': timer.VERSION,
                         'vendorChecksum': {'package': timer.ARCHIVE_SHA256}}}


def captured(root, files=None):
    files = package() if files is None else files
    row = artifact()
    changes, material = capture.captured_changes(row, files, timer.APPLICATION_PROFILE)
    transformed = []
    for directory, values in [('original', files), ('replacement', changes)]:
        for name, raw in values.items():
            path = root / directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
    for name, raw in sorted(changes.items()):
        transformed.append({'path': name, 'inputDigest': digest(files[name]),
                            'source': 'replacement/' + name, 'outputDigest': digest(raw)})
    def inventory(values):
        return [{'path': name, 'digest': digest(raw), 'size': len(raw)}
                for name, raw in sorted(values.items())]
    manifest = {'formatVersion': 1, 'language': 'rust',
                'selection': {'runtimeProfile': timer.APPLICATION_PROFILE},
                'nativeLocks': [], 'artifacts': [row], 'transformations': [{
                    'id': 'selected-timer', 'artifact': row['id'],
                    'inputDigest': tree_identity(inventory(files)),
                    'outputDigest': tree_identity(inventory({**files, **changes})),
                    'files': transformed, 'tool': {'name': 'selected-runtime-source'},
                    'selection': {'runtimeThreadPort': material}}]}
    (root / dependencies.MANIFEST).write_bytes(canonical(manifest))
    locked = dependencies.capture(root)
    (root / dependencies.LOCK).write_bytes(canonical(locked))
    return dependencies.verify_inputs(root, 'rust'), changes


class TimerProfile(unittest.TestCase):

    def test_registered_timer_callbacks_share_the_same_original_std_site(self):
        from tools.rust_timer_object_origin import registered_callbacks

        def node(index, origin, suffix, results=()):
            return {'id': index, 'kind': 0, 'object': origin, 'originalSymbol': 'lsf7runtime' + suffix,
                    'signature': ([0x7f], results), 'references': []}

        progress = node(1, 'std.rlib/driver', '12timer_driver8progress', [0x7f])
        release = node(2, 'std.rlib/driver', '12timer_driver7release')
        register = node(5, 'std.rlib/root', '13executor_root8register')
        for site in ('lsf7runtime12timer_driver6create', '__lsf_rust_timer_create'):
            owner = node(3, 'std.rlib/registration', site)
            owner['originalSymbol'] = site
            first = {'kind': 1, 'offset': 17, 'referent': {'node': 1}}
            second = {'kind': 1, 'offset': 23, 'referent': {'node': 2}}
            call = {'kind': 0, 'offset': 29, 'referent': {'node': 5}}
            owner['references'] = [first, second, call]
            manifest = {'nodes': [progress, release, owner, register]}
            with self.subTest(site=site):
                self.assertEqual(registered_callbacks(manifest, 'std.rlib'), {'progress': 17, 'release': 23})
                owner['references'] = [first]
                other = {**owner, 'id': 4, 'references': [second]}
                with self.assertRaisesRegex(ValueError, 'rust-timer-original-driver-registration'):
                    registered_callbacks({'nodes': [*manifest['nodes'], other]}, 'std.rlib')
                owner['references'] = [first, second, call]
                if site == '__lsf_rust_timer_create':
                    call['referent'] = {'node': 4}
                    with self.assertRaisesRegex(ValueError, 'rust-timer-original-root-registration'):
                        registered_callbacks(manifest, 'std.rlib')
                    call['referent'] = {'node': 5}
                owner['object'] = 'application.rlib/registration'
                with self.assertRaisesRegex(ValueError, 'rust-timer-original-driver-registration'):
                    registered_callbacks(manifest, 'std.rlib')


    def test_selected_package_requires_exact_registry_identity_not_just_name(self):
        row = artifact()
        self.assertTrue(timer.runtime_package(row))
        for field, value in [('format', 'file'), ('ecosystem', 'npm'), ('package', 'other')]:
            altered = deepcopy(row)
            (altered if field == 'format' else altered['metadata'])[field] = value
            with self.subTest(field=field):
                self.assertFalse(timer.runtime_package(altered))
        for checksum in [None, {}, {'package': None}]:
            row['metadata']['vendorChecksum'] = checksum
            self.assertFalse(timer.runtime_package(row))

    def test_malformed_registry_metadata_fails_closed_with_static_errors(self):
        for row in [None, [], False, {'metadata': []}]:
            with self.subTest(row=row), self.assertRaises(DevError):
                timer.runtime_package(row)
        for checksum in [[], False, '', {'package': True}, {'package': 'A' * 64},
                         {'package': '0' * 63}, {'package': 'sha256:' + '0' * 64}]:
            row = artifact()
            row['metadata']['vendorChecksum'] = checksum
            with self.subTest(checksum=checksum), self.assertRaises(DevError):
                timer.runtime_package(row)

    def test_other_profiles_and_local_same_name_dependencies_are_not_transformed(self):
        for selected in ['rust-standard-closed-v1', 'rust-standard-logging-v1', '', None]:
            self.assertEqual(timer.captured_changes(artifact(), package(), selected), ({}, None))
        row = artifact()
        del row['metadata']['vendorChecksum']
        self.assertEqual(capture.captured_changes(row, package(), timer.APPLICATION_PROFILE), ({}, None))

    def test_unreviewed_version_archive_target_and_compiler_cannot_select_port(self):
        for field, value in [('version', '3.0.5'), ('package', '0' * 64)]:
            row = artifact()
            target = row['metadata'] if field == 'version' else row['metadata']['vendorChecksum']
            target[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(DevError, 'unreviewed-runtime-package'):
                timer.captured_changes(row, package(), timer.APPLICATION_PROFILE)
        original = {'src/lib.rs': package()['src/lib.rs']}
        for options in [{'package': 'delay'}, {'version': '3.0.5'},
                        {'archive_sha256': '0' * 64}, {'target': 'wasm32-wasip2'},
                        {'rust': '1.98.0'}]:
            with self.subTest(options=options), self.assertRaises(DevError):
                timer.module_replacement(original, timer.recipe(), **options)

    def test_source_preimage_and_port_bytes_are_required_and_bounded(self):
        original = {'src/lib.rs': package()['src/lib.rs']}
        for source in [{}, {'src/lib.rs': original['src/lib.rs'] + b' '},
                       {'src/lib.rs': original['src/lib.rs'], 'extra': b''},
                       {'src/lib.rs': original['src/lib.rs'].decode()}]:
            with self.subTest(source=list(source)), self.assertRaises(DevError):
                timer.module_replacement(source, timer.recipe())
        for inputs in [None, [], {}, {timer.PORT: b''}, {timer.PORT: 'not bytes'},
                       {timer.PORT: b' ' * (timer.MAX_PORT_BYTES + 1)}]:
            with self.subTest(kind=type(inputs)), self.assertRaisesRegex(DevError, 'port-source-bound'):
                timer.module_replacement(original, inputs)

    def test_overlay_is_reversible_and_retains_native_and_bindgen_branches(self):
        files = package()
        changes, material = timer.captured_changes(artifact(), files, timer.APPLICATION_PROFILE)
        self.assertEqual(set(changes), {'src/lib.rs', '.cargo-checksum.json'})
        selected = changes['src/lib.rs']
        native = b'#[cfg(not(all(target_arch = "wasm32", feature = "wasm-bindgen")))]'
        original_condition = ('all(not(all(target_arch = "wasm32", feature = "wasm-bindgen")), '
                              'not(' + timer.SELECTOR + '))').encode()
        selected_condition = ('all(' + timer.SELECTOR + ', not(feature = "wasm-bindgen"))').encode()
        original_branch = b'#[cfg(' + original_condition + b')]'
        module = (original_branch + b'\nmod native;\n\n#[cfg(' + selected_condition
                  + b')]\nmod lsf_timer {\n' + timer.recipe()[timer.PORT] + b'\n}')
        export = (original_branch + b'\npub use self::native::Delay;\n#[cfg('
                  + selected_condition + b')]\npub use self::lsf_timer::Delay;')
        self.assertEqual(selected.count(module), 1)
        self.assertEqual(selected.count(export), 1)
        restored = selected.replace(module, native + b'\nmod native;', 1)
        restored = restored.replace(export, native + b'\npub use self::native::Delay;', 1)
        self.assertEqual(restored, files['src/lib.rs'])
        self.assertIn(b'not(target_feature = "atomics")', selected)
        updated = {**files, **changes}
        timer.checked_files(updated)
        for name in files.keys() - changes.keys():
            self.assertEqual(updated[name], files[name])
        self.assertEqual(material['archiveSha256'], timer.ARCHIVE_SHA256)

    def test_source_material_binds_full_thread_recipe_and_never_qualifies_execution(self):
        _, material = timer.captured_changes(artifact(), package(), timer.APPLICATION_PROFILE)
        inputs = timer.recipe()
        self.assertEqual(set(inputs), set(timer.RECIPE))
        self.assertEqual(len(timer.RECIPE), len(set(timer.RECIPE)))
        self.assertLessEqual(set(threads.RECIPE), inputs.keys())
        self.assertIn('sdk/rust-standard-runtime/thread.rs', inputs)
        self.assertEqual(material['recipeDigest'], digest(timer.inventory(inputs)))
        self.assertEqual(material['maxTimers'], 64)
        self.assertEqual(material['maxDeliveriesPerTurn'], 32)
        self.assertEqual(material['idleWorkerPolicy'], 'untimed-wait-until-root-drain')
        self.assertEqual(material['maxDurationNanos'], 2**64 - 1)
        for field in ['zeroDurationAllocates', 'canonicalThreadRuntimeQualified',
                      'privateExecutorGraphAuthenticated', 'privateTimerGraphAuthenticated',
                      'signedComponentQualified']:
            self.assertIs(material[field], False)
        self.assertIn('compiler-checkpoint-and-cpu-loop-fairness', material['remainingGaps'])
        self.assertIn('complete-private-call-and-pointer-origin-authentication', material['remainingGaps'])

    def test_checksum_covers_every_unchanged_file_not_only_replaced_selector(self):
        files = package()
        for operation in ['changed', 'added', 'removed', 'archive']:
            altered = dict(files)
            if operation == 'changed':
                altered['src/native/mod.rs'] += b'changed'
            elif operation == 'added':
                altered['src/extra.rs'] = b'not listed'
            elif operation == 'removed':
                del altered['src/wasm.rs']
            else:
                checksum = json.loads(altered['.cargo-checksum.json'])
                checksum['package'] = '0' * 64
                altered['.cargo-checksum.json'] = canonical(checksum)
            with self.subTest(operation=operation), self.assertRaisesRegex(DevError, 'captured-vendor-checksum'):
                timer.checked_files(altered)

    def test_checksum_rejects_duplicate_nonfinite_invalid_and_overdeep_json(self):
        raw_values = [b'{"package":1,"package":2,"files":{}}',
                      b'{"package":"x","files":{"x":1,"x":2}}',
                      b'{"package":NaN,"files":{}}', b'{"package":Infinity,"files":{}}',
                      b'\xff', b'{', b'[' * 1200 + b']' * 1200]
        for raw in raw_values:
            files = package()
            files['.cargo-checksum.json'] = raw
            with self.subTest(raw=raw[:64]), self.assertRaises(DevError):
                timer.checked_files(files)

    def test_checksum_requires_closed_object_and_files_map(self):
        for value in [None, [], True, {}, {'package': timer.ARCHIVE_SHA256},
                      {'package': timer.ARCHIVE_SHA256, 'files': []},
                      {'package': timer.ARCHIVE_SHA256, 'files': {}, 'unknown': 1}]:
            files = package()
            files['.cargo-checksum.json'] = canonical(value)
            with self.subTest(value=value), self.assertRaisesRegex(DevError, 'checksum-shape'):
                timer.checked_files(files)

    def test_vendor_paths_reject_ambiguous_names_and_file_directory_collisions(self):
        for name in ['', '/absolute', '../escape', './relative', 'src/../file', 'src//file',
                     'src\\file', 'src/', 'C:/file', 'src/a:b', 'src/\0file', 'src/\nfile',
                     'src/\x7ffile', 'src/\ud800', 'x' * 1025]:
            files = package()
            files[name] = b'bad path'
            with self.subTest(name=repr(name)), self.assertRaisesRegex(DevError, 'relative-path'):
                timer.checked_files(files)
        files = package()
        files['src'] = b'file at directory prefix'
        with self.assertRaisesRegex(DevError, 'file-directory-collision'):
            timer.checked_files(files)
        # Ordinary dotted and Unicode components are not path traversal.
        timer.checked_files(checksummed({**package(), 'src/a..b': b'ok', 'src/μ.rs': b'ok'}))

    def test_vendor_byte_count_and_inventory_limits_are_independent(self):
        for files in [None, [], {}, {index: b'' for index in range(timer.MAX_FILES + 1)}]:
            with self.subTest(kind=type(files)), self.assertRaisesRegex(DevError, 'file-bound'):
                timer.checked_files(files)
        for raw in [bytearray(b'x'), 'x', b'x' * (timer.MAX_FILE_BYTES + 1)]:
            files = {**package(), 'large': raw}
            with self.subTest(kind=type(raw)), self.assertRaisesRegex(DevError, 'file-bytes'):
                timer.checked_files(files)
        with patch.object(timer, 'MAX_PACKAGE_BYTES', 1), self.assertRaisesRegex(DevError, 'total-bound'):
            timer.checked_files(package())
        files = package()
        del files['.cargo-checksum.json']
        with self.assertRaisesRegex(DevError, 'checksum-required'):
            timer.checked_files(files)


class TimerCapture(unittest.TestCase):
    def test_normal_cas_capture_prepare_and_replay_materializes_only_selected_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            verified, changes = captured(root)
            capture.verify_capture(verified, timer.APPLICATION_PROFILE)
            work, output = root / 'work', root / 'output'
            work.mkdir()
            output.mkdir()
            closure = dependencies.prepare(root, work, output, 'rust')
            closure.check_unchanged()
            destination = work / artifact()['mount']
            observed = {path.relative_to(destination).as_posix(): path.read_bytes()
                        for path in destination.rglob('*') if path.is_file()}
            self.assertEqual(observed, {**package(), **changes})
            with self.assertRaisesRegex(DevError, 'without-selected-profile'):
                capture.verify_capture(verified, 'rust-standard-closed-v1')

    def test_missing_duplicate_or_foreign_port_record_cannot_authorize_selected_output(self):
        for operation in ['missing', 'duplicate', 'foreign']:
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as directory:
                verified, _ = captured(Path(directory))
                transforms = verified.lock['transformations']
                if operation == 'missing':
                    transforms[0]['selection'].pop('runtimeThreadPort')
                elif operation == 'duplicate':
                    transforms.append(deepcopy(transforms[0]))
                else:
                    transforms[0]['artifact'] = 'unrelated-package'
                with self.assertRaises(DevError):
                    capture.verify_capture(verified, timer.APPLICATION_PROFILE)

    def test_recipe_metadata_cannot_change_limits_provenance_or_qualification(self):
        mutations = {'recipeDigest': 'sha256:' + '0' * 64, 'maxTimers': 65,
                     'maxDeliveriesPerTurn': 33, 'idleWorkerPolicy': 'cross-activation-worker',
                     'privateTimerGraphAuthenticated': True,
                     'signedComponentQualified': True, 'remainingGaps': [],
                     'rustCommit': '0' * 40, 'archiveSha256': '0' * 64}
        with tempfile.TemporaryDirectory() as directory:
            verified, _ = captured(Path(directory))
            material = verified.lock['transformations'][0]['selection']['runtimeThreadPort']
            saved = deepcopy(material)
            for field, value in mutations.items():
                material.clear()
                material.update(saved)
                material[field] = value
                with self.subTest(field=field), self.assertRaisesRegex(DevError, 'recipe-drift'):
                    capture.verify_capture(verified, timer.APPLICATION_PROFILE)

    def test_replay_rederives_source_from_original_cas_and_current_recipe(self):
        with tempfile.TemporaryDirectory() as directory:
            verified, _ = captured(Path(directory))
            original = timer.recipe()
            modified = {**original, timer.PORT: original[timer.PORT] + b'\n// changed recipe\n'}
            with patch.object(timer, 'recipe', return_value=modified), self.assertRaisesRegex(DevError, 'recipe-drift'):
                capture.verify_capture(verified, timer.APPLICATION_PROFILE)
            row = verified.lock['artifacts'][0]
            original_rows = json.loads(verified.store.get(**row['original']))
            source = next(item for item in original_rows if item['path'] == 'src/lib.rs')
            source.update(verified.store.put(package()['src/lib.rs'] + b' changed'))
            row['original'] = verified.store.put(canonical(original_rows))
            with self.assertRaisesRegex(DevError, 'captured-vendor-checksum'):
                capture.verify_capture(verified, timer.APPLICATION_PROFILE)

    def test_output_bytes_and_change_set_cannot_hide_a_different_port(self):
        for operation in ['bytes', 'size', 'missing', 'extra']:
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as directory:
                verified, changes = captured(Path(directory))
                if operation in {'bytes', 'size'}:
                    target = next(item for item in verified.lock['artifacts'][0]['files']
                                  if item['path'] == 'src/lib.rs')
                    if operation == 'bytes':
                        target.update(verified.store.put(changes['src/lib.rs'] + b' different'))
                    else:
                        target['size'] += 1
                else:
                    recorded = verified.lock['transformations'][0]['changes']
                    if operation == 'missing':
                        recorded.pop()
                    else:
                        recorded.append({'path': 'src/native/mod.rs'})
                with self.assertRaises(DevError):
                    capture.verify_capture(verified, timer.APPLICATION_PROFILE)


class TimerSysrootOverlay(unittest.TestCase):
    runtime = 'std/src/sys/thread/lsf/runtime.rs'
    root = 'std/src/sys/thread/lsf/runtime/executor_root.rs'

    def inputs(self):
        inputs = timer.recipe()
        ordinary = {name: inputs[source] for name, source in threads.SOURCES.items()}
        return ordinary, inputs

    def test_explicit_overlay_keeps_thread_only_inputs_and_root_ownership_unchanged(self):
        ordinary, inputs = self.inputs()
        before = dict(ordinary)
        captured = dict(inputs)
        changes = timer.sysroot_overlay(ordinary, inputs)
        expected = {'std/src/sys/thread/lsf/runtime/' + name.rsplit('/', 1)[-1]
                    for name in timer.PAL_SOURCES}
        self.assertEqual(set(changes), expected | {self.runtime})
        self.assertEqual(ordinary, before)
        self.assertEqual(inputs, captured)
        self.assertNotIn(self.root, changes)
        for name in timer.PAL_SOURCES:
            destination = 'std/src/sys/thread/lsf/runtime/' + name.rsplit('/', 1)[-1]
            self.assertEqual(changes[destination], inputs[name])
            declaration = ('mod ' + name.rsplit('/', 1)[-1][:-3] + ';').encode()
            self.assertNotIn(declaration, ordinary[self.runtime])
            self.assertEqual(changes[self.runtime].count(declaration), 1)
        # The common root fix must not be a second, lossy textual rewrite.
        self.assertIn(b'free', ordinary[self.root])
        self.assertEqual({**ordinary, **changes}[self.root], inputs[threads.SOURCES[self.root]])

    def test_overlay_rejects_source_drift_in_either_thread_runtime_or_root(self):
        for name in (self.runtime, self.root):
            for side in ('ordinary', 'captured'):
                ordinary, inputs = self.inputs()
                if side == 'ordinary':
                    ordinary[name] += b'\n// unrecorded source\n'
                else:
                    inputs[threads.SOURCES[name]] += b'\n// different capture\n'
                with self.subTest(name=name, side=side), self.assertRaisesRegex(
                        DevError, 'thread-preimage'):
                    timer.sysroot_overlay(ordinary, inputs)

    def test_overlay_checks_every_pal_and_root_source_before_returning_any_files(self):
        for name in (*timer.PAL_SOURCES, threads.SOURCES[self.runtime], threads.SOURCES[self.root]):
            for value in (None, '', b'', bytearray(b'x'), b'x' * (timer.MAX_PORT_BYTES + 1)):
                ordinary, inputs = self.inputs()
                if value is None:
                    del inputs[name]
                else:
                    inputs[name] = value
                with self.subTest(name=name, kind=type(value)), self.assertRaisesRegex(
                        DevError, 'sysroot-source-bound'):
                    timer.sysroot_overlay(ordinary, inputs)

    def test_overlay_does_not_replace_an_existing_timer_module_even_with_no_declaration(self):
        for source in timer.PAL_SOURCES:
            ordinary, inputs = self.inputs()
            name = 'std/src/sys/thread/lsf/runtime/' + source.rsplit('/', 1)[-1]
            ordinary[name] = inputs[source]
            with self.subTest(name=name), self.assertRaisesRegex(DevError, 'module-collision'):
                timer.sysroot_overlay(ordinary, inputs)

    def test_overlay_requires_one_owner_anchor_and_no_preexisting_timer_declarations(self):
        for replacement in (b'', b'pub(crate) mod owner;\npub(crate) mod owner;\n',
                            *(('pub(crate) mod owner;\nmod ' + source.rsplit('/', 1)[-1][:-3]
                               + ';\n').encode() for source in timer.PAL_SOURCES)):
            ordinary, inputs = self.inputs()
            source = ordinary[self.runtime].replace(b'pub(crate) mod owner;\n', replacement)
            ordinary[self.runtime] = inputs[threads.SOURCES[self.runtime]] = source
            with self.subTest(replacement=replacement), self.assertRaisesRegex(
                    DevError, 'module-preimage'):
                timer.sysroot_overlay(ordinary, inputs)

    def test_overlay_rejects_non_object_inputs_and_missing_thread_targets(self):
        for bad in (None, [], False, 'source'):
            ordinary, inputs = self.inputs()
            for first, second in ((bad, inputs), (ordinary, bad)):
                with self.subTest(kind=type(bad)), self.assertRaisesRegex(
                        DevError, 'input-object'):
                    timer.sysroot_overlay(first, second)
        for name in (self.runtime, self.root):
            ordinary, inputs = self.inputs()
            del ordinary[name]
            with self.subTest(name=name), self.assertRaisesRegex(DevError, 'thread-preimage'):
                timer.sysroot_overlay(ordinary, inputs)


class TimerCargoComments(unittest.TestCase):
    def commented(self, comment):
        files = package()
        checksum = json.loads(files['.cargo-checksum.json'])
        checksum['$comment'] = comment
        files['.cargo-checksum.json'] = canonical(checksum)
        return files

    def test_cargo_comment_is_preserved_without_changing_the_verified_file_inventory(self):
        for comment in ('', 'cargo vendor generated checksum', '\u03bc: source-only metadata'):
            files = self.commented(comment)
            before = dict(files)
            changes, _ = timer.captured_changes(artifact(), files, timer.APPLICATION_PROFILE)
            checked = timer.checked_files({**files, **changes})
            self.assertEqual(checked['$comment'], comment)
            self.assertEqual(files, before)
            self.assertEqual(set(checked['files']), set(files) - {'.cargo-checksum.json'})

    def test_non_string_duplicate_or_nonfinite_comment_cannot_hide_bad_metadata(self):
        for comment in (None, True, 1, [], {}):
            with self.subTest(comment=comment), self.assertRaisesRegex(DevError, 'checksum-shape'):
                timer.checked_files(self.commented(comment))
        for suffix in (b',"$comment":"one","$comment":"two"}', b',"$comment":NaN}'):
            files = package()
            files['.cargo-checksum.json'] = files['.cargo-checksum.json'][:-1] + suffix
            with self.subTest(suffix=suffix), self.assertRaises(DevError):
                timer.checked_files(files)

    def test_comment_does_not_waive_the_archive_or_any_unchanged_source_checksum(self):
        for mutation in ('source', 'archive', 'unknown'):
            files = self.commented('not an integrity waiver')
            if mutation == 'source':
                files['src/native/mod.rs'] += b'altered'
            else:
                checksum = json.loads(files['.cargo-checksum.json'])
                checksum['package' if mutation == 'archive' else 'unknown'] = '0' * 64
                files['.cargo-checksum.json'] = canonical(checksum)
            with self.subTest(mutation=mutation), self.assertRaises(DevError):
                timer.checked_files(files)

    def test_commented_vendor_capture_replays_the_same_idle_policy_and_selected_bytes(self):
        files = self.commented('published Cargo source inventory')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            verified, changes = captured(root, files)
            capture.verify_capture(verified, timer.APPLICATION_PROFILE)
            material = verified.lock['transformations'][0]['selection']['runtimeThreadPort']
            self.assertEqual(material['idleWorkerPolicy'], 'untimed-wait-until-root-drain')
            self.assertFalse(material['signedComponentQualified'])
            work, output = root / 'work', root / 'output'
            work.mkdir()
            output.mkdir()
            closure = dependencies.prepare(root, work, output, 'rust')
            closure.check_unchanged()
            destination = work / artifact()['mount']
            observed = {path.relative_to(destination).as_posix(): path.read_bytes()
                        for path in destination.rglob('*') if path.is_file()}
            self.assertEqual(observed, {**files, **changes})
