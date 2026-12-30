"""Independent measurement, archive and approval boundaries for the installed schedule."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from tools.dev_workflow.common import DevError, timing
from tools.experience import invocations, measure, package, terminal


class Measurements(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_isolated_commands_can_detect_windows_architecture_without_wmi(self):
        verifier = self.root / 'gh.exe'
        with patch.dict(os.environ, {'PROCESSOR_ARCHITEW6432': 'AMD64', 'PROCESSOR_ARCHITECTURE': 'x86',
                                     'CARGO_HOME': 'must not escape'}), \
                patch.object(invocations.shutil, 'which', return_value=str(verifier)):
            env = invocations.environment(self.root, verifier)
        self.assertEqual(env['PROCESSOR_ARCHITEW6432'], 'AMD64')
        self.assertEqual(env['PROCESSOR_ARCHITECTURE'], 'x86')
        self.assertNotIn('CARGO_HOME', env)

    def test_upgrade_uses_selected_setup_and_current_binary_before_any_legacy_project(self):
        from types import SimpleNamespace
        from tools.dev_workflow.common import digest, encode
        from tools.experience import transition
        app = SimpleNamespace(store=self.root, env={}, source='a' * 40)
        app.call = lambda *_: {'pins': {'source': app.source, 'language': 'c'}}
        record = {'selection': {'language': 'c', 'profile': 'standard', 'sourceCommit': app.source},
                  'folder': 'distribution-' + 'e' * 64}
        parent = self.root / record['folder'] / 'inputs/frontend'
        (parent / 'bin').mkdir(parents=True)
        binary = parent / 'bin/latent-dev'
        binary.write_bytes(b'current frontend')
        inventory = {'sourceCommit': app.source, 'files': [
            {'path': 'bin/latent-dev', 'executable': True, 'sha256': digest(binary.read_bytes())}]}
        (parent / 'verified-bundle.json').write_bytes(encode(inventory))
        (self.root / 'installed-test.json').write_bytes(encode({**record, 'manifest': digest(encode(inventory))}))
        self.assertEqual(transition.frontend(app, self.root), binary)
        binary.write_bytes(b'changed')
        with self.assertRaisesRegex(DevError, 'different installed'):
            transition.frontend(app, self.root)
        def download(command, **_):
            self.assertEqual(command[:4], ['gh', 'release', 'download', '0.1.0-beta.1'])
            Path(command[-1]).write_bytes(b'unverified setup')
        with patch.object(subprocess, 'run', side_effect=download) as run:
            with self.assertRaisesRegex(DevError, 'wrong beta.1 installer'):
                transition.predecessor(app, self.root / 'early')
            self.assertEqual(run.call_count, 1)

    def test_guest_payload_must_be_shared_not_copied_into_revisions(self):
        pin = 'sha256:' + 'b' * 64
        path = self.root / 'test-abc/tools' / pin[7:] / 'payload'
        path.mkdir(parents=True)
        (path / 'library').write_bytes(b'verified')
        self.assertEqual(measure.guest_storage(self.root, pin)['bytes'], 8)
        (self.root / 'r/test-a/tools' / pin[7:] / 'payload').mkdir(parents=True)
        with self.assertRaisesRegex(DevError, 'revision'):
            measure.guest_storage(self.root, pin)

    def test_delivery_recipient_uses_its_own_verified_tools(self):
        from types import SimpleNamespace
        from tools.dev_workflow.common import digest, encode
        from tools.experience import handoff
        app = SimpleNamespace(store=self.root, source='b' * 40)
        bundle = 'sha256:' + 'a' * 64
        selection = self.root / 'distribution-c'
        inputs = selection / 'inputs'
        installer = inputs / 'native/lsf-install.pyz'
        installer.parent.mkdir(parents=True)
        installer.write_bytes(b'local verifier')
        manifest = encode({'sourceCommit': app.source, 'version': 'selected', 'bootstrap':
                          {'name': installer.name, 'sha256': digest(installer.read_bytes())[7:]}})
        (installer.parent / 'release.json').write_bytes(manifest)
        receipt = {'sourceCommit': app.source, 'backend': 'linux', 'releaseManifestSha256': digest(manifest),
                   'bundles': {'c': bundle}}
        (selection / 'verified.json').write_bytes(encode(receipt))
        name = 'sdk/bin/capsule-test-signer'
        signer = self.root / 'bundles' / bundle[7:] / name
        signer.parent.mkdir(parents=True)
        signer.write_bytes(b'local signer')
        (inputs / 'c').mkdir()
        (inputs / 'c/developer-bundle.json').write_bytes(encode({
            'sourceCommit': app.source, 'archive': {'sha256': bundle},
            'files': [{'path': name, 'executable': True, 'sha256': digest(signer.read_bytes())}]}))
        self.assertEqual(handoff.tools(app, digest(manifest)), (inputs, installer, signer, 'selected'))
        signer.write_bytes(b'donor signer')
        with self.assertRaisesRegex(DevError, 'signer'):
            handoff.tools(app, digest(manifest))
        installer.write_bytes(b'donor installer')
        with self.assertRaisesRegex(DevError, 'installer'):
            handoff.tools(app, digest(manifest))

    def test_refused_edge_follows_only_the_allowed_preparation(self):
        from tools.dev_workflow.common import encode
        app = invocations.Commands('lsf', {}, self.root, 'a' * 40, 'linux')
        def ask(scope):
            return subprocess.CompletedProcess(['lsf'], 4, encode(
                {'request': {'scope': scope, 'identity': 'sha256:' + 'a' * 64}}), b'')
        with patch.object(subprocess, 'run', side_effect=[ask('workspace'), ask('access')]) as run:
            blocked = app.call(self.root, 'run', '2', approve=('workspace',), expect=4)
            self.assertEqual(blocked['request']['scope'], 'access')
            self.assertEqual(run.call_args.args[0][-2:], ['--approve', 'workspace=sha256:' + 'a' * 64])
        with patch.object(subprocess, 'run', return_value=ask('workspace')) as run:
            with self.assertRaises(DevError):
                app.call(self.root, 'run', '2', approve=('workspace',), expect=4)
            self.assertEqual(run.call_count, 2)

    def test_counter_dispatch_is_single_shot_with_no_terminal_reply(self):
        app = invocations.Commands(self.root / 'lsf', {}, self.root, 'a' * 40, 'linux')
        def check(command, **kw):
            self.assertEqual(command[1:6], ['state', 'add', 'accepted', '3', '--apply'])
            self.assertEqual(kw['stdout'], subprocess.DEVNULL)
            return subprocess.CompletedProcess(command, 0, None, b'')
        with patch.object(subprocess, 'run', side_effect=check) as run:
            app.discard_counter_reply(self.root / 'inventory')
            self.assertEqual(run.call_count, 1)
        self.assertEqual(app.rows[-1]['stage'], 'discarded-counter-reply')

    def test_counter_edits_cover_the_actual_six_starters_including_c_header(self):
        from tools.dev_workflow import compact_counter
        from tools.experience import journey
        self.assertEqual(len(compact_counter.RULES), 6)
        for language, (name, code) in compact_counter.RULES.items():
            with self.subTest(language=language):
                root = self.root / language
                handler = root / name
                handler.parent.mkdir(parents=True)
                for other in ('a_test.go', 'a.d.ts'):
                    (root / 'src' / other).write_bytes(b'')
                with self.assertRaisesRegex(DevError, 'no editable application source'):
                    journey.editable_source(root)
                handler.write_text(code, encoding='utf-8')
                self.assertEqual(journey.editable_source(root), handler)

    def test_site_checks_distinguish_origin_refusal_from_method_refusal(self):
        from tools.experience import composition
        endpoint = 'http://127.0.0.1:12345/'
        with patch.object(composition.http.client, 'HTTPConnection') as connect:
            client = connect.return_value
            response = client.getresponse.return_value
            response.read.return_value = b''
            response.status = 403
            composition.request(endpoint, 'POST', '/api/status', 403)
            client.request.assert_called_once_with('POST', '/api/status', headers={})
            with self.assertRaisesRegex(DevError, 'returned 403, expected 405'):
                composition.request(endpoint, 'POST', '/api/status', 405, same_origin=True)
            response.status = 405
            composition.request(endpoint, 'POST', '/api/status', 405, same_origin=True)
            client.request.assert_called_with('POST', '/api/status', headers={'Origin': endpoint[:-1]})
            with self.assertRaisesRegex(DevError, 'loopback'):
                composition.request('https://example.test/', 'POST', '/api/status', 405, same_origin=True)

    def test_authored_wit_is_checked_independently_of_the_resolved_world(self):
        from types import SimpleNamespace
        from tools.dev_workflow import compact_methods as methods
        from tools.experience import article

        surface = methods.declared('shop:quotes@1.0.0', ['quote(items: u32) -> u32'])
        source = self.root / 'api.wit'
        spec = SimpleNamespace(template='greeting', api='api.wit', tenant='shop')
        for imports in ('', '    import wasi:clocks/monotonic-clock@0.2.0;\n'):
            preset = surface.document('world service {\n' + imports + '    export api;\n}\n')
            source.write_bytes(surface.document())
            expected = {'runtimeImports': methods.imports(preset.decode())}

            def inspect(directory, *args):
                self.assertEqual(args, ('api', 'inspect', '--wit'))
                files = {'app/wit/world.wit': preset}
                methods.apply(spec, files, {spec.api: (directory / spec.api).read_bytes()}, {})
                wit = files['app/wit/world.wit'].decode()
                return {'origin': spec.api, 'wit': wit, 'runtimeImports': methods.imports(wit)}

            result = article.inspect_authored(SimpleNamespace(call=inspect), self.root, expected)
            self.assertIn(b'// Quote prices', result)
            self.assertEqual(source.read_bytes(), result)
            source.write_bytes(surface.document())
            old = dict(expected, origin=spec.api, wit=preset.decode())
            with self.assertRaisesRegex(DevError, 'authored interface'):
                article.inspect_authored(SimpleNamespace(call=lambda *_: old), self.root, expected)

    def test_only_test_revisions_may_reuse_the_exact_signed_pair(self):
        import json
        source, head = 'a' * 40, 'b' * 40
        check = {'filename': 'tools/experience/article.py', 'status': 'modified'}
        observer = dict(check, filename='tools/performance/draft_backlog.py')
        test = dict(check, filename='tools/tests/test_performance_draft.py')
        allowed = dict(status='ahead', base=source, head=head, files=[check, observer, test])
        with patch.object(subprocess, 'check_output') as compare:
            package.verify_revision(source, source)
            compare.assert_not_called()
            compare.return_value = json.dumps(allowed)
            package.verify_revision(source, head)
            self.assertIn(f'{source}...{head}', compare.call_args.args[0][2])
            for bad in (dict(status='diverged'), dict(base=head), dict(head=source), dict(files=[]),
                        dict(files=[check] * 300), dict(files=[dict(check, status='renamed')]),
                        dict(files=[observer, dict(check, filename='tools/performance/score.py')]),
                        dict(files=[observer, dict(check, filename='tools/dev_workflow/service.py')]),
                        dict(files=[observer, dict(check, filename='tools/lsf_launcher.py')])):
                compare.return_value = json.dumps(allowed | bad)
                with self.assertRaisesRegex(DevError, 'candidate changed'):
                    package.verify_revision(source, head)

    def test_archive_rejects_a_swapped_plan_before_installation(self):
        from tools.dev_workflow.common import digest
        binary = self.root / 'experience.pyz'
        package.probe(binary, selection_hash=digest(b'original'))
        (self.root / 'selection.json').write_bytes(b'changed')
        result = subprocess.run([sys.executable, '-I', '-B', binary, '--language', 'c',
                                 '--work', 'work', '--output', 'output'], cwd=self.root, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'candidate selection changed', result.stderr)
        self.assertFalse((self.root / 'work').exists())

    def test_draft_observer_alternates_foreground_windows_only_in_the_c_control(self):
        from unittest.mock import Mock
        from tools.experience import draft_cost
        from tools.performance import draft_pressure
        clients = {key: Mock() for key in ('reference', 'candidate')}
        calls = []

        def trial(probe, app, language, *, mode='standard'):
            self.assertEqual(probe, self.root / 'experience.pyz')
            self.assertIn(language, ('go', 'c'))
            if mode == 'foreground':
                calls.append(app)
            return {'backlog': {'editNs': [1] * 18, 'queryNs': [2] * 18,
                                'acknowledged': 36, 'remaining': 0}}

        with patch.object(draft_cost, 'trial', trial):
            result = draft_cost.run(self.root, clients, clients, 'go')
            self.assertFalse(calls)
            self.assertNotIn('foreground', result['candidate'])
            result = draft_cost.run(self.root, clients, clients, 'c')
        a, b = clients.values()
        self.assertEqual(calls, [a, b, b, a] * (draft_pressure.SESSIONS // 2))
        for side in clients:
            self.assertEqual(result[side]['foreground']['observations'], 112)
            self.assertEqual(result[side]['foreground']['queryNs']['p99'], 2)

    def test_draft_observer_uses_only_the_installed_helper_of_the_selected_kit(self):
        from tools.dev_workflow import state
        from tools.dev_workflow.common import digest
        from tools.experience import draft_cost

        store = self.root
        folder = store / ('distribution-' + 'b' * 64) / 'inputs'
        (folder / 'frontend').mkdir(parents=True, mode=0o700)
        helper = folder / 'frontend/helper.pyz'
        helper.write_bytes(b'installed')
        name = 'kit-' + '8' * 64 + '.json'
        row = dict(language='go', backend='linux', profile='transaction', directory=str(folder),
                   helper=digest(b'installed'), source='3' * 40)
        state.atomic(store, name, row)
        state.atomic(store, 'current-go-transaction.json', {'selection': name})
        self.assertEqual(draft_cost.installed(store, row['source'], 'go'), (row, b'installed'))
        with self.assertRaisesRegex(DevError, 'wrong installed'):
            draft_cost.installed(store, '9' * 40, 'go')
        helper.write_bytes(b'unrelated')
        with self.assertRaisesRegex(DevError, 'helper changed'):
            draft_cost.installed(store, row['source'], 'go')
        state.atomic(store, 'current-go-transaction.json', {'selection': '../' + name})
        with self.assertRaisesRegex(DevError, 'invalid transaction selector'):
            draft_cost.installed(store, row['source'], 'go')

    def test_isolated_zipapp_imports_without_project_code_sdk_or_checkout(self):
        binary = self.root / 'experience.pyz'
        package.probe(binary)
        with zipfile.ZipFile(binary) as reader:
            self.assertIn('tools/performance/draft.py', reader.namelist())
            self.assertIn('tools/java_transaction_qualification/current_recipient.py', reader.namelist())
            self.assertNotIn('tools/dev_workflow/compact_revisions.py', reader.namelist())
            for path in reader.namelist():
                self.assertFalse(path.endswith(('compact_project.py', 'helper.py', '.wit', '.wasm', '.exe')))
                self.assertNotIn('sdk/', path)
        result = subprocess.run([sys.executable, '-I', '-B', binary, '--help'], cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'--language', result.stdout)

    def test_fresh_git_history_counts_hidden_files_and_detects_one_line_diff(self):
        app = self.root / 'example'
        app.mkdir()
        handler = app / 'index.html'
        handler.write_text('one\n', encoding='utf-8', newline='\n')
        (app / '.gitignore').write_bytes(b'discard\n')
        probe = measure.Project(app, starter=False, author=['index.html'])
        self.assertEqual(probe.samples['creation']['otherBytes'], 8)
        self.assertGreater(probe.history[0]['packedBytes'], 0)
        with self.assertRaises(DevError):
            measure.Project(app, starter=False)
        (app / 'discard').write_bytes(b'ignored data')
        with self.assertRaisesRegex(DevError, 'discard'):
            probe.capture('run')
        (app / 'discard').unlink()
        handler.write_bytes(b'two\n')
        with self.assertRaisesRegex(ValueError, 'index.html'):
            probe.capture('unchanged')
        probe.commit('one-line', {'index.html'})
        self.assertEqual(probe.history[-1]['files'], ['index.html'])
        self.assertEqual(measure.blobs(probe.clone(self.root / 'cold clone')), probe.original)

    def test_recipient_archive_uses_only_tracked_history_and_selected_export(self):
        import tarfile
        from tools.experience import transfer

        app = self.root / 'donor'
        app.mkdir()
        (app / 'handler.c').write_bytes(b'int main(void) { return 0; }\n')
        history = measure.Project(app, starter=False)
        (app / 'local.secret').write_bytes(b'should not cross accounts')
        record = transfer.archive(self.root, app, 'online')
        self.assertGreater(record['repositoryBytes'], 0)
        target = self.root / 'isolated'
        target.mkdir()
        with tarfile.open(self.root / 'online.tar') as tar:
            self.assertEqual(tar.getnames(), ['git.bundle'])
            tar.extractall(target, filter='data')
        measure.git(target, 'clone', '--quiet', '--branch', 'main', 'git.bundle', 'cloned')
        self.assertEqual(measure.blobs(target / 'cloned'), history.original)
        inputs = self.root / 'transfer'
        inputs.mkdir()
        (inputs / 'manifest').write_bytes(b'owned')
        transfer.archive(self.root, app, 'offline', inputs)
        with tarfile.open(self.root / 'offline.tar') as tar:
            self.assertEqual(tar.getnames(), ['git.bundle', 'inputs/manifest'])

    def test_old_project_metadata_requires_authenticated_template_digest(self):
        from tools.experience import predecessor

        stub = self.root / 'wrong.zip'
        with zipfile.ZipFile(stub, 'x') as archive:
            archive.writestr('templates/c/greeting/template.json', b'{"project":{"language":"c"}}')
        with zipfile.ZipFile(stub) as archive, self.assertRaisesRegex(DevError, 'digest mismatch'):
            predecessor.read_fixture(archive, 'c', 'greeting')

    def test_external_client_checks_the_portable_pin_and_rejects_an_ignored_sdk(self):
        from tools.dev_workflow import compact_client
        from tools.experience import clients
        directory = self.root / 'orders'
        directory.mkdir()
        source = '3' * 40
        bundle = 'sha256:' + '4' * 64
        package = {'version': '0.1.0-beta.1', 'sourceCommit': source, 'archive': {'sha256': bundle}}
        choice = {'version': package['version'], 'bundle': bundle, 'contract': compact_client.API,
                  'operations': compact_client.OPERATIONS, 'source': 'main.go'}
        (directory / 'lsf-client.lock').write_bytes(compact_client.reference('go', package, {'profile': 'current'}, []))
        (directory / 'main.go').write_bytes(b'package main\n')
        with self.assertRaisesRegex(DevError, 'wrong client profile'):
            clients.sample(directory, 'go', choice, '5' * 40)
        with tempfile.TemporaryDirectory(dir=directory):
            with self.assertRaisesRegex(DevError, 'other than a source and lock'):
                clients.sample(directory, 'go', choice, source)
        checkout = clients.sample(directory, 'go', choice, source)
        self.assertEqual(checkout.capture('after')['files'], 2)
        checkout.clone(self.root / 'other')
        self.assertEqual(len(checkout.history), 1)

    def test_namespace_rule_only_names_the_hosted_jobs_private_binary(self):
        from tools.experience import linux_host
        path = '/home/runner/work/_temp/tmp4v1b64k2/prerequisites/usr/bin/bwrap'
        hosted = {'GITHUB_ACTIONS': 'true', 'RUNNER_ENVIRONMENT': 'github-hosted',
                  'GITHUB_EVENT_NAME': 'workflow_dispatch', 'RUNNER_OS': 'Linux',
                  'GITHUB_WORKFLOW_REF': linux_host.WORKFLOW + '@refs/heads/development',
                  'RUNNER_TEMP': '/home/runner/work/_temp'}
        profile = linux_host.hosted_profile(path, hosted)
        self.assertIn(path.encode(), profile)
        self.assertIn(b'  userns,\n', profile)
        self.assertNotIn(b'*', profile)
        for key in hosted:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'hosted development'):
                linux_host.hosted_profile(path, {**hosted, key: 'other'})
        for bad in (path + '\n', path.replace('4v1b64k2', '*'), path.replace('usr/bin', '../bin'),
                    path.replace('bwrap', 'python'), '/usr/bin/bwrap'):
            with self.assertRaisesRegex(ValueError, 'launcher path'):
                linux_host.hosted_profile(bad, hosted)

    def test_temporary_namespace_rule_removed_on_failure_without_replacing_existing_policy(self):
        from tools.experience import linux_host
        from hashlib import sha256
        launcher = self.root / 'usr/bin/bwrap'
        launcher.parent.mkdir(parents=True)
        launcher.write_bytes(b'host tool')
        launcher.chmod(0o500)
        with (patch.object(Path, 'exists', return_value=True),
              patch.object(Path, 'read_text', return_value='1'),
              patch.object(linux_host, 'hosted_profile', return_value=b'only-this-job'),
              patch.object(subprocess, 'run') as command):
            with self.assertRaisesRegex(ValueError, 'launcher binary'), linux_host.compiler_namespaces(self.root):
                self.fail('unexpected launcher accepted')
            command.assert_not_called()
            with patch.object(linux_host, 'BWRAP_SHA256', sha256(b'host tool').hexdigest()):
                with self.assertRaisesRegex(RuntimeError, 'probe failed'), linux_host.compiler_namespaces(self.root):
                    raise RuntimeError('probe failed')
                self.assertEqual([call.args[0][-1] for call in command.call_args_list], ['--add', '--remove'])
                for call in command.call_args_list:
                    self.assertIn('-n', call.args[0])
                    self.assertIn('--skip-cache', call.args[0])
                    self.assertEqual(set(call.kwargs['env']), {'PATH'})
                    self.assertEqual(call.kwargs['input'], b'only-this-job')
                command.reset_mock()
                command.side_effect = subprocess.CalledProcessError(1, ['profile exists'])
                with self.assertRaises(subprocess.CalledProcessError), linux_host.compiler_namespaces(self.root):
                    self.fail('profile collision')
                command.assert_called_once()

    def test_compiler_host_separates_donor_and_disconnected_account(self):
        from tools.experience import linux_host
        mounts = [(self.root / 'support', '/probe'), (self.root / 'git', '/usr/bin/git')]
        with patch.dict(os.environ, {'GH_TOKEN': 'test-only', 'GITHUB_TOKEN': 'other', 'SECRET': 'canary'}):
            for offline, uid, user in ((True, '23002', 'lsfremote'), (False, '23001', 'lsfqa')):
                home = self.root / user
                cmd, env = linux_host.isolated_launch(self.root, mounts, home, offline=offline)
                self.assertEqual(cmd[cmd.index('--uid') + 1], uid)
                self.assertEqual(cmd[cmd.index('--gid') + 1], uid)
                self.assertEqual(cmd[cmd.index('--cap-drop') + 1], 'ALL')
                self.assertIn(self.root / 'usr/bin/bwrap', cmd)
                self.assertIn('--unshare-user', cmd)
                self.assertIn('--unshare-all', cmd)
                self.assertEqual('--share-net' in cmd, not offline)
                self.assertEqual(cmd.count('--bind'), 1)
                self.assertEqual(cmd[cmd.index('--bind') + 1], home)
                self.assertEqual(env['HOME'], '/home/' + user)
                self.assertEqual(env.get('GH_TOKEN'), None if offline else 'test-only')
                self.assertNotIn('test-only', str(cmd))
                self.assertFalse({'SECRET', 'GITHUB_TOKEN'} & env.keys())
                for source, target in mounts:
                    self.assertEqual(cmd[cmd.index(target) - 2:cmd.index(target)], ['--ro-bind', source])

    def test_unavailable_inner_sandbox_prevents_start_and_releases_home(self):
        from tools.experience import linux_host
        with (patch.object(linux_host, 'image_files', return_value=self.root),
              patch.object(Path, 'read_text', return_value='0'),
              patch.object(linux_host.subprocess, 'run',
                           side_effect=subprocess.CalledProcessError(1, 'bwrap')) as launch):
            with self.assertRaises(subprocess.CalledProcessError):
                with linux_host.run_host('image', [], self.root, 'c', 'offline'):
                    self.fail('unexpected host start')
        launch.assert_called_once()
        cmd = launch.call_args.args[0]
        self.assertIn('/usr/bin/bwrap', cmd)
        self.assertNotIn('GH_TOKEN', launch.call_args.kwargs['env'])
        self.assertNotIn('/probe/experience.pyz', cmd)
        self.assertFalse(cmd[cmd.index('--bind') + 1].exists())

    def test_client_host_cannot_mount_a_guest_transfer(self):
        from tools.experience import linux_host
        with self.assertRaisesRegex(ValueError, 'without donor inputs'):
            linux_host.recipient('image', [], 'client', self.root / 'data', None, self.root, 'c')

    def test_retained_bytes_and_measured_regression_thresholds(self):
        (self.root / 'bundles').mkdir()
        (self.root / 'distribution-test').mkdir()
        (self.root / 'bundles/sdk').write_bytes(b'abc')
        (self.root / 'distribution-test/sdk').write_bytes(b'toolkit')
        initial = measure.storage(self.root)
        (self.root / 'app-123').mkdir()
        (self.root / 'app-123/receipt').write_bytes(b'proof')
        later = measure.storage(self.root)
        self.assertEqual(later['bytes'] - initial['bytes'], 5)
        measure.unchanged_shared(initial, later, downloaded=0)
        with self.assertRaises(DevError):
            measure.unchanged_shared(initial, later, downloaded=1)
        baseline = {'host': measure.host(), 'workload': 'reused', 'samples': [1000, 1100, 1050]}
        self.assertEqual(measure.evaluate(baseline, baseline)['medianMillis'], 1050)
        with self.assertRaises(DevError):
            measure.evaluate(baseline, dict(baseline, samples=[3200, 3500, 3300]))
        with self.assertRaises(DevError):
            measure.evaluate(baseline, dict(baseline, workload='cold'))

    def test_controller_counters_only_collect_known_numeric_work(self):
        from tools.dev_workflow.common import work_units
        with patch.dict(os.environ, {'LSF_TIMINGS': '1'}), patch('builtins.print') as sink:
            work_units('snapshot-files', 4, 500)
        output = ' '.join(map(str, sink.call_args.args)).encode()
        raw = (output + b'\r\nlsf.work snapshot-files 1 32\nlsf.work framed-requests 1 823\n'
               b'lsf.work external 9 2\nlsf.work verified-files 1 34 private\n'
               b'lsf.work snapshot-files 99999999999999999 1\n')
        self.assertEqual(measure.events(raw)['controllerWork'], {
            'snapshot-files': {'count': 5, 'bytes': 532}, 'framed-requests': {'count': 1, 'bytes': 823}})
        self.assertNotIn('controllerWork', measure.events(b'lsf.timing build 321 0 0\n'))
        with patch.dict(os.environ, {'LSF_TIMINGS': '0'}), patch('builtins.print') as muted:
            work_units('framed-requests', 1, 200)
        muted.assert_not_called()

    def test_metrics_and_prompt_sequences_are_bounded(self):
        with patch.dict(os.environ, {'LSF_TIMINGS': '1'}), patch('builtins.print') as sink:
            timing('download', time.monotonic(), payload=215, reused=31)
        value = ' '.join(map(str, sink.call_args.args)).encode()
        counters = measure.events(value + b'\nlsf.timing build 321 0 0\nlsf.snapshot 24166\nlsf.snapshot 27188\n')
        self.assertEqual((counters['temporarySnapshots'], counters['largestSnapshotBytes']), (2, 27188))
        self.assertEqual((counters['downloadBytes'], counters['reusedBytes']), (215, 31))
        self.assertEqual(counters['stagesMillis']['build'], 321)
        good = b'Build examples/hello with the verified c recipe? [y/N] '
        answered = []
        self.assertTrue(terminal.approve(good, ['build'], answered))
        self.assertFalse(terminal.approve(good, ['build'], answered))
        with self.assertRaises(DevError):
            terminal.approve(good + b'\n' + good, ['build'], answered)
        with self.assertRaises(DevError):
            terminal.approve(b'Unknown operation? [y/N] ', ['build'], [])

    def test_missing_activation_or_skip_never_claims_node_execution(self):
        for result in ({'status': 'passed'}, {'status': 'skipped', 'activationId': 'one', 'expectedRevision': 'r'}):
            with self.assertRaises(DevError):
                invocations.assertions({'passed': True, 'tests': [dict(result, id='greeting')]}, ['greeting'])
