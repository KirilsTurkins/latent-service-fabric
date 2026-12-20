"""Fast checks for the same bootstrap used in the installed launcher."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile

from tools import build_dev_candidate, lsf_inventory, lsf_launcher, lsf_native, lsf_transfer, lsf_wheel
from tools.dev_workflow import candidate_release as release, compact_client, paths, state
from tools.dev_workflow.common import DevError, digest, encode

VERSION = '0.1.0-beta.1'
COMMIT = '4' * 40


class InstallerTests(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.root = Path(owner.name).resolve()
        self.store = self.root / 'store'
        paths.new_directory(self.store)

    def wheel(self, name):
        folder = self.root / name
        paths.new_directory(folder)
        starter = folder / release.STARTER
        build_dev_candidate.build(starter, COMMIT)
        policy = dict(version=VERSION, sourceCommit=COMMIT)
        return lsf_wheel.write(folder, starter, {'developer': policy, 'runtime': policy}, estimates={'c': 91},
                               developer_run=1, native_run=2)

    def test_candidate_launcher_requires_the_original_signed_starter_and_both_exact_runs(self):
        from tools import dev_candidate
        from tools.tests.test_dev_candidate import DEVELOPER, RUNTIME, SOURCE, catalog

        starter = self.root / release.STARTER
        build_dev_candidate.build(starter, SOURCE)
        policies = {'developer': dict(DEVELOPER, version=VERSION), 'runtime': dict(RUNTIME, version=VERSION)}
        approval = self.root / 'approved.json'
        approval.write_bytes(encode(policies))
        destination = self.root / 'new installation'
        options = SimpleNamespace(policies=approval, developer_run='45', runtime_run='61', output=destination)
        dev = catalog(45, DEVELOPER['workflow'], ['developer-setup-candidate-'] + [
            p.artifact + '-candidate-' for p in release.products(VERSION).values()])
        native = catalog(61, RUNTIME['workflow'], ['native-runtime-candidate-development-test-'])
        verifier = self.root / 'gh'
        verifier.write_bytes(b'independent verifier')
        delivered = starter.read_bytes()

        def download(exe, directory, row):
            self.assertEqual((exe, row['run']), (verifier, '45'))
            paths.new_directory(directory)
            (directory / release.STARTER).write_bytes(delivered)
            (directory / 'attestation.json').write_bytes(b'proof')

        def select(exe, root, number, policy):
            self.assertEqual(policy, policies['developer' if number == '45' else 'runtime'])
            return {'45': dev, '61': native}[number]

        with mock.patch.object(dev_candidate.shutil, 'which', return_value=str(verifier)), \
                mock.patch.object(dev_candidate, 'successful_run', side_effect=select), \
                mock.patch.object(dev_candidate, 'download', side_effect=download), \
                mock.patch.object(dev_candidate.bundle, 'verify_inventory') as authenticate:
            run = lambda: dev_candidate.launcher(options, starter, SOURCE, build_dev_candidate.VERIFIERS['linux'])
            delivered += b'changed'
            with self.assertRaisesRegex(DevError, 'different-starter'):
                run()
            self.assertFalse(destination.exists())
            authenticate.assert_not_called()
            delivered = starter.read_bytes()
            authenticate.side_effect = DevError('untrusted setup')
            with self.assertRaisesRegex(DevError, 'untrusted setup'):
                run()
            self.assertFalse(destination.exists())
            authenticate.side_effect = None
            receipt = run()
            self.assertEqual(authenticate.call_args.args[:3], (delivered, b'proof', policies['developer']))
            self.assertEqual(authenticate.call_args.kwargs['subject'], release.STARTER)
            wheel = destination / receipt['wheel']
            self.assertEqual(receipt['sha256'], digest(wheel.read_bytes()))
            self.assertIn(receipt['sha256'], (destination / 'install.txt').read_text('ascii'))
            with zipfile.ZipFile(wheel) as archive:
                metadata = json.loads(archive.read('latent_service_fabric/install.json'))
                self.assertEqual((metadata['developerRun'], metadata['nativeRun'], metadata['mode']), (45, 61, 'candidate'))
                self.assertEqual(metadata['starter'], digest(delivered))
                self.assertEqual(set(metadata['bytesByRole']), set(release.products(VERSION)) | {'native'})
            with self.assertRaisesRegex(DevError, 'new-launcher'):
                run()

    def test_exact_bootstrap_in_empty_unicode_directory(self):
        wheel = self.wheel('first')
        self.assertEqual(self.wheel('second').read_bytes(), wheel.read_bytes())
        self.assertEqual(wheel.name, 'latent_service_fabric-0.1.0b1-py3-none-any.whl')
        checksum = hashlib.sha256(wheel.read_bytes()).hexdigest()
        selection = {'version': VERSION, 'bundles': {'setup': {'files': [{'asset': wheel.name, 'sha256': checksum}]}}}
        requirement = lsf_wheel.requirements(selection)
        self.assertIn(b'--no-index\n--only-binary=:all:\n--require-hashes', requirement)
        self.assertIn((wheel.name + ' --hash=sha256:' + checksum).encode(), requirement)
        outside = self.root / 'fresh cli \u03bb'
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(outside)
        package = outside / 'latent_service_fabric'
        (outside / 'sitecustomize.py').write_text('raise RuntimeError("project code ran")')
        def run(*args, expected=0):
            result = subprocess.run([sys.executable, '-I', '-B', '-S', str(package / 'launcher.py'), *args,
                                     '--state-root', str(outside / 'missing'), '--json'], cwd=outside,
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, expected, result.stderr)
            return json.loads(result.stdout)
        self.assertEqual(run('version')['version'], VERSION)
        self.assertEqual(run('--backend=ssh', 'new', 'hello', '--lang=c', '--plan')['backend'], 'ssh')
        for action in ('offline', 'cache', 'delivery'):
            reply = run(action, 'private-bad-option', expected=2)
            self.assertEqual(reply['code'], 'invalid-command-line')
            self.assertNotIn('private-bad-option', str(reply))
            self.assertEqual(reply['next'], 'lsf ' + action + ' --help')
        self.assertEqual(run('new', 'hello', '--lang', expected=2)['code'], 'invalid-command-line')
        home = run('help')
        for action in ('workspace', 'server', 'delivery', 'cache', 'client', 'web', 'library', 'state', 'watch'):
            self.assertIn(action, home['subcommands'])
        self.assertIn('--plan', run('new', '--help')['help'])
        self.assertIn('--package', run('help', 'api', 'add')['help'])
        self.assertIn('--output', run('offline', 'pack', '-h')['help'])
        self.assertIn('--receipt', run('delivery', 'verify', '--help')['help'])
        self.assertNotIn('--selection-sha256', run('client', '--help')['help'])
        self.assertNotIn('--inputs', run('help', 'restore')['help'])
        self.assertFalse((outside / 'missing').exists())
        self.assertIn('helper', run('doctor'))
        self.assertEqual(run('restore', '--lang', 'c', '--plan')['selectedAssetBytes'], 91)
        self.assertNotIn('wsl', run('restore', '--backend', 'ssh', '--lang', 'c', '--plan')['roles'])
        self.assertEqual(run('new', 'hello', '--lang', 'c', expected=4)['request']['scope'], 'download')
        self.assertIn('offline', run('new', 'hello', '--lang', 'c', '--offline', expected=2)['error'])
        self.assertFalse((outside / 'missing').exists())
        self.assertFalse((outside / 'hello').exists())
        with (package / release.STARTER).open('ab') as stream:
            stream.write(b'changed')
        self.assertFalse(run('version', expected=2)['ok'])

    def test_literal_sample_values_never_act_as_launcher_flags_or_approvals(self):
        from tools.dev_workflow import compact_cli, public_options
        literal = ['--json', '--approve', 'download=private', '--state-root', 'elsewhere', '--help']
        head, tail = public_options.route(['--project=here', '--backend', 'linux', 'run', '--', *literal])
        self.assertEqual(head, ['run', '--project', 'here', '--backend', 'linux'])
        self.assertEqual(tail, ['--', *literal])
        self.assertIsNone(lsf_launcher.argument(head, '--state-root'))
        parsed = compact_cli.parser().parse_args(compact_cli.normalize(['run', *tail]))
        self.assertFalse(parsed.json)
        self.assertFalse(parsed.approve)
        self.assertEqual(parsed.values, literal)

    def test_bad_arguments_are_data_only_and_do_not_echo_the_value(self):
        cli = Path(__file__).resolve().parents[1] / 'lsf.py'
        marker = 'https://reader' + ':local-placeholder' + '@invalid.test/private-path'
        for args in (['api', 'add', 'price', '--returns', marker],
                     ['state', 'remove', '--app'], ['--project'], [marker]):
            with self.subTest(command=args[0]):
                result = subprocess.run([sys.executable, '-I', '-B', cli, *args, '--json'],
                                        capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr, b'')
                self.assertNotIn(marker.encode(), result.stdout)
                payload = json.loads(result.stdout)
                self.assertEqual(payload['code'], 'invalid-command-line')
                self.assertFalse(payload['ok'])
                if args[0] == 'api':
                    self.assertIn('--returns', payload['error'])
                    self.assertEqual(payload['next'], 'lsf api add --help')
        result = subprocess.run([sys.executable, '-I', '-B', cli, 'new', 'hello', '--lang', marker],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(marker.encode(), result.stdout + result.stderr)
        self.assertIn(b'lsf new --help', result.stderr)

    def test_damaged_installer_is_left_in_place_until_full_authentication_and_replacement(self):
        from tools.dev_workflow import toolkit_versions
        selection = {'version': VERSION, 'sourceCommit': COMMIT, 'backend': 'client',
                     'language': None, 'profile': None, 'channel': 'candidate'}
        receipt = {'version': VERSION, 'sourceCommit': COMMIT, 'backend': 'client',
                   'language': None, 'bundles': {'linux': 'sha256:' + 'b' * 64}}
        key = toolkit_versions.key(selection)
        original = b'authenticated installer'

        def fetch(_selection, _meta, current, _verifier, _downloads):
            paths.new_directory(current / 'inputs')
            paths.write_new(current / 'inputs/asset', original)
            return receipt

        def install(again=False):
            return lsf_launcher.install(self.store, key, selection, {}, None, None, repair=again)

        with mock.patch.object(lsf_launcher, 'fetch', side_effect=fetch), \
                mock.patch.object(lsf_launcher, 'frontend'), \
                mock.patch.object(lsf_transfer.bundle, 'cached', return_value={}):
            first = install()
            old = self.store / first['folder'] / 'inputs/asset'
            old.write_bytes(b'damaged')
            with mock.patch.object(lsf_launcher, 'fetch', side_effect=DevError('authentication failed')):
                with self.assertRaisesRegex(DevError, 'authentication failed'):
                    install(True)
            self.assertEqual(state.load(self.store, key), first)
            self.assertEqual(old.read_bytes(), b'damaged')
            fixed = install(True)
            self.assertNotEqual(first['folder'], fixed['folder'])
            self.assertEqual(state.load(self.store, key), fixed)
            self.assertEqual(old.read_bytes(), b'damaged')
            self.assertEqual((self.store / fixed['folder'] / 'inputs/asset').read_bytes(), original)
            self.assertEqual(install(True), fixed)
            self.assertEqual(len(list(self.store.glob('distribution-*'))), 2)
            self.assertEqual(lsf_inventory.scan(self.store)['retainedDistributions'], 1)
            for verb, expected in [('block', True), ('unblock', False)]:
                lsf_inventory.cache([verb, '--source', COMMIT, '--apply'], self.store, lambda *a, **k: None)
                self.assertEqual(toolkit_versions.blocked(self.store, COMMIT), expected)
            with self.assertRaises(DevError):
                lsf_transfer.distribution(receipt, first['manifest'], '../bad')

    def test_resume_only_publisher_matched_bytes_and_retain_other_selections(self):
        data = {'index': b'inventory', 'archive': b'compiler'}
        roles = [{'name': name, 'asset': name, 'size': len(raw), 'sha256': digest(raw)[7:]} for name, raw in data.items()]
        selected = SimpleNamespace(index={'version': VERSION, 'bundles': {'c': {'files': roles}}}, catalog={})
        fetched = []
        def transfer(gh, parent, tag, catalog, files):
            name, = files
            fetched.append(name)
            if len(fetched) == 2:
                raise OSError('interrupted')
            paths.write_new(parent / name, data[name])
        with mock.patch.object(release, 'fetch', transfer):
            with self.assertRaises(OSError):
                lsf_transfer.Downloads(self.store)(selected, None, self.root / 'c')
            self.assertEqual(lsf_inventory.scan(self.store)['reclaimableBytes'], len(data['index']))
            resumed = lsf_transfer.Downloads(self.store)
            destination = self.store / ('distribution-' + 'e' * 64) / 'inputs'
            destination.mkdir(parents=True)
            resumed(selected, None, destination / 'c')
            resumed.finish()
            self.assertEqual(fetched, ['index', 'archive', 'archive'])
            # Copy by content, never expose a writable alias.
            other = self.root / 'other'
            paths.new_directory(other)
            resumed(selected, None, other / 'c')
            (other / 'c/index').write_bytes(b'changed')
            self.assertEqual((destination / 'c/index').read_bytes(), data['index'])
            self.assertEqual(len(fetched), 3)
        cache = self.store / 'pending-assets'
        pending = cache / ('a' * 64)
        pending.write_bytes(b'new')
        lsf_inventory.cache(['prune'], self.store, lambda *a, **k: None)
        self.assertTrue(pending.exists())
        lsf_inventory.cache(['prune', '--apply'], self.store, lambda *a, **k: None)
        self.assertFalse(pending.exists())
        self.assertTrue((destination / 'c/index').exists())

    def test_offline_exact_members_and_tamper_after_inspection(self):
        selection = {'version': VERSION, 'backend': 'ssh', 'channel': 'release', 'language': 'c', 'profile': 'standard'}
        directory = self.root / 'portable'
        directory.mkdir()
        entries = {}
        for name in lsf_transfer.allowed(selection):
            path = directory / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'x')
            entries[name] = {'sha256': digest(b'x'), 'size': 1}
        index = {'schemaVersion': lsf_transfer.FORMAT, 'files': entries, 'selection': selection, 'releaseCommit': COMMIT}
        (directory / lsf_transfer.INDEX).write_bytes(encode(index))
        self.assertEqual(lsf_transfer.inspect(directory, selection), index)
        self.assertNotIn('wsl', {name.split('/')[0] for name in entries})
        (directory / 'candidate.json').write_bytes(b'y')
        with self.assertRaisesRegex(DevError, 'transfer-member-changed'):
            lsf_transfer.copy(directory, self.store, 'candidate.json', 16384, entries['candidate.json'])
        (directory / 'key').write_bytes(b'private')
        with self.assertRaisesRegex(DevError, 'unexpected-offline-member'):
            lsf_transfer.inspect(directory, selection)

    def test_client_plan_excludes_native_rejects_unsupported_hosts(self):
        with mock.patch.object(sys, 'platform', 'linux'):
            client = lsf_transfer.allowed({'version': VERSION, 'backend': 'client', 'language': None,
                                           'channel': 'release', 'profile': None})
            self.assertEqual({name.split('/')[0] for name in client if '/' in name}, {'clients', 'linux'})
        with mock.patch.object(sys, 'platform', 'win32'):
            with self.assertRaisesRegex(DevError, 'client-only-installation-requires-linux'):
                lsf_launcher.run(['client', 'inspect', '--state-root', str(self.store)], {'sourceCommit': COMMIT})

    def test_evaluate_checks_the_child_before_sending_any_readiness_command(self):
        # Windows selectors cannot monitor process pipes. The fixture emits a
        # single stdout line or EOF, so the desktop can read that line directly.
        if os.name == 'nt':
            def chunks(child):
                yield child.stdout, child.stdout.readline()
            self.enterContext(mock.patch.object(lsf_native.node_output, 'pipe_chunks', chunks))
        config = self.store / 'config'
        paths.new_directory(config)
        paths.write_new(config / 'node.json', encode({'nodeId': 'owned', 'bind': '127.0.0.1:38381'}))
        # Skip the initial bind diagnostic to exercise a collision after it passed.
        event = {'schemaVersion': 'latent.standalone.status.v1', 'event': 'ready',
                 'nodeId': 'owned', 'endpoint': '127.0.0.1:38381'}
        with (mock.patch.object(lsf_native.node_output, 'check_port'),
              mock.patch.object(lsf_native, 'command', return_value={'authenticated': True, 'activationReady': True}) as rpc,
              mock.patch.object(lsf_native, 'sample', return_value={'accepted': True}) as sample):
            for wrong in (None, dict(event, nodeId='neighbor'), dict(event, endpoint='127.0.0.1:38382')):
                code = ('raise SystemExit(1)' if not wrong else
                        f'import time; print({json.dumps(wrong)!r}, flush=True); time.sleep(10)')
                with self.subTest(wrong=wrong), self.assertRaises(DevError):
                    lsf_native.evaluate(self.root, self.store, [sys.executable, '-I', '-c', code], [])
                rpc.assert_not_called()
                sample.assert_not_called()
            code = f'import time; print({json.dumps(event)!r}, flush=True); time.sleep(10)'
            result = lsf_native.evaluate(self.root, self.store, [sys.executable, '-I', '-c', code], [])
            self.assertTrue(result['example']['accepted'])
            rpc.assert_called_once()

    def test_rootless_readiness_requires_a_live_run_lock(self):
        from tools.native_runtime import files
        from tools.native_runtime.common import InstallError

        with mock.patch.object(files, 'lock') as lock:
            with self.assertRaisesRegex(DevError, 'no-foreground-node-running'):
                lsf_native.require_foreground(self.store)
            lock.assert_called_once_with(self.store / 'run.lock', timeout=0, create=False)
            lock.side_effect = FileNotFoundError()
            with self.assertRaisesRegex(DevError, 'no-foreground-node-running'):
                lsf_native.require_foreground(self.store)
            lock.side_effect = InstallError('unsafe-installation-lock')
            with self.assertRaisesRegex(InstallError, 'unsafe-installation-lock'):
                lsf_native.require_foreground(self.store)
            lock.side_effect = InstallError('installation-busy')
            lsf_native.require_foreground(self.store)

    def test_native_plan_has_no_unrequested_service_and_distinct_purge(self):
        with mock.patch.object(sys, 'platform', 'linux'), mock.patch.object(os, 'geteuid', return_value=1401, create=True):
            command = lsf_native.parser()
            ephemeral = lsf_native.plan(command.parse_args(['plan']), self.store, VERSION)
            self.assertIsNone(ephemeral['systemd'])
            self.assertTrue(ephemeral['bind'].startswith('127.0.0.1:'))
            self.assertFalse((self.store / 'evaluation').exists())
            with self.assertRaisesRegex(DevError, 'rootless'):
                lsf_native.plan(command.parse_args(['evaluate', '--system']), self.store, VERSION)
            if os.name == 'posix':
                system = lsf_native.plan(command.parse_args(['plan', '--system']), self.store, VERSION)
                self.assertIn('/etc/systemd/system/lsf.service', system['changes'])
                self.assertEqual(system['profile'], lsf_native.EXTERNAL)

    def test_unknown_command_is_looked_up_only_and_exact_scope_survives(self):
        peer = {'endpoint': 'http://127.0.0.1:9', 'route': 'drafts', 'publication': 'pub', 'incarnation': 'v1'}
        args = SimpleNamespace(action='run', key='lost-reply', units=1, reject=False)
        failed = subprocess.CompletedProcess([], 1, b'', b'')
        observed = subprocess.CompletedProcess([], 0, b'committed command attempt\n', b'')
        def execute():
            return compact_client.execute(self.root, ['app'], peer, self.store, b'opaque\n', args)
        with mock.patch.object(compact_client.process, 'run', side_effect=[failed, observed]) as call:
            with self.assertRaises(DevError) as error:
                execute()
            self.assertTrue(error.exception.uncertain)
            with self.assertRaisesRegex(DevError, 'already-recorded'):
                execute()
            args.action, args.units = 'lookup', None
            self.assertEqual(execute()['attemptId'], 'attempt')
            self.assertEqual(call.call_args.args[0][-2:], ['--lookup', 'pub'])
            self.assertEqual(call.call_count, 2)
            peer['publication'] = 'another'
            with self.assertRaisesRegex(DevError, 'original-service'):
                execute()
        self.assertNotIn(b'opaque', b''.join(x.read_bytes() for x in self.store.rglob('*.json')))


if __name__ == '__main__':
    unittest.main()
