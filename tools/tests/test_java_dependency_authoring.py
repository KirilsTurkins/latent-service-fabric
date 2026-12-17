"""Real Java capture/review/CLI controls; JAR headers do not qualify emitted code."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import application_dependencies as inputs, guest_dependency_inputs, java_capsule
from tools import java_capsule_project as project, java_dependency_authoring as authoring
from tools import java_dependency_resolution as native
from tools.application_dependency_store import DependencyError
from tools.build_snapshot import canonical, digest
from tools.dev_tool_distribution import recipe
from tools.dev_workflow import cli, common, project as dev_project
from tools.java_application_dependencies import classpath, deterministic_jar, selected_entries
from tools.rust_capsule_project import snapshot
from tools.tests.test_dev_contracts import descriptor


class Output(io.StringIO):
    @property
    def buffer(self):
        return self

    def write(self, value):
        return super().write(value.decode('utf-8') if isinstance(value, bytes) else value)


class JavaDependencyAuthoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix='java-authoring-source-')
        cls.addClassCleanup(temporary.cleanup)
        cls.original = snapshot(project.create(Path(temporary.name) / 'app', 'greeting'))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='java-authoring-control-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.owner = self.app = self.root / 'project'
        self.copy_application(self.app, self.original)
        self.sdk = (self.app / 'sdk-lock.json').read_bytes()
        self.primary = self.root / 'developer-primary.jar'
        self.child = self.root / 'developer-child.jar'
        self.primary.write_bytes(deterministic_jar({'outside/Primary.class': self.header(), 'data/message.txt': b'captured snowman \xe2\x98\x83'}))
        self.child.write_bytes(deterministic_jar({'outside/Child.class': self.header()}))

    def header(self):
        return b'\xca\xfe\xba\xbe' + struct.pack('>HH', 0, 69) + b'source-control-only'

    def copy_application(self, destination, files):
        destination.mkdir()
        for name, raw in files.items():
            path = destination / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw)

    def command(self, *arguments):
        stdout, stderr = Output(), Output()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = java_capsule.main(list(map(str, arguments)))
        return code, stdout.getvalue(), stderr.getvalue()

    def selected(self):
        authoring.edit(self.owner, 'add-local', local_id='unknown/private-child/1', jar=self.child)
        authoring.edit(self.owner, 'add-local', local_id='unknown/private-primary/1', jar=self.primary,
                       dependencies=('unknown/private-child/1',))

    def capture(self, name='candidate.json'):
        candidate = self.root / name
        with patch.object(native, 'run_bounded_result', side_effect=AssertionError('local capture executed a host tool')):
            lock = native.resolve(self.owner, candidate)
        return candidate, lock

    def accept(self, name='candidate.json'):
        candidate, lock = self.capture(name)
        authoring.review(self.owner, candidate, digest(candidate.read_bytes()))
        return candidate, lock

    def nested(self):
        self.owner = self.root / 'nested'
        self.owner.mkdir()
        self.app = self.owner / 'app'
        self.copy_application(self.app, self.original)
        value = descriptor()
        value.update(language='java', inputRoots=['app'])
        value['template']['ownerIssue'] = dev_project.LANGUAGES['java']
        value['build']['workingDirectory'] = 'app'
        (self.owner / 'latent.project.json').write_bytes(common.encode(value))

    def test_java_25_conflict_is_local_attributable_and_recoverable(self):
        self.nested()
        entry = 'com/example/data/SomeType.class'
        notice = {'META-INF/NOTICE': b'credits'}
        self.child.write_bytes(deterministic_jar({entry: self.header(), **notice}))
        self.primary.write_bytes(deterministic_jar({
            **notice, 'META-INF/MANIFEST.MF': b'Multi-Release: true\r\n\r\n',
            'META-INF/versions/25/' + entry: self.header() + b'modified',
            'META-INF/versions/26/' + entry: b'newer version ignored'}))
        self.selected()
        self.accept()
        accepted = (self.owner / inputs.LOCK).read_bytes()
        with patch.object(native, 'run_bounded_result', side_effect=AssertionError('started JVM')):
            code, out, err = self.command('dependencies', self.app)
        self.assertEqual((code, out), (1, ''))
        error = json.loads(err)
        self.assertEqual(error['reason'], 'java-duplicate-class-or-resource')
        self.assertLess(len(err), 600)
        for value in (entry, 'private-primary', 'private-child', self.root.name):
            self.assertNotIn(value, err)
        receipt = self.owner / error['localDetails']
        self.assertEqual(receipt.parent, self.owner / authoring.STATE)
        self.assertNotIn(self.root.name, receipt.read_text())
        self.assertNotIn(self.child.name, receipt.read_text())
        detail = json.loads(receipt.read_bytes())
        self.assertEqual((detail['entry'], detail['release']), (entry, 25))
        primary, child = 'unknown/private-primary/1', 'unknown/private-child/1'
        owners = {item['id']: item for item in detail['owners']}
        self.assertEqual(owners[primary]['dependencyPath'], [primary])
        self.assertEqual(owners[child]['dependencyPath'], [primary, child])
        self.assertEqual((owners[primary]['selectedVersion'], owners[child]['selectedVersion']), (25, 0))
        authoring.edit(self.app, 'remove', identity=primary)
        candidate, _ = self.capture('replacement.json')
        self.assertEqual((self.owner / inputs.LOCK).read_bytes(), accepted)
        authoring.review(self.app, candidate, digest(candidate.read_bytes()))
        self.assertEqual(authoring.status(self.owner)['status'], 'verified')
        self.assertNotEqual((self.owner / inputs.LOCK).read_bytes(), accepted)

    def test_version_26_only_and_shared_notice_do_not_collide(self):
        entry = 'com/example/SomeType.class'
        self.child.write_bytes(deterministic_jar({entry: self.header(), 'META-INF/NOTICE': b'first'}))
        self.primary.write_bytes(deterministic_jar({
            'META-INF/NOTICE': b'second', 'META-INF/MANIFEST.MF': b'Multi-Release: true\n',
            'META-INF/versions/26/' + entry: b'not a Java 25 class'}))
        self.selected()
        self.accept()
        self.assertEqual(authoring.status(self.owner)['status'], 'verified')

    def test_actual_cli_captures_reviews_and_rebuilds_local_transitives_without_a_host_jvm(self):
        for identity, jar, extra in (('unknown/private-child/1', self.child, []),
                                     ('unknown/private-primary/1', self.primary, ['--depends', 'unknown/private-child/1'])):
            code, stdout, stderr = self.command('add-local', self.owner, '--id', identity, '--jar', jar, *extra)
            self.assertEqual((code, stderr), (0, ''))
            self.assertTrue(json.loads(stdout)['reviewRequired'])
        candidate = self.root / 'cli-candidate.json'
        with patch.object(native, 'run_bounded_result', side_effect=AssertionError('local JAR executed on host')):
            code, stdout, stderr = self.command('resolve', self.owner, '--candidate', candidate)
        self.assertEqual((code, stderr), (0, ''))
        self.assertFalse((self.owner / inputs.LOCK).exists())
        receipt = json.loads(stdout)
        self.assertEqual(receipt['candidateDigest'], digest(candidate.read_bytes()))
        self.assertTrue(receipt['previousLockPreserved'])
        self.assertEqual(self.command('review-lock', self.owner, '--candidate', candidate, '--expect', receipt['candidateDigest'])[0], 0)
        self.primary.unlink(); self.child.unlink()
        self.assertEqual(json.loads(self.command('dependencies', self.owner)[1])['status'], 'verified')
        work, output = self.root / 'work', self.root / 'output'; work.mkdir(); output.mkdir()
        with patch.object(inputs, 'fetch', side_effect=AssertionError('offline closure contacted a repository')):
            closure = inputs.prepare(self.owner, work, output, 'java')
            jars, selection = classpath(closure, self.root / 'classpath')
        self.assertEqual(len(jars), 2)
        self.assertEqual(selected_entries(jars[1].read_bytes(), 25)['data/message.txt'], b'captured snowman \xe2\x98\x83')
        self.assertEqual(selection['resources'][0]['owner'], 'unknown/private-primary/1')
        self.assertEqual((self.app / 'sdk-lock.json').read_bytes(), self.sdk)
        closure.check_unchanged()

    def test_maven_add_exclusion_update_and_remove_keep_sdk_and_reviewed_lock_immutable(self):
        self.selected(); self.accept()
        reviewed = (self.owner / inputs.LOCK).read_bytes()
        code, _stdout, stderr = self.command('add', self.owner, 'outside.example:pure:1.2.3', '--scope', 'compile', '--exclude', 'unwanted:plugin')
        self.assertEqual((code, stderr), (0, ''))
        value = native.declarations(inputs.document(self.app / native.DECLARATIONS))
        self.assertEqual(value['dependencies'][0]['exclusions'], [{'group': 'unwanted', 'name': 'plugin'}])
        self.assertEqual(self.command('update', self.owner, 'outside.example:pure', '--version', '1.2.4')[0], 0)
        self.assertEqual(self.command('remove', self.owner, 'outside.example:pure')[0], 0)
        self.assertEqual((self.owner / inputs.LOCK).read_bytes(), reviewed)
        self.assertEqual((self.app / 'sdk-lock.json').read_bytes(), self.sdk)

    def test_public_maven_status_is_retained_without_coordinates_or_automatic_replay(self):
        self.selected()
        self.accept()
        approved = (self.owner / inputs.LOCK).read_bytes()
        authoring.edit(self.owner, 'add', coordinate='com.github.kevinsawicki:http-request:6.0')
        url = ('https://repo.maven.apache.org/maven2/com/github/kevinsawicki/'
               'http-request/6.0/http-request-6.0.pom').encode()
        diagnostic = b"    > Could not GET '" + url + b"'.\n      > Received status code 429 from server: Too Many Requests\n"
        binary = self.root / 'owned-tool'
        binary.write_bytes(b'qualification-tool-identity')
        candidate = self.root / 'public-candidate.json'
        results = [subprocess.CompletedProcess([], 0, b'openjdk version "25.0.5.1+2"', b''),
                   subprocess.CompletedProcess([], 0, b'Gradle 9.9.3', b''),
                   subprocess.CompletedProcess([], 1, b'', diagnostic)]
        with patch.object(native.shutil, 'which', return_value=str(binary)), \
                patch.object(native, 'run_bounded_result', side_effect=results) as run:
            code, _, error = self.command('resolve', self.owner, '--candidate', candidate)
        self.assertNotEqual(code, 0)
        self.assertEqual(len(run.call_args_list), 3)
        self.assertEqual(list(run.call_args.args[0])[-1], 'captureRuntime')
        failed = candidate.with_name(candidate.name + '.failed.json')
        receipt = json.loads(failed.read_bytes())
        self.assertEqual(receipt['reason'], 'java-public-maven-reported-rate-limit')
        self.assertFalse(receipt['automaticReplay'])
        self.assertFalse(candidate.exists())
        self.assertEqual((self.owner / inputs.LOCK).read_bytes(), approved)
        self.assertNotIn('kevinsawicki', error + failed.read_text())
        self.assertNotIn('repo.maven', error + failed.read_text())

    def test_private_and_unrecognized_repository_failures_keep_their_static_category(self):
        coordinate = {'group': 'outside.fixture', 'name': 'library', 'version': '2.0'}
        origin = 'https://repo.maven.apache.org/maven2'
        public = {'id': 'central', 'url': origin}
        config = {'dependencies': [coordinate], 'repositories': [public]}
        url = origin + '/outside/fixture/library/2.0/library-2.0.jar'
        def failure(address, status, credentials=False, repositories=None, code=1):
            notice = f"    > Could not HEAD '{address}'. Received status code {status} from server: response\n"
            result = subprocess.CompletedProcess([], code, b'', notice.encode())
            return native.resolution_failure(result, {**config, 'repositories': repositories or [public]}, credentials)
        generic = 'java-maven-resolution-failed-private-diagnostics-discarded'
        self.assertEqual(failure(url, 503), 'java-public-maven-reported-service-unavailable')
        mirror = {'id': 'central-mirror', 'url': native.CENTRAL_MIRROR}
        mirrored = url.replace(origin, native.CENTRAL_MIRROR)
        self.assertEqual(failure(mirrored, 429, repositories=[mirror]), 'java-public-maven-reported-rate-limit')
        self.assertEqual(failure(url, 429, repositories=[mirror]), generic)
        self.assertEqual(failure(mirrored, 429), generic)
        self.assertEqual(failure(mirrored, 429, credentials=True, repositories=[mirror]), generic)
        self.assertEqual(failure(url, 404), generic)
        self.assertEqual(failure(url, 429, credentials=True), generic)
        self.assertEqual(failure(url, 503, repositories=[{**public, 'tlsTrust': ['private-ca']}]), generic)
        self.assertEqual(failure(url, 503, repositories=[public, {'id': 'private', 'url': 'https://example.test/'}]), generic)
        self.assertEqual(failure(url.replace('library-2.0.jar', 'undeclared.jar'), 503), generic)
        self.assertEqual(failure(url.replace('repo.maven.apache.org', 'example.test'), 429), generic)
        self.assertEqual(failure(url, 503, code=2), generic)

    def test_exact_candidate_review_rejects_tamper_and_preserves_prior_lock(self):
        self.selected(); self.accept()
        reviewed = (self.owner / inputs.LOCK).read_bytes()
        candidate, _lock = self.capture('next.json')
        identity = digest(candidate.read_bytes()); candidate.write_bytes(candidate.read_bytes() + b' ')
        with self.assertRaisesRegex(DependencyError, 'review-drift'):
            authoring.review(self.owner, candidate, identity)
        self.assertEqual((self.owner / inputs.LOCK).read_bytes(), reviewed)

    def test_cas_tamper_is_rejected_before_review_or_materialization(self):
        self.selected(); candidate, lock = self.capture()
        selected = next(row for row in lock['artifacts'] if row['id'] == 'unknown/private-child/1')
        from tools.application_dependency_store import Store
        Store(self.owner / 'dependency-inputs/objects').path(selected['original']['digest']).write_bytes(b'changed')
        with self.assertRaises(DependencyError):
            authoring.review(self.owner, candidate, digest(candidate.read_bytes()))
        self.assertFalse((self.owner / inputs.LOCK).exists())

    def test_missing_transitive_never_publishes_resolution_or_candidate(self):
        authoring.edit(self.owner, 'add-local', local_id='unknown/private-primary/1', jar=self.primary, dependencies=('missing/child',))
        with self.assertRaisesRegex(DependencyError, 'graph-not-closed'):
            self.capture()
        self.assertFalse((self.owner / inputs.MANIFEST).exists())
        self.assertFalse((self.app / native.RESOLUTION).exists())
        self.assertFalse((self.owner / inputs.LOCK).exists())

    def test_original_jar_mutation_during_capture_keeps_all_previous_reviewed_inputs(self):
        self.selected(); self.accept()
        original = {name: (self.owner / name).read_bytes() for name in (inputs.MANIFEST, inputs.LOCK, native.RESOLUTION)}
        real = native.capture_resources
        def mutate(*args, **kwargs):
            result = real(*args, **kwargs)
            self.primary.write_bytes(deterministic_jar({'outside/Changed.class': self.header()}))
            return result
        with patch.object(native, 'capture_resources', side_effect=mutate):
            with self.assertRaisesRegex(DependencyError, 'input-mutated'):
                self.capture('mutated.json')
        self.assertEqual({name: (self.owner / name).read_bytes() for name in original}, original)
        self.assertFalse((self.root / 'mutated.json').exists())

    def test_inside_project_jar_is_accepted_only_with_exact_declaration_and_reviewed_bytes(self):
        jar = self.app / 'lib' / 'private.jar'; jar.parent.mkdir(); jar.write_bytes(self.child.read_bytes())
        authoring.edit(self.owner, 'add-local', local_id='developer/inside/1', jar=jar)
        self.accept()
        project.validate(snapshot(self.app))
        jar.write_bytes(deterministic_jar({'outside/Changed.class': self.header()}))
        with self.assertRaisesRegex(ValueError, 'uncaptured'):
            project.validate(snapshot(self.app))
        with self.assertRaisesRegex(DependencyError, 'jar-drift'):
            authoring.status(self.owner)

    def test_undeclared_inside_project_jar_and_build_plugins_remain_denied(self):
        for name in ('undeclared.jar', 'build.gradle', 'pom.xml'):
            with self.subTest(name=name):
                target = self.app / name; target.write_bytes(self.child.read_bytes())
                with self.assertRaisesRegex(ValueError, 'uncaptured'):
                    project.validate(snapshot(self.app))
                target.unlink()

    def test_teavm_application_host_provider_is_denied_before_declaration_write(self):
        jar = self.root / 'plugin.jar'
        jar.write_bytes(deterministic_jar({'META-INF/services/org.teavm.vm.spi.TeaVMPlugin': b'private.RunOnHost\n'}))
        code, stdout, stderr = self.command('add-local', self.owner, '--id', 'developer/plugin', '--jar', jar)
        self.assertEqual(code, 1); self.assertEqual(stdout, '')
        self.assertEqual(json.loads(stderr)['reason'], 'java-executable-compiler-provider-requires-isolation')
        self.assertFalse((self.app / native.DECLARATIONS).exists())

    def test_candidates_cannot_overwrite_any_source_sdk_or_reviewed_lock(self):
        self.selected(); self.accept()
        before = snapshot(self.app)
        for name in ('sdk-lock.json', inputs.LOCK, 'src/dev/latent/app/Capsule.java'):
            with self.subTest(name=name), self.assertRaisesRegex(DependencyError, 'cannot-overwrite'):
                native.resolve(self.owner, self.owner / name)
        self.assertEqual(snapshot(self.app), before)

    def test_sdk_drift_is_rejected_before_any_dependency_edit_or_resolver_execution(self):
        target = self.app / 'vendor/lsf/NOTICE'; target.write_bytes(target.read_bytes() + b'changed')
        code, stdout, stderr = self.command('add', self.owner, 'outside.example:pure:1.2.3')
        self.assertEqual((code, stdout), (1, ''))
        self.assertEqual(json.loads(stderr)['reason'], 'java-authoring-invalid-or-unavailable-input')
        self.assertFalse((self.app / native.DECLARATIONS).exists())

    def test_duplicate_coordinate_repository_credential_slot_and_dynamic_versions_fail_without_edits(self):
        authoring.edit(self.owner, 'add', coordinate='outside.example:pure:1.2.3')
        before = (self.app / native.DECLARATIONS).read_bytes()
        for coordinate in ('outside.example:pure:1.2.4', 'outside.example:other:1.0-SNAPSHOT', 'outside.example:other:1.+'):
            with self.subTest(coordinate=coordinate), self.assertRaises(DependencyError):
                authoring.edit(self.owner, 'add', coordinate=coordinate)
            self.assertEqual((self.app / native.DECLARATIONS).read_bytes(), before)
        value = json.loads(before)
        value['repositories'] += [{'id': 'private-feed', 'url': 'https://example.test/maven'},
                                  {'id': 'private_feed', 'url': 'https://example.test/other'}]
        with self.assertRaisesRegex(DependencyError, 'credential-slot'):
            native.declarations(value)

    def test_private_urls_and_failure_receipts_never_echo_credentials(self):
        secret = 'not-public-private-password'
        code, stdout, stderr = self.command('add', self.owner, 'outside.example:pure:1.2.3',
            '--repository-id', 'private', '--repository-url', 'https://user:' + secret + '@example.test/maven')
        self.assertEqual((code, stdout), (1, ''))
        self.assertNotIn(secret, stderr)
        for receipt in (self.owner / authoring.STATE).glob('receipt-*.json'):
            self.assertNotIn(secret.encode(), receipt.read_bytes())
        self.assertFalse((self.app / native.DECLARATIONS).exists())

    def test_native_graph_identity_and_local_declaration_edits_require_fresh_resolution(self):
        self.selected(); self.accept()
        value = inputs.document(self.app / native.DECLARATIONS)
        value['localJars'][0]['path'] = '../other.jar'
        (self.app / native.DECLARATIONS).write_bytes(canonical(value))
        with self.assertRaises(DependencyError):
            authoring.status(self.owner)

    def test_nested_capture_binds_outer_lock_native_inputs_and_both_entrypoints(self):
        self.nested(); self.selected(); candidate, lock = self.accept()
        self.assertTrue(all(row['path'].startswith('app/') for row in lock['nativeLocks']))
        self.assertFalse((self.app / inputs.LOCK).exists())
        self.assertEqual(authoring.status(self.owner)['capturedInputIdentity'], authoring.status(self.app)['capturedInputIdentity'])
        captured = guest_dependency_inputs.capture_source(self.app, 'java')
        self.assertEqual(captured.dependency_root, self.owner)
        project.validate(captured.files)
        self.assertEqual(captured.files[inputs.LOCK], candidate.read_bytes())
        captured.check_unchanged()

    def test_inner_descriptor_shadow_denies_every_edit_test_and_watch_before_dispatch(self):
        self.nested()
        (self.app / 'latent.project.json').write_bytes((self.owner / 'latent.project.json').read_bytes())
        with patch.object(cli, 'main', side_effect=AssertionError('ambiguous layout reached controller')):
            for entry in (self.owner, self.app):
                for action in ('test', 'watch'):
                    code, _stdout, stderr = self.command(action, entry, '--workspace', 'sdk-java')
                    self.assertEqual(code, 1)
                    self.assertEqual(json.loads(stderr)['reason'], 'dependency-frontend-ambiguous-project-descriptor')

    def test_actual_source_frontend_preserves_uncertain_return_and_one_dispatch(self):
        self.nested(); self.selected(); self.accept()
        for action in ('test', 'watch'):
            for original, expected in ((5, 5), (130, 130), (37, 5)):
                with self.subTest(action=action, original=original), patch.object(cli, 'main', return_value=original) as controller, \
                        patch.object(authoring, 'record', wraps=authoring.record) as recorded:
                    code, stdout, stderr = self.command(action, self.owner, '--workspace', 'sdk-java', '--select', 'greeting')
                    self.assertEqual(code, expected); self.assertEqual((stdout, stderr), ('', ''))
                    self.assertEqual(controller.call_count, 1)
                    delegated = cli.parser().parse_args(controller.call_args[0][0])
                    self.assertEqual(delegated.project, self.owner)
                    if action == 'test':
                        self.assertEqual(delegated.select, ['greeting'])
                    else:
                        self.assertEqual(delegated.test_select, ['greeting'])
                    recorded.assert_called_once()
                    evidence = recorded.call_args.args[1]
                    self.assertEqual(evidence['stage'], 'java-dependency-' + action)
                    self.assertEqual(evidence['automaticReplay'], False)
                    if original == 37:
                        self.assertEqual(evidence['originalFrontendExitCode'], 37)
                        self.assertEqual(evidence['reason'], 'authoring-frontend-exit-unrecognized-inspect-workspace-status')

    def test_staged_recipe_runs_local_capture_and_review_without_checkout_imports(self):
        payload = self.root / 'payload'; recipe(payload, 'java')
        candidate = self.root / 'staged-candidate.json'
        program = """import json, pathlib, sys
sys.path[:] = [sys.argv[1]] + [p for p in sys.path if 'site-packages' not in p]
from tools import java_capsule
project, jar, candidate = sys.argv[2:]
assert java_capsule.main(['add-local', project, '--id', 'developer/staged/1', '--jar', jar]) == 0
assert java_capsule.main(['resolve', project, '--candidate', candidate]) == 0
from tools.build_snapshot import digest
assert java_capsule.main(['review-lock', project, '--candidate', candidate, '--expect', digest(pathlib.Path(candidate).read_bytes())]) == 0
pathlib.Path(jar).unlink()
assert java_capsule.main(['dependencies', project]) == 0
root = pathlib.Path(sys.argv[1]).resolve()
for name, module in sys.modules.items():
    if name == 'tools' or name.startswith('tools.'):
        location = getattr(module, '__file__', None)
        assert location is None or pathlib.Path(location).resolve().is_relative_to(root), name
"""
        completed = subprocess.run([str(Path(sys.executable).resolve(strict=True)), '-I', '-B', '-c', program,
                                   str(payload / 'recipe'), str(self.owner), str(self.child), str(candidate)],
                                  cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr.decode())
        self.assertEqual((self.app / 'sdk-lock.json').read_bytes(), self.sdk)
        self.assertIn(b'"status":"verified"', completed.stdout)


class JavaWatchShutdown(unittest.TestCase):
    def test_uncertain_shutdown_is_never_replayed_and_original_failure_is_preserved(self):
        from tools.qualify_java_dependency_watch import ShutdownOnce
        fence = ShutdownOnce()
        calls = []
        original = RuntimeError('unknown external shutdown result')
        def uncertain():
            calls.append('down')
            self.assertTrue(fence.attempted)
            raise original
        with self.assertRaises(RuntimeError) as observed:
            fence.call(uncertain)
        self.assertIs(observed.exception, original)
        with self.assertRaisesRegex(ValueError, 'already-attempted-no-retry'):
            fence.call(lambda: calls.append('replayed'))
        self.assertEqual(calls, ['down'])

    def test_confirmed_shutdown_receipt_is_preserved_and_same_owner_is_not_replayed(self):
        from tools.qualify_java_dependency_watch import ShutdownOnce
        fence = ShutdownOnce()
        receipt = {'state': 'stopped', 'reaped': True, 'cleanShutdown': True}
        self.assertIs(fence.call(lambda: receipt), receipt)
        with self.assertRaisesRegex(ValueError, 'already-attempted-no-retry'):
            fence.call(lambda: self.fail('replayed confirmed mutation'))


class FrontendRuntime(unittest.TestCase):
    def test_exact_frontend_ignores_ambient_python_inputs_and_never_writes_bytecode(self):
        import json
        import hashlib
        import os
        import subprocess
        import sys
        import zipfile
        from tools.dev_node_application_probe import watch_observer

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            helper = root / 'helper.pyz'
            with zipfile.ZipFile(helper, 'w') as archive:
                archive.writestr('__main__.py', 'from tools.dev_workflow.cli import main\nraise SystemExit(main())\n')
                archive.writestr('tools/__init__.py', '')
                archive.writestr('tools/dev_workflow/__init__.py', '')
                archive.writestr('tools/dev_workflow/cli.py',
                    'import json,sys\n'
                    'def main():\n'
                    ' print(json.dumps({"isolated":sys.flags.isolated,'
                    '"ignoreEnvironment":sys.flags.ignore_environment,'
                    '"noBytecode":sys.dont_write_bytecode,"cachePrefix":sys.pycache_prefix}))\n'
                    ' return 0\n')
            frontend, events = root / 'frontend.py', root / 'events.jsonl'
            python = Path(sys.executable)
            watch_observer(frontend, python, [python, '-IB', helper],
                           'sha256:' + hashlib.sha256(python.read_bytes()).hexdigest(), events)
            header = frontend.read_text().splitlines()[0]
            self.assertTrue(header.startswith('#!' + str(python)))
            argument = header[len('#!' + str(python)):].strip()
            environment = {'PATH': os.defpath, 'HOME': temporary, 'TEMP': temporary, 'TMP': temporary,
                'PYTHONPATH': str(root / 'ambient-imports'),
                'PYTHONPYCACHEPREFIX': str(root / 'ambient-bytecode')}
            if sys.platform == 'win32':
                environment['SystemRoot'] = os.environ['SystemRoot']
            result = subprocess.run([str(python), *([argument] if argument else []), str(frontend)],
                cwd=root, env=environment, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace'))
            self.assertEqual(json.loads(result.stdout), {'isolated': 1, 'ignoreEnvironment': 1,
                'noBytecode': True, 'cachePrefix': None})
            self.assertEqual(events.read_bytes(), result.stdout)
            self.assertFalse((root / 'ambient-bytecode').exists())

class JavaWatchPublicBoundary(unittest.TestCase):
    def test_public_projection_preserves_failure_and_cleanup_without_raw_workspace_material(self):
        from tools.qualify_java_dependency_watch import public_projection
        report = {'schemaVersion': 'latent.java.dependency-watch-qualification.v1',
            'passed': False, 'publisherAuthenticated': False, 'cleanHost': False,
            'sourceCandidate': True, 'admission': 'explicit-signed-fixture-per-reviewed-build',
            'phase': 'watch', 'durationSeconds': 1.0, 'failure': 'initial-connect-failed',
            'outsideJars': {'primary': 'sha256:' + '1' * 64},
            'commands': [{'private': 'must-not-publish'}], 'inputs': {'private': 'must-not-publish'},
            'sourceNode': {'private': 'must-not-publish'}, 'cleanupAfterFailure': {'private': 'must-not-publish'},
            'stages': [{'id': 'initial', 'deployment': {'private': 'must-not-publish'},
                'build': {'private': 'must-not-publish'}, 'tests': {'passed': True, 'private': 'must-not-publish'}}],
            'shutdowns': [{'id': 'initial', 'watchExitCode': 0,
                'result': {'state': 'stopped', 'reaped': True, 'cleanShutdown': True,
                           'private': 'must-not-publish'}}]}
        public = public_projection(report, qualifier='q', helper='h', source_probe='p')
        self.assertFalse(public['passed'])
        self.assertEqual(public['failure'], 'initial-connect-failed')
        self.assertEqual(public['cleanup'], 'not-performed')
        self.assertEqual(public['deploymentCount'], 1)
        self.assertEqual(public['stages'], [{'id': 'initial', 'passed': True}])
        report['watchEvents'] = [{'event': 'edit-failed', 'phase': 'build',
            'code': 'workspace-recipe-trust-required', 'uncertain': False,
            'source': '/private/workspace', 'diagnostics': ['must-not-publish']}]
        observed = public_projection(report, qualifier='q', helper='h', source_probe='p')
        self.assertEqual(observed['watchEvents'], [{'event': 'edit-failed', 'phase': 'build',
            'code': 'workspace-recipe-trust-required', 'uncertain': False}])
        self.assertNotIn('must-not-publish', json.dumps(observed))
        self.assertNotIn('/private/workspace', json.dumps(observed))
        from tools.qualify_java_dependency_watch import public_watch_events
        self.assertEqual(len(public_watch_events(report['watchEvents'] * 40)), 32)
        self.assertEqual(public_watch_events([{'event': 'private/path', 'code': 'x' * 161,
            'phase': 'bad\nphase', 'uncertain': 'must-not-publish'}]), [])
        self.assertEqual(public['shutdowns'], [{'id': 'initial', 'watchExitCode': 0,
            'state': 'stopped', 'reaped': True, 'cleanShutdown': True}])
        self.assertNotIn('must-not-publish', json.dumps(public))
        report.update(passed=True, cleanup='confirmed-normal-down')
        self.assertTrue(public_projection(report, qualifier='q', helper='h', source_probe='p')['passed'])

    def test_qualifier_uses_current_private_account_home_and_node_root(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools import qualify_java_dependency_watch as qualifier
        owned = Path('/owned-private-watch-home')
        with patch.object(Path, 'home', return_value=owned):
            environment = qualifier.qualification_environment(owned / 'output')
        self.assertEqual(environment['HOME'], str(owned))
        source_probe = SimpleNamespace(helper=SimpleNamespace(root_directory=lambda: owned / '.lsf-dev'))
        self.assertEqual(qualifier.node_workspace_root(source_probe, 'owned-workspace'),
                         owned / '.lsf-dev/owned-workspace')


    def test_public_watch_events_omit_credential_shaped_values_and_keep_closed_producer_labels(self):
        import ast
        import inspect
        from tools.qualify_java_dependency_watch import public_watch_events
        observed = public_watch_events([
            None, [], 'private-source',
            {'event': 'edit-failed', 'phase': 'build', 'code': 'workspace-recipe-trust-required',
             'uncertain': False, 'private': 'token-secret'},
            {'event': 'token-secret', 'phase': 'a' * 64, 'code': 'token-secret'},
            {'event': 'a' * 64, 'phase': 'token-secret', 'code': 'a' * 64, 'uncertain': 1},
            {'event': [], 'phase': {}, 'code': None, 'uncertain': True},
        ])
        self.assertEqual(observed, [
            {'event': 'edit-failed', 'phase': 'build', 'code': 'workspace-recipe-trust-required',
             'uncertain': False}, {'uncertain': True}])
        self.assertNotIn('token-secret', json.dumps(observed))
        self.assertNotIn('a' * 64, json.dumps(observed))
        tree = ast.parse(inspect.getsource(public_watch_events))
        definitions = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == 'allowed' for target in node.targets)]
        self.assertEqual(len(definitions), 1)
        allowed = ast.literal_eval(definitions[0].value)
        self.assertEqual(set(allowed), {'event', 'phase', 'code'})
        self.assertEqual(tuple(len(allowed[key]) for key in ('event', 'phase', 'code')), (5, 4, 23))
        root = Path(__file__).resolve().parents[2]
        actual = set()
        for name in ('tools/dev_workflow/cli.py', 'tools/dev_workflow/watch.py',
                     'tools/dev_workflow/build.py', 'tools/dev_workflow/build_client.py',
                     'tools/dev_workflow/node_test_signing.py', 'tools/dev_workflow/tool_inventory.py',
                     'tools/dev_workflow/paths.py', 'tools/dev_guest_recipe.py'):
            actual.update(node.value for node in ast.walk(ast.parse((root / name).read_text()))
                if isinstance(node, ast.Constant) and isinstance(node.value, str))
        self.assertLessEqual(set().union(*allowed.values()), actual)

    def test_optional_observer_errors_preserve_original_exception_identity(self):
        from tools.qualify_java_dependency_watch import add_public_watch_events
        for kind in (ValueError, OSError, RecursionError, RuntimeError):
            with self.subTest(observer=kind.__name__):
                original = ValueError('initial-build-failed')
                report = {'passed': False, 'failure': str(original)}
                def broken_observer():
                    raise kind('private-observer-details')
                with self.assertRaises(ValueError) as observed:
                    try:
                        raise original
                    finally:
                        add_public_watch_events(report, broken_observer)
                self.assertIs(observed.exception, original)
                self.assertEqual(report, {'passed': False, 'failure': 'initial-build-failed', 'watchEvents': []})

    def test_bounded_deeply_nested_actual_event_file_preserves_original_failure(self):
        from tools.qualify_java_dependency_watch import add_public_watch_events, read_watch_events
        with tempfile.TemporaryDirectory() as temporary:
            events = Path(temporary) / 'events.jsonl'
            raw = b'[' * 16384 + b'0' + b']' * 16384 + b'\n'
            self.assertLess(len(raw), 4 * 1024 * 1024)
            events.write_bytes(raw)
            with self.assertRaises(RecursionError):
                read_watch_events(events)
            original = RuntimeError('original-qualification-failure')
            report = {'passed': False, 'failure': 'initial-build-failed'}
            with self.assertRaises(RuntimeError) as observed:
                try:
                    raise original
                finally:
                    add_public_watch_events(report, lambda: read_watch_events(events))
            self.assertIs(observed.exception, original)
            self.assertEqual(report, {'passed': False, 'failure': 'initial-build-failed', 'watchEvents': []})

    def test_event_reader_keeps_existing_byte_limit_partial_line_and_missing_file_contract(self):
        from tools.qualify_java_dependency_watch import add_public_watch_events, read_watch_events
        with tempfile.TemporaryDirectory() as temporary:
            events = Path(temporary) / 'events.jsonl'
            self.assertEqual(read_watch_events(events), [])
            events.write_bytes(b'{"code":"success"}\n{"partial":')
            self.assertEqual(read_watch_events(events), [{'code': 'success'}])
            report = {'passed': True}
            add_public_watch_events(report, lambda: read_watch_events(events))
            self.assertEqual(report, {'passed': True, 'watchEvents': [{'code': 'success'}]})
            events.write_bytes(b'x' * (4 * 1024 * 1024 + 1))
            with self.assertRaisesRegex(ValueError, 'watch-event-byte-limit'):
                read_watch_events(events)

if __name__ == '__main__':
    unittest.main()
