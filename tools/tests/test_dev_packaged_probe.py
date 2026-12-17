"""Qualification bootstrap rejects altered archives and bounds its own children."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

from tools.dev_packaged_bootstrap import extract
from tools.dev_packaged_process import Command, ProbeFailure, environment


class PackagedProbe(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='lsf-packaged-probe-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_home_volume_cannot_be_a_bind_a_shared_volume_or_an_overlay(self):
        from tools.dev_packaged_linux import home_filesystem
        from tools.dev_packaged_linux_host import home_volume
        home = {'Type': 'volume', 'Name': 'a' * 64, 'Destination': '/home', 'Driver': 'local', 'RW': True}
        inputs = {'Type': 'bind', 'Destination': '/qualification-inputs', 'RW': False}
        self.assertEqual(home_volume({'Mounts': [home, inputs]})['target'], '/home')
        for mounts in ([inputs], [dict(home, Type='bind')], [dict(home, Driver='remote')], [dict(home, RW=False)],
                       [dict(home, Name='reused')], [home, dict(home, Destination='/other')],
                       [home, dict(inputs, Destination='/home/lsfremote')]):
            with self.subTest(mounts=mounts), self.assertRaises(ProbeFailure):
                home_volume({'Mounts': mounts})
        ext4 = '48 21 8:1 /data /home rw,relatime - ext4 /dev/root rw'
        root = '21 20 0:8 / / rw - overlay overlay rw'
        self.assertEqual(home_filesystem(root + '\n' + ext4), 'ext4')
        for mounts in (root, ext4.replace('ext4', 'overlay'), ext4.replace('ext4', 'tmpfs'), ext4 + '\n' + ext4):
            with self.subTest(mounts=mounts), self.assertRaises(ProbeFailure):
                home_filesystem(mounts)

    def _plan(self, platform):
        from unittest.mock import patch
        from tools import check_dev_candidates
        from tools.tests.test_dev_release import APPROVED, candidate_run
        with patch.object(shutil, 'which', return_value=sys.executable), \
                patch('tools.dev_candidate.successful_run', side_effect=candidate_run), \
                patch('tools.dev_candidate.download', side_effect=AssertionError('unexpected payload')):
            return check_dev_candidates.inspect(APPROVED, platform, '10', '11')

    def test_schedule_preview_has_no_provisioning_authority_and_only_required_archives(self):
        from tools.dev_packaged_download import inputs, LANGUAGES
        from tools.dev_workflow.candidate_inputs import LANGUAGES as supported
        self.assertCountEqual(LANGUAGES, supported)
        expected = {
            'windows-recovery': {'windows', 'wsl', 'native', 'rust', 'c-transaction'},
            'windows': {'windows', 'wsl', 'native', *supported},
            'java-composition': {'linux', 'java', 'native'},
            'linux': {'linux', 'native', 'rust', 'clients', *(name + '-transaction' for name in supported)}}
        expected['all'] = set.union(*expected.values())
        for platform, required in expected.items():
            result = self._plan(platform)
            self.assertEqual(set(result['archives']), required)
            self.assertNotIn('independentPolicyApproved', result)
            self.assertEqual(result['uniqueArchiveBytes'], sum(v['size'] for v in result['archives'].values()))
            self.assertEqual(result['totalTransferBytes'], sum(result['bytesBySchedule'].values()))
            if platform in ('all', 'linux'):
                self.assertGreater(result['totalTransferBytes'], result['uniqueArchiveBytes'])
            with self.assertRaisesRegex(ProbeFailure, 'approval-required'):
                inputs(result, 'windows')

    def _approved(self, platform):
        from tools.tests.test_dev_candidate import SOURCE
        return {'independentPolicyApproved': True, 'consentProvisionAndInstall': True,
                'downloads': self._plan(platform), 'sourceCommit': SOURCE,
                'candidateRuns': {kind: {'id': number, 'sourceCommit': SOURCE}
                                  for kind, number in [('developer', 10), ('runtime', 11)]}}

    def test_candidate_schedule_rejects_mixed_selections_before_the_first_transfer(self):
        from tools.dev_packaged_download import inputs
        selection = self._approved('windows-recovery')
        self.assertEqual(set(inputs(selection, 'windows')), {'windows', 'native', 'wsl', 'rust', 'cTransaction'})
        for field in ('independentPolicyApproved', 'consentProvisionAndInstall'):
            with self.assertRaisesRegex(ProbeFailure, 'approval-required'):
                inputs({**selection, field: False}, 'windows')
        with self.assertRaisesRegex(ProbeFailure, 'different-candidate-schedule'):
            inputs(selection, 'linux-c')
        with self.assertRaisesRegex(ProbeFailure, 'candidate-download-source-mismatch'):
            inputs({**selection, 'sourceCommit': 'f' * 40}, 'windows')
        archives = selection['downloads']['archives']
        for field, value in [('name', archives['rust']['name']), ('run', '11')]:
            original = archives['c-transaction'][field]
            archives['c-transaction'][field] = value
            with self.assertRaises(ProbeFailure):
                inputs(selection, 'windows')
            archives['c-transaction'][field] = original

    def test_isolated_download_keeps_schedule_roles_verifiers_and_paths_separate(self):
        from unittest.mock import patch
        from tools import dev_packaged_download as transfer
        from tools.dev_packaged_process import digest, read_json, write_json
        cases = [('windows', 'win32', {'windows', 'wsl', 'native', 'cTransaction', *transfer.LANGUAGES}),
                 ('java-composition', 'linux', {'linux', 'java', 'native'})]
        for name in transfer.LANGUAGES:
            keys = {'linux', 'native', name + 'Transaction'}
            cases.append(('linux-' + name, 'linux', keys | {'rust', 'clients'} if name == 'c' else keys))
        for schedule, host, expected in cases:
            folder = self.root / schedule / 'packaged-support'
            folder.mkdir(parents=True)
            data = self._approved('java-composition' if schedule == 'java-composition' else 'all')
            pins = {}
            for key, name in [('windows', 'gh.exe'), ('linux', 'gh-linux'), ('roots', 'trusted_root.jsonl')]:
                (folder / name).write_bytes(key.encode())
                pins[key] = digest(folder / name)
            root_pin = pins.pop('roots')
            data['verificationInputs'] = {'verifierSha256': pins, 'trustedRootSha256': root_pin}
            write_json(folder / 'selection.json', data)
            with self.subTest(schedule=schedule), patch.object(sys, 'platform', host), \
                    patch.object(transfer.subprocess, 'run') as retrieve:
                transfer.stage(folder, schedule)
                result = read_json(folder / ('java-inputs.json' if schedule == 'java-composition' else 'inputs.json'))
                self.assertEqual(result['trust']['hostVerifierSha256'], pins['windows' if host == 'win32' else 'linux'])
                self.assertEqual(result['trust']['guestVerifierSha256'], pins['linux'])
                self.assertEqual(set(result['artifacts']), expected)
                self.assertEqual(retrieve.call_count, len(expected))
                for call in retrieve.call_args_list:
                    argv, = call.args
                    directory = Path(argv[-1])
                    self.assertIn(directory.name, expected)
                    self.assertEqual(result['artifacts'][directory.name], str(directory))
                    self.assertEqual(argv[3], '11' if directory.name == 'native' else '10')
                    self.assertEqual(call.kwargs, {'check': True, 'timeout': 300})
                if host == 'win32':
                    self.assertEqual(result['faultProbe'], str(folder / 'dev_node_fault_probe.py'))
                if schedule.startswith('linux-'):
                    self.assertEqual(result['transactionLanguage'], schedule[6:])

    def test_direct_process_cost_is_never_attributed_to_a_compiler_or_backend(self):
        process = Command([sys.executable, '-I', '-B', '-c', 'print(sum(range(100000)))'],
                          self.root, environment(self.root))
        try:
            self.assertEqual(process.finish(15), 0)
            observed = process.receipt()['windowsProcess']
            if os.name == 'nt':
                self.assertTrue(observed['available'])
                self.assertEqual(observed['scope'], 'windows-direct-process')
                self.assertGreaterEqual(observed['user100ns'] + observed['system100ns'], 0)
                self.assertEqual('peakWorkingSetBytes' in observed, 'memoryError' not in observed)
            else:
                self.assertIsNone(observed)
        finally:
            process.abort_controller()

    def test_transaction_observer_is_reproducible_bounded_and_separate_from_the_runtime(self):
        from tools import dev_packaged_transaction as transaction
        self.assertEqual(transaction.pack(Path(transaction.__file__).parent, self.root / 'one.zip'),
                         transaction.pack(Path(transaction.__file__).parent, self.root / 'two.zip'))
        with zipfile.ZipFile(self.root / 'one.zip') as archive:
            self.assertEqual(set(archive.namelist()), {name + '.py' for name in transaction.MODULES})
            self.assertNotIn('tools/dev_workflow/helper.py', archive.namelist())
            for name in archive.namelist():
                compile(archive.read(name), name, 'exec')
        compile(transaction.LAUNCH, 'packaged-transaction', 'exec')

    def test_packaged_observer_accepts_each_direct_compiler_and_only_the_selected_other_targets(self):
        from unittest.mock import patch
        from tools import dev_packaged_transaction as transaction
        from tools.dev_workflow.common import DevError
        archive = self.root / 'transaction.zip'
        transaction.pack(Path(transaction.__file__).parent, archive)
        with patch.object(sys, 'path', [str(archive), *sys.path]):
            import dev_packaged_transaction_guest as guest
            for language in transaction.SOURCES:
                self.assertEqual(guest.workspace_language(f'test-tx-{language}-direct'), language)
                for target in ('wsl', 'ssh', 'container'):
                    name = f'test-tx-{language}-{target}'
                    if language == 'c':
                        self.assertEqual(guest.workspace_language(name), language)
                    else:
                        with self.assertRaisesRegex(DevError, 'closed-disposable'):
                            guest.workspace_language(name)
            for name in ('test-tx-unknown-direct', 'test-tx-c-direct/..', 'test-tx-c', None):
                with self.assertRaisesRegex(DevError, 'closed-disposable'):
                    guest.workspace_language(name)

    def test_retained_command_preserves_expiry_and_ignores_only_live_countdown(self):
        from unittest.mock import patch
        from tools import dev_packaged_transaction as transaction
        from tools.dev_workflow.common import DevError
        archive = self.root / 'transaction.zip'
        transaction.pack(Path(transaction.__file__).parent, archive)
        with patch.object(sys, 'path', [str(archive), *sys.path]):
            import dev_packaged_transaction_guest as guest
            original = {'commandId': 'c', 'attemptId': 'a', 'commit': {'effectIds': ['effect']},
                        'retention': {'remainingRecoveryMillis': None, 'identityExpiresAtUnixMillis': '900',
                                      'payloadExpiresAtUnixMillis': '500', 'requiredRecordIds': ['r']},
                        'retainedResult': None}
            read = {**original, 'retainedResult': {'kind': 'success'}}
            for remaining in ('500', '249', '0'):
                current = {**read, 'retention': {**read['retention'], 'remainingRecoveryMillis': remaining}}
                guest.verify_original(original, current)
                self.assertEqual(current['retention']['remainingRecoveryMillis'], remaining)
                self.assertIsNone(original['retention']['remainingRecoveryMillis'])
            for remaining in (None, '01', '-1', 42, str(2**64)):
                with self.subTest(remaining=remaining), self.assertRaisesRegex(DevError, 'recovery-budget'):
                    guest.verify_original(original, {**read, 'retention': {'remainingRecoveryMillis': remaining}})
            for field, value in (('identityExpiresAtUnixMillis', '901'), ('payloadExpiresAtUnixMillis', '499'),
                                 ('requiredRecordIds', ['other'])):
                with self.subTest(field=field), self.assertRaisesRegex(DevError, 'identical-original'):
                    guest.verify_original(original, {**current, 'retention': {**current['retention'], field: value}})
            for field, value in (('commandId', 'changed'), ('attemptId', 'changed'), ('commit', {'effectIds': []}),
                                 ('retainedResult', {'kind': 'failure'})):
                with self.subTest(field=field), self.assertRaisesRegex(DevError, 'identical-original'):
                    guest.verify_original(original, {**current, field: value})

    def test_isolated_transaction_compilers_never_select_the_regular_profile(self):
        from types import SimpleNamespace
        from tools import dev_packaged_windows as windows, dev_packaged_transaction as transaction
        api = SimpleNamespace(root=self.root)
        trust = {key: key for key in ('trustedRoot', 'guestVerifier', 'guestVerifierSha256', 'runtimePolicy', 'developerPolicy')}
        self.assertEqual(set(transaction.SOURCES), set(windows.LANGUAGES))
        for language in windows.LANGUAGES:
            config = {'trust': trust, 'version': '1.0', 'artifacts': {'native': 'node', language + 'Transaction': language + '-tx'}}
            runtime, tools = windows.inputs(api, config, language, 19, transaction=True)
            selected = json.loads(tools.read_bytes())
            self.assertEqual(selected['language'], language)
            self.assertEqual(selected['hostAbi'], transaction.ABI)
            self.assertEqual(selected['bundleDirectory'], language + '-tx')
            self.assertEqual(json.loads(runtime.read_bytes())['profile'], 'local-experimental-v1')
        with self.assertRaises(ProbeFailure):
            windows.inputs(api, config, 'not-a-language', 1, transaction=True)

    def test_disposable_runtime_grants_follow_signed_transaction_imports(self):
        from unittest.mock import patch
        from tools import dev_packaged_transaction as transaction
        from tools.dev_workflow.common import DevError
        from tools.dev_workflow import transaction_profile
        archive = self.root / 'transaction.zip'
        transaction.pack(Path(transaction.__file__).parent, archive)
        with patch.object(sys, 'path', [str(archive), *sys.path]):
            import dev_packaged_transaction_operator as operator
            for language in transaction.SOURCES:
                node = {'providers': {'bindings': []}}
                required = operator.configure_runtime(node, language)
                profile = {'schemaVersion': 'latent.dev.transaction-profile.v1',
                           'idempotencyProfile': 'js-window-v1:' + 'b' * 64,
                           'policies': {'state': operator.DATA, 'staging': operator.STAGE, **required}}
                transaction_profile.policies({'hostAbi': transaction.ABI, 'language': language, 'transactionProfile': profile})
                self.assertEqual(node['engine']['javaGuest'], language == 'java')
                self.assertEqual(len(node['providers']['bindings']), len(required))
                providers = [{**node['providers'][name]['identity'], 'capability': operator.RUNTIME[name][0],
                              'profile': operator.RUNTIME[name][1], 'configurationEpoch': '1',
                              'configurationDigest': 'sha256:' + 'e' * 64} for name in required]
                documents = operator.runtime_documents(language, providers, 'selected-publication')
                self.assertEqual(len(documents), len(required) * 2)
                for kind, name, policy in documents:
                    if kind == 'policy':
                        rule, = policy['rules']
                        self.assertEqual(rule['publications'], ['selected-publication'])
                        self.assertEqual(rule['principals'], [{'kind': 'user', 'subject': operator.USER}])
                        self.assertEqual(rule['operations'], list(transaction_profile.OPERATIONS[
                            next(key for key, value in required.items() if value == name)]))
                with self.assertRaises(DevError):
                    operator.runtime_documents(language, providers + [{}], 'selected-publication')
                if providers:
                    providers[0]['tenant'] = 'another'
                    with self.assertRaises(DevError):
                        operator.runtime_documents(language, providers, 'selected-publication')

    def test_transaction_tool_input_requires_a_separate_authenticated_profile(self):
        from types import SimpleNamespace
        from tools import dev_packaged_windows as windows
        api = SimpleNamespace(root=self.root)
        trust = {key: key for key in ('trustedRoot', 'guestVerifier', 'guestVerifierSha256', 'runtimePolicy', 'developerPolicy')}
        config = {'trust': trust, 'version': '1.0', 'artifacts': {'native': 'node', 'c': 'standard', 'cTransaction': 'tx'}}
        ordinary = windows.inputs(api, config, 'c', 1)[1]
        # Linux and the devcontainer have no unrelated stateless C bundle.
        del config['artifacts']['c']
        selected = windows.inputs(api, config, 'c', 19, transaction=True)[1]
        self.assertNotEqual(ordinary, selected)
        self.assertEqual(json.loads(ordinary.read_bytes())['bundleDirectory'], 'standard')
        self.assertNotIn('hostAbi', json.loads(ordinary.read_bytes()))
        self.assertEqual(json.loads(selected.read_bytes())['bundleDirectory'], 'tx')
        self.assertEqual(json.loads(selected.read_bytes())['hostAbi'], 'lsf-host-abi-phase4-v1')

    def test_all_wsl_compilers_finish_before_retained_signature_and_each_signs_once(self):
        from unittest.mock import Mock, patch
        from tools import dev_packaged_windows as windows
        api = Mock(report={'languages': {}})
        api.call.return_value = {'admission': 'signed-fixture'}

        def build(api, config, language, index, helper_sha):
            api.call.assert_not_called()
            return {'workspace': language, 'tools': {'directory': 'tools-' + language}}

        with patch.object(windows, 'build_project', side_effect=build) as prepare:
            for index, item in enumerate(windows.signed_greetings(api, {}, 'helper')):
                self.assertEqual(prepare.call_count, 6)
                self.assertEqual(api.call.call_count, index + 1)
                self.assertEqual(item['workspace'], windows.LANGUAGES[index])
                api.call.assert_called_with('prepare-test', '--workspace', item['workspace'],
                    '--consent-test-fixtures', '--admission', 'signed-fixture', '--tool-root',
                    item['tools']['directory'], timeout=120)
                with self.assertRaisesRegex(ProbeFailure, 'already-configured'):
                    windows.configure_test(api, item, 'signed-fixture')
        self.assertEqual(api.call.call_count, 6)

    def test_watch_edits_match_all_six_template_sources_and_the_published_instructions(self):
        from tools import dev_packaged_transaction as transaction
        from tools.prepare_dev_packaged_probe import ROOT
        guide = (ROOT / 'docs/learn/create-a-stateful-capsule.mdx').read_text(encoding='utf-8')
        self.assertEqual(set(transaction.EDITS), {'c', 'dotnet', 'go', 'java', 'rust', 'typescript'})
        for language, (condition, extra) in transaction.EDITS.items():
            with self.subTest(language=language):
                path = transaction.SOURCES[language]
                source = (ROOT / 'examples/rust-capsules/transactional-aggregate/component.rs' if language == 'rust'
                          else ROOT / f'sdk/{language}-guest/templates/transactional-aggregate{Path(path).suffix}')
                original = source.read_bytes()
                updated, broken = transaction.edit(language, original)
                self.assertIn(f'`{path}` | `{condition}` | `{condition} \\|\\| {extra}`', guide)
                self.assertEqual(updated.replace(f'{condition} || {extra}'.encode(), condition.encode()), original)
                self.assertEqual(updated.count(f'{condition} || {extra}'.encode()), 1)
                self.assertNotEqual(broken, updated)
                for invalid in (b'', updated, original + original):
                    with self.assertRaisesRegex(ProbeFailure, 'specific-maintained-aggregate-source'):
                        transaction.edit(language, invalid)

    def test_watch_requires_a_corrected_build_and_the_original_deployment_after_restart(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from tools import dev_packaged_transaction as transaction
        workspace = 'test-tx-c-direct'
        code = self.root / 'app/src/main.c'
        code.parent.mkdir(parents=True)
        changed = {'event': 'built', 'publicationAttempted': False,
                   'build': {'artifacts': {'component': 'b'}, 'attempt': 'two'}}
        initial = {**changed, 'build': {'artifacts': {'component': 'a'}, 'attempt': 'one'}}
        failed = {'event': 'edit-failed', 'phase': 'build', 'uncertain': False,
                  'code': 'guest-build-failed-last-deployment-retained'}
        retained = {'retainedCount': '1', 'deploymentGeneration': '3', 'afterEdit': False}
        original = {**retained, 'afterEdit': True}
        saving = {'event': 'edit-failed', 'phase': 'source', 'code': 'source-changed-during-snapshot',
                  'uncertain': False}

        def run(restored, after):
            code.write_bytes(b'if (frame->reject)')
            item = {'workspace': workspace, 'language': 'c', 'project': str(self.root), 'build': initial['build'],
                    'retained': retained, 'active': {'node': 'first'}, 'installedOperator': True,
                    'originalOutcomes': {'rejected': 'first', 'committed': 'second'}}
            events = []
            remaining = iter([initial, saving, changed, saving, failed, saving, restored])
            def until(check, timeout, *, after=0):
                self.assertEqual(after, len(events))
                self.assertEqual(timeout, 1200)
                for value in remaining:
                    events.append(value)
                    if check(value):
                        return value
                self.fail('missed terminal watch result')
            api = Mock(running={workspace: SimpleNamespace(events=lambda: events, until=until)})
            api.start.return_value = item['active']
            api.down.return_value = {'cleanShutdown': True, 'dataRetained': True}
            with patch.object(transaction, 'guest', side_effect=[original, after]), \
                    patch.object(transaction, 'lookup_outcomes', return_value=item['originalOutcomes']) as lookup:
                transaction.watch(api, {}, item)
                lookup.assert_called_once_with(api, item)
            self.assertEqual(api.down.call_count, 2)
            self.assertEqual(item['afterEditRestart'], original)
            self.assertEqual(code.read_bytes(), b'if (frame->reject || frame->delta == 0)')
            self.assertEqual(item['correctedBuild'], 'two')
        run(changed, original)
        for restored in (initial, failed, {**changed, 'publicationAttempted': True}, {'event': 'deployed'},
                         {**saving, 'phase': 'build'}, {**saving, 'code': 'source-path-forbidden'},
                         {**saving, 'uncertain': True}):
            with self.assertRaisesRegex(ProbeFailure, 'corrected-build'):
                run(restored, original)
        with self.assertRaisesRegex(ProbeFailure, 'restart-must-preserve-original-deployment'):
            run(changed, {**original, 'deploymentGeneration': '4'})

    def test_public_export_runs_one_observer_per_file_and_checks_both_build_receipts(self):
        self.check_public_export('test-packaged-rust')

    def test_windows_aggregate_exports_only_the_selected_public_build(self):
        self.check_public_export('test-tx-c-wsl')

    def test_wsl_recovery_keeps_the_aggregate_result_when_a_later_workspace_fails(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from tools import dev_packaged_recovery_windows as recovery

        config = {'consentProvisionAndInstall': True, 'independentPolicyApproved': True,
                  'sourceCommit': 'c' * 40, 'artifacts': {'windows': 'windows', 'wsl': 'linux'}}
        output = self.root / 'recovery'
        api = Mock(state=self.root, running={}, call=Mock(return_value={}))
        transaction = {'workspace': 'test-tx-c-wsl', 'originalOutcomes': {'committed': {'commandId': 'one'}}}
        invoke = Mock(return_value=transaction)
        provisioned = Mock(side_effect=ProbeFailure('next-workspace-failed'))
        with patch.multiple(recovery, os=SimpleNamespace(name='nt'), platform=Mock(machine=lambda: 'AMD64',
                version=lambda: 'test'), make_private=lambda root: root.mkdir(mode=0o700),
                authenticate=Mock(return_value=({}, {})), extract=Mock(return_value='exe'),
                Frontend=Mock(return_value=api), acquire=Mock(side_effect=[{'bundle': 'frontend'}, {'bundle': 'image'}]),
                read_json=Mock(return_value={'helperSha256': 'helper'}), transactions=invoke, prepare=provisioned):
            with self.assertRaisesRegex(ProbeFailure, 'next-workspace-failed'):
                recovery.run(config, output)
        invoke.assert_called_once_with(api, config, 'helper', 'wsl', portable_bundle='frontend')
        provisioned.assert_called_once_with(api, config, 'rust', 11, 'helper', recovery_case='expiry')
        report = json.loads((output / 'observation.json').read_bytes())
        self.assertFalse(report['passed'])
        self.assertEqual(report['phase'], 'two-installed-workspaces')
        self.assertEqual(report['transactionApplication'], transaction)
        self.assertEqual(report['failure'], 'next-workspace-failed')
        self.assertEqual(report['cleanup'], 'failed-attempt-private-state-retained')
        self.assertEqual((report['limits']['commands'], report['limits']['reservedCleanupCommands']), (360, 24))

    def test_wsl_portable_control_refuses_the_profile_before_loading_any_guest(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from tools import dev_packaged_transaction as transaction
        from tools.dev_workflow import common, portable
        from tools.tests.test_dev_contracts import descriptor

        docs = descriptor()
        docs['hostAbi'] = common.TRANSACTION_HOST_ABI
        docs['artifacts']['transactionBinding'] = 'output/transaction-binding.json'
        with patch.object(portable.process, 'run') as start:
            with self.assertRaisesRegex(common.DevError, 'portable-transaction-profile-not-qualified'):
                portable.execute(self.root / 'not-launched', self.root, self.root, docs, [], host_identity={})
            start.assert_not_called()

        code = {'code': 'portable-transaction-profile-not-qualified', 'uncertain': False}
        api = SimpleNamespace(state=self.root, running={}, call=Mock(return_value=code))
        item = {'workspace': 'test-tx-c-wsl', 'project': self.root / 'project', 'language': 'c', 'target': 'wsl'}
        exported = {'directory': str(self.root / 'public')}
        with patch.object(transaction, 'export', return_value=exported) as export:
            value = transaction.portable_refusal(api, item, 'a' * 64)
            self.assertEqual(value['refusal'], code)
            export.assert_called_once_with(api, item)
            api.call.assert_called_once_with('test', '--workspace', 'test-portable-stateful',
                '--environment', 'portable', '--project', item['project'], '--artifacts', exported['directory'],
                '--portable-bundle', 'a' * 64, '--controlled-development', timeout=330,
                rejection={code['code']})
            (self.root / 'test-portable-stateful').mkdir()
            (self.root / 'test-portable-stateful' / 'backend.json').write_bytes(b'{}')
            with self.assertRaisesRegex(ProbeFailure, 'independent-portable'):
                transaction.portable_refusal(api, item, 'a' * 64)
            self.assertEqual(api.call.call_count, 1)

    def test_transaction_lookup_rejects_another_outcome_without_reissuing_a_command(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from tools import dev_packaged_transaction as transaction

        rejected = dict(clientKey='first', commandId='rejected', attemptId='one', receiptId=None,
                        disposition='COMMAND_OUTCOME_REJECTED', applicationStateCommitted=False, effectIds=[])
        effect = dict(effectId='4' * 64, dispatchAttempt=1)
        committed = dict(clientKey='second', commandId='accepted', attemptId='two', receiptId='final',
                         disposition='COMMAND_OUTCOME_COMMITTED', applicationStateCommitted=True, effectIds=[effect['effectId']])
        item = dict(workspace='test-tx-c-wsl', rejected={'transactionCommand': rejected}, observedEffect=effect,
                    discarded={'operation': 'second', 'commit': committed})
        refused = {'code': 'transaction-status-effect-not-in-original-commit'}
        def lookup(first, second, observed):
            api = SimpleNamespace(call=Mock(side_effect=[{'transactionCommand': first}, refused,
                                                       {'transactionCommand': second, 'effect': observed}]))
            value = transaction.lookup_outcomes(api, item)
            self.assertEqual([x.args[0] for x in api.call.call_args_list], ['status'] * 3)
            other = api.call.call_args_list[1]
            self.assertEqual(other.args[-3:], ('first', '--effect-id', effect['effectId']))
            self.assertEqual(other.kwargs['rejection'], {refused['code']})
            return value

        self.assertEqual(lookup(rejected, committed, effect)['wrongEffect'], refused['code'])
        for args in (({**rejected, 'applicationStateCommitted': True}, committed, effect),
                     (rejected, {**committed, 'receiptId': 'other'}, effect),
                     (rejected, committed, {**effect, 'dispatchAttempt': 2})):
            with self.assertRaises(ProbeFailure):
                lookup(*args)

    def check_public_export(self, name):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools import dev_packaged_guest as guest
        attempt = 'a' * 32
        workspace = self.root / '.lsf-dev' / name
        source = workspace / 'builds' / attempt / 'source'
        source.mkdir(parents=True)
        payloads = {'component': bytes(range(256)) * 20000, 'capsule': b'capsule', 'contracts': b'contracts'}
        descriptor = {'artifacts': {key: key for key in payloads}}
        for key, raw in payloads.items():
            (source / key).write_bytes(raw)
        build = {'attempt': attempt, 'artifacts': {key: guest.digest(source / key) for key in payloads}}
        for path, data in [('owner', {'id': name}), ('project', {'descriptor': descriptor}),
                           ('last-build', {'receipt': build})]:
            (workspace / (path + '.json')).write_text(json.dumps(data), encoding='utf-8')
        (self.root / 'latent.project.json').write_text(json.dumps(descriptor), encoding='utf-8')
        item = {'workspace': name, 'build': build, 'project': str(self.root)}
        api = SimpleNamespace(root=self.root, env=environment(self.root), report={'commands': []})

        def fixture_argv(api, item, command):
            # Give the standalone observer a fixture account and home on both test platforms.
            setup = ('import os,sys,types\nos.getuid=lambda:1234\n'
                     'sys.modules["pwd"]=types.SimpleNamespace(getpwuid=lambda uid:'
                     f'types.SimpleNamespace(pw_dir={str(self.root)!r}))\n')
            return [sys.executable, '-I', '-B', '-c', setup + command[4], *command[5:]]

        with patch.object(guest, 'guest_argv', side_effect=fixture_argv):
            result = guest.export(api, item)
            self.assertEqual(len(api.report['commands']), 3)
            for key, raw in payloads.items():
                self.assertEqual((Path(result['directory']) / key).read_bytes(), raw)
                self.assertEqual(result['files'][key]['size'], len(raw))
            with patch.dict(build['artifacts'], component='sha256:' + '0' * 64):
                with self.assertRaisesRegex(ProbeFailure, 'public-artifact-export-digest'):
                    guest.export(api, item, suffix='-revision-b')
            (source / 'component').write_bytes(b'changed')
            api.root = self.root / 'changed-build'
            api.root.mkdir()
            with self.assertRaisesRegex(ProbeFailure, 'owned-guest-public-observation-failed'):
                guest.export(api, item, suffix='-revision-b')
            self.assertEqual(api.report['commands'][-1]['stdoutBytes'], 0)

    def test_wsl_authoring_returns_only_known_edits_and_verified_objects(self):
        import io
        from tools.dev_packaged_dependencies import restore_edits
        from tools.dev_packaged_rust_graph import EDITS
        raw = b'private application dependency'
        key = hashlib.sha256(raw).hexdigest()
        name = f'dependency-inputs/objects/{key[:2]}/{key[2:]}'
        def restore(name):
            with zipfile.ZipFile(io.BytesIO(), 'w') as archive:
                for path in (*EDITS, name):
                    archive.writestr(path, raw)
                restore_edits(author, archive)

        author = self.root / 'author'
        for invalid in ('../outside', 'app/.env', 'app/sdk-lock.json', 'app/src/lib.rs',
                        name.replace(key[2:], '0' * 62)):
            with self.subTest(path=invalid), self.assertRaises(ProbeFailure):
                restore(invalid)
            self.assertFalse(author.exists())
        restore(name)
        self.assertEqual((author / name).read_bytes(), raw)

    def test_cargo_transfer_accounts_for_objects_edits_and_framing_separately(self):
        from tools import application_dependencies as capture
        from tools import application_dependency_store as store
        from tools import dev_packaged_rust_graph as graph
        from tools.dev_workflow import common
        self.assertEqual(graph.MAX_FILE, store.MAX_OBJECT)
        self.assertEqual(graph.MAX_EDIT_BYTES, common.MAX_SNAPSHOT)
        self.assertEqual(graph.MAX_OBJECT_BYTES, capture.MAX_CLOSURE_BYTES)
        self.assertEqual(graph.MAX_OBJECTS, capture.MAX_CLOSURE_FILES)
        self.assertGreater(graph.MAX_TRANSFER, graph.MAX_OBJECT_BYTES + graph.MAX_EDIT_BYTES)
        objects = [('object', graph.MAX_FILE)] * (graph.MAX_OBJECT_BYTES // graph.MAX_FILE)
        edits = [(graph.EDITS[0], graph.MAX_EDIT_BYTES)]
        graph.check_sizes(objects + edits)
        graph.check_sizes(('object', 1) for _ in range(graph.MAX_OBJECTS))
        with self.assertRaisesRegex(ValueError, 'object-limit'):
            graph.check_sizes(('object', 1) for _ in range(graph.MAX_OBJECTS + 1))
        with self.assertRaisesRegex(ValueError, 'object-limit'):
            graph.check_sizes(objects + [('object', 1)])
        with self.assertRaisesRegex(ValueError, 'edit-size-limit'):
            graph.check_sizes(edits + [(graph.EDITS[1], 1)])
        with self.assertRaisesRegex(ValueError, 'file-size-limit'):
            graph.check_sizes([('object', graph.MAX_FILE + 1)])

    def test_cargo_transfer_streams_large_vendor_objects_and_enforces_its_limit(self):
        from unittest.mock import patch
        from tools import dev_packaged_rust_graph as graph
        from tools.dev_packaged_dependencies import CargoTransfer, restore_edits
        raw = b'abcd' * (1024**2 + 1)
        key = hashlib.sha256(raw).hexdigest()
        name = f'dependency-inputs/objects/{key[:2]}/{key[2:]}'
        for path in (*graph.EDITS, name):
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw if path == name else b'fixture')
        script = ('import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);'
                  'import dev_packaged_rust_graph as graph;graph.send(Path.cwd(),sys.stdout.buffer)')
        argv = [sys.executable, '-I', '-B', '-c', script, Path(graph.__file__).parent]
        for limit in (graph.MAX_TRANSFER, 4096):
            with tempfile.TemporaryFile() as output, patch.object(graph, 'MAX_TRANSFER', limit):
                command = CargoTransfer(argv, self.root, environment(self.root), destination=output)
                try:
                    if limit == 4096:
                        with self.assertRaisesRegex(ProbeFailure, 'conductor-output-limit'):
                            command.finish(15)
                        continue
                    self.assertEqual(command.finish(15), 0)
                    self.assertEqual(command.raw(), b'')
                    self.assertGreater(command.receipt()['stdoutBytes'], len(raw))
                    with zipfile.ZipFile(output) as archive:
                        restore_edits(self.root / 'copy', archive)
                    self.assertEqual((self.root / 'copy' / name).read_bytes(), raw)
                finally:
                    command.abort_controller()

    def test_installed_copy_keeps_both_checks_inside_the_host_command_ceiling(self):
        from unittest.mock import Mock, patch
        from tools import dev_packaged_dependencies as offline
        for windows in (True, False):
            root = self.root / str(windows)
            project = root / 'author'
            project.mkdir(parents=True)
            api = Mock(root=root)
            receipt = dict(copied=False, trustRequired=True, artifactCount=135, snapshot='snap',
                           recipeIdentity='recipe', capture=dict(objectsIdentity='objects', objectBytes=100774143))
            api.call.side_effect = [dict(receipt, copied=True), receipt]
            with patch.object(offline, 'digest', return_value='digest'):
                copied, result = offline.transfer(api, project, 'digest', windows=windows)
            copy, verify = api.call.call_args_list
            self.assertEqual(copy.args[-2:], ('--copy-to', copied))
            self.assertEqual(verify.args, ('dependencies', '--project', copied, '--expect-lock', 'digest'))
            self.assertEqual([copy.kwargs['timeout'], verify.kwargs['timeout']],
                             [1800, 900] if windows else [300, 300])
            self.assertEqual(result['artifacts'], 135)
            self.assertFalse(project.exists())

    def test_wsl_relocated_build_must_match_review_before_start_or_deploy(self):
        from unittest.mock import Mock, patch
        from tools.dev_packaged_dependencies import run_wsl
        api = Mock()
        record = {'recipe': 'reviewed', 'snapshot': 'copy'}
        item = {'workspace': 'test-packaged-rust-newcomer',
                'build': {'recipe': 'template', 'artifacts': {'component': 'hello'}}}
        build = {'recipe': 'reviewed', 'source': 'copy', 'artifacts': {'component': 'outside'}}
        responses = [{'code': 'workspace-recipe-trust-required'}, {'trustedRecipe': 'reviewed'}]
        for changed in ({'recipe': 'old'}, {'source': 'different'}):
            api.call.side_effect = [*responses, {**build, **changed}]
            with self.assertRaisesRegex(ProbeFailure, 'outside-project-build-drift'):
                run_wsl(api, item, self.root, record)
            api.start.assert_not_called()
        selected = {'componentDigest': 'outside'}
        api.call.side_effect = [*responses, build, selected, {'passed': True, 'results': [
            {'status': 'passed', 'category': value} for value in ('success', 'success', 'declared-error')]}]
        with patch('tools.dev_packaged_newcomer.greeting') as greet:
            run_wsl(api, item, self.root, record)
            greet.assert_called_once_with(api, {'workspace': item['workspace'], 'project': str(self.root)},
                                          'From local crates, Ada!', selected)
        api.down.assert_called_once_with(item['workspace'])
        self.assertTrue(item['outsideProject']['passed'])

    def test_disconnected_authoring_checks_publisher_and_stale_review_before_reporting(self):
        from unittest.mock import Mock, patch
        from tools import dev_packaged_dependencies as offline
        api = Mock(root=self.root)
        api.call.return_value = {'code': 'dependency-lock-identity-mismatch'}
        project = self.root / 'author'
        selected = {'publisherAuthenticated': False, 'directory': str(self.root / 'installed')}
        copied = self.root / 'offline'
        lock = 'sha256:' + '0' * 64
        with patch.object(offline, 'author_and_transfer', return_value=(copied, {'lock': lock})) as transfer:
            with self.assertRaisesRegex(ProbeFailure, 'publisher-required'):
                offline.prepare(api, project, selected)
            transfer.assert_not_called()
            selected['publisherAuthenticated'] = True
            result = offline.prepare(api, project, selected)
            self.assertEqual(result['build'], 'not-run-in-disconnected-container')
            self.assertEqual(result['wrongLock'], 'dependency-lock-identity-mismatch')
            api.call.assert_called_once_with('dependencies', '--project', copied, '--expect-lock', lock[:-1] + '1',
                '--copy-to', self.root / 'unreviewed-copy', rejection={'dependency-lock-identity-mismatch'}, timeout=300)
            (self.root / 'unreviewed-copy').mkdir()
            with self.assertRaisesRegex(ProbeFailure, 'stale-review-created-output'):
                offline.prepare(api, project, selected)

    def bundle(self, names, *, symlink=False, changed=False):
        entries = []
        with zipfile.ZipFile(self.root / 'input.zip', 'w') as archive:
            for index, name in enumerate(names):
                raw = ('harmless fixture ' + str(index)).encode()
                member = zipfile.ZipInfo(name)
                member.create_system = 3
                member.external_attr = (0o120777 if symlink else 0o100600) << 16
                archive.writestr(member, raw)
                entries.append({'path': name, 'size': len(raw), 'executable': name == 'bin/latent-dev.exe',
                    'sha256': 'sha256:' + ('0' * 64 if changed else hashlib.sha256(raw).hexdigest())})
        return {'archive': {'name': 'input.zip'}, 'files': entries}

    def test_exact_inventory_extracts_without_executing_any_member(self):
        manifest = self.bundle(['bin/latent-dev.exe', 'licenses/terms.txt'])
        selected = extract(self.root, manifest, self.root / 'installed')
        self.assertEqual(selected.read_bytes(), b'harmless fixture 0')

    def test_connect_negotiates_without_requiring_an_installed_workspace(self):
        from types import SimpleNamespace
        from tools.java_http_composition import packaged

        frontend = self.root / 'frontend'
        (frontend / 'bin').mkdir(parents=True)
        (frontend / 'helper.pyz').write_bytes(b'owned test helper identity')
        calls = []
        api = SimpleNamespace(root=self.root, call=lambda *args: calls.append(args))
        packaged._connect(api, SimpleNamespace(binary=frontend / 'bin' / 'latent-dev'), 'test-real-workspace')
        self.assertEqual(calls, [('connect', '--workspace', 'test-real-workspace', '--backend-config',
                                 self.root / 'test-real-workspace-backend.json')])
        self.assertFalse((self.root / '.lsf-dev').exists())
        config = json.loads((self.root / 'test-real-workspace-backend.json').read_bytes())
        self.assertEqual(config['helperSha256'], 'sha256:' + hashlib.sha256(
            b'owned test helper identity').hexdigest())

    def test_installed_workspace_requires_the_real_private_owner_record(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.dev_workflow import paths, state
        from tools.dev_workflow.common import DevError
        from tools.java_http_composition import packaged

        pwd = SimpleNamespace(getpwuid=lambda _uid: SimpleNamespace(pw_dir=str(self.root)))
        # Keep the real POSIX file owner for the unchanged private-root check;
        # Windows only needs a bounded UID for the mocked pwd discovery port.
        uid = os.geteuid() if os.name == 'posix' else 23001
        with patch.dict(sys.modules, pwd=pwd), patch.object(os, 'geteuid', return_value=uid, create=True):
            with self.assertRaises((DevError, FileNotFoundError)):
                packaged._installed_workspace('test-real-workspace')
            base = self.root / '.lsf-dev'
            paths.new_directory(base)
            original = state.workspace(base, 'test-real-workspace', create=True)
            self.assertEqual(packaged._installed_workspace('test-real-workspace'), original)
            state.atomic(original, 'owner.json', {'schemaVersion': 'latent.dev.owner.v1', 'id': 'other-workspace'})
            with self.assertRaisesRegex(DevError, '^workspace-owner-mismatch$'):
                packaged._installed_workspace('test-real-workspace')

    def test_generation_uses_original_inventoried_tools_and_rejects_changed_bytes(self):
        from tools.dev_workflow import common
        from tools.java_http_composition import packaged

        files, tools = [], []
        for name in ('wasm-tools', 'wit-bindgen'):
            raw = ('original ' + name).encode()
            path = 'sdk/bin/' + name
            selected = self.root / path
            selected.parent.mkdir(parents=True, exist_ok=True)
            selected.write_bytes(raw)
            files.append({'path': path, 'size': len(raw), 'sha256': common.digest(raw)})
            tools.append({'name': name, 'path': path, 'sha256': common.digest(raw), 'version': '1'})
        inventory = {'schemaVersion': 'latent.dev.guest-tools.v1', 'language': 'java', 'ownerIssue': 548,
            'sourceCommit': 'a' * 40, 'hostAbi': common.HOST_ABI, 'host': 'linux-x86_64', 'files': files}
        inventory['identity'] = common.digest(common.encode(inventory))
        raw = common.encode(inventory)
        (self.root / 'guest-tools.json').write_bytes(raw)
        descriptor = {'language': 'java', 'hostAbi': common.HOST_ABI,
            'template': {'ownerIssue': 548, 'revision': 'a' * 40},
            'build': {'inventory': {'path': 'guest-tools.json', 'sha256': common.digest(raw)}, 'tools': tools}}
        actual, observation = packaged._generation_tools(self.root, descriptor)
        self.assertEqual(actual, {name: self.root / 'sdk/bin' / name for name in ('wasm-tools', 'wit-bindgen')})
        self.assertEqual(observation['inventory'], inventory['identity'])
        (self.root / 'sdk/bin/wasm-tools').write_bytes(b'changed executable')
        with self.assertRaisesRegex(common.DevError, 'guest-tool-companion-modified'):
            packaged._generation_tools(self.root, descriptor)

    def test_composition_frontend_hashes_the_actual_operator_string_path(self):
        from types import SimpleNamespace
        import time
        from tools.composition_probe.frontend import Frontend
        from tools.phase2_operator_process import Client

        frontend = self.root / 'frontend'
        frontend.write_bytes(b'original frontend executable')
        operator = self.root / 'operator'
        operator.write_bytes(b'original operator executable')
        cancellation = SimpleNamespace(check=lambda: None)
        client = Client(operator, self.root, cancellation, time.monotonic() + 10)
        self.assertIsInstance(client.executable, str)
        observed = Frontend(frontend, 'sha256:' + hashlib.sha256(frontend.read_bytes()).hexdigest(), self.root, client)
        self.assertEqual(observed.operator_digest, 'sha256:' + hashlib.sha256(operator.read_bytes()).hexdigest())
        client.executable = str(self.root / 'missing-operator')
        with self.assertRaisesRegex(RuntimeError, '^identity-file$'):
            Frontend(frontend, observed.expected, self.root, client)

    def test_original_compiler_log_retention_keeps_finite_owner_and_count_bounds(self):
        from tools.dev_workflow.common import DevError
        from tools.java_http_composition import packaged

        workspace = self.root / 'test-original-workspace'
        logs = workspace / 'builds/actual-attempt/source/output/compiler-logs'
        logs.mkdir(parents=True)
        for index in range(128):
            (logs / f'{index:03d}.log').write_bytes(b'original bounded log')
        retained = packaged._compiler_logs({'test-original-workspace': workspace}, self.root / 'original-observation')
        self.assertEqual(len(retained), 128)
        (logs / '129.log').write_bytes(b'original log beyond the configured count')
        with self.assertRaisesRegex(DevError, '^packaged-java-original-compiler-log-bound$'):
            packaged._compiler_logs({'test-original-workspace': workspace}, self.root / 'failed-observation')
        self.assertEqual(len(list(logs.iterdir())), 129)

    def test_four_compiler_log_streams_keep_original_command_metadata_in_the_build_receipts(self):
        from tools.java_http_composition import packaged

        workspace = self.root / 'test-original-workspace'
        original = {}
        for attempt in range(4):
            source = workspace / 'builds' / f'actual-attempt-{attempt}' / 'source'
            cache = source / 'build-cache'
            logs = source / 'output/compiler-logs'
            cache.mkdir(parents=True)
            logs.mkdir(parents=True)
            for name in ('compiler-stdout.log', 'compiler-stderr.log'):
                (cache / name).write_bytes(b'original captured build stream')
            commands = []
            for index in range(22):
                (logs / f'{index:03d}.log').write_bytes(b'original raw compiler stream')
                path = logs / f'{index:03d}.command.json'
                row = {'stage': index, 'exitCode': 0}
                path.write_bytes(json.dumps(row).encode())
                commands.append(row)
                original[path] = path.read_bytes()
            complete = source / 'output/BUILD-COMPLETE.json'
            complete.write_bytes(json.dumps({'formatVersion': 1, 'commands': commands}).encode())
            original[complete] = complete.read_bytes()
        retained = packaged._compiler_logs({'test-original-workspace': workspace}, self.root / 'observation')
        self.assertEqual(len(retained), 96)
        self.assertTrue(all(row['path'].endswith('.log') for row in retained))
        self.assertEqual(len(original), 92)
        self.assertTrue(all(path.read_bytes() == raw for path, raw in original.items()))

    @unittest.skipUnless(os.name == 'nt', 'actual Windows DACL required')
    def test_conductor_protects_only_its_new_windows_directory(self):
        from tools.dev_packaged_windows import make_private
        from tools.dev_workflow.paths import private_root
        sibling = self.root / 'other-owner-data'
        sibling.write_bytes(b'untouched')
        selected = self.root / 'private'
        make_private(selected)
        private_root(selected)
        self.assertEqual(sibling.read_bytes(), b'untouched')

    def test_traversal_device_and_unicode_aliases_reject_before_creation(self):
        for names in (['../escape'], ['bin/NUL.txt'], ['bin/COM0'], ['bin/odd:stream'],
                      ['bin/caf\u00e9', 'bin/cafe\u0301'], ['bin/A', 'bin/a'], ['bin/a\nfile']):
            with self.subTest(names=names):
                manifest = self.bundle(['bin/latent-dev.exe', *names])
                with self.assertRaises(ProbeFailure):
                    extract(self.root, manifest, self.root / 'installed')
                self.assertFalse((self.root / 'installed').exists())

    def test_symlink_rejects_before_creation(self):
        with self.assertRaisesRegex(ProbeFailure, 'frontend-member-identity'):
            extract(self.root, self.bundle(['bin/latent-dev.exe'], symlink=True), self.root / 'installed')
        self.assertFalse((self.root / 'installed').exists())

    def test_changed_bytes_never_return_an_executable(self):
        with self.assertRaisesRegex(ProbeFailure, 'frontend-expanded-member-digest'):
            extract(self.root, self.bundle(['bin/latent-dev.exe'], changed=True), self.root / 'installed')

    def test_linux_target_requires_its_own_entrypoint(self):
        manifest = self.bundle(['bin/latent-dev.exe'])
        manifest['target'] = 'linux-x86_64'
        with self.assertRaisesRegex(ProbeFailure, 'frontend-expanded-byte-bound'):
            extract(self.root, manifest, self.root / 'installed')
        self.assertFalse((self.root / 'installed').exists())

    @unittest.skipUnless(os.name == 'posix', 'actual executable modes required')
    def test_linux_exact_entrypoint_is_executable_and_private(self):
        manifest = self.bundle(['bin/latent-dev', 'helper.pyz'])
        manifest['target'] = 'linux-x86_64'
        manifest['files'][0]['executable'] = True
        selected = extract(self.root, manifest, self.root / 'installed')
        self.assertEqual(selected.stat().st_mode & 0o777, 0o700)
        self.assertEqual((selected.parent.parent / 'helper.pyz').stat().st_mode & 0o777, 0o600)

    def test_output_flood_is_bounded_and_owned_child_is_reaped(self):
        child = Command([sys.executable, '-I', '-B', '-c',
            'import sys,time;sys.stdout.buffer.write(b"x"*5000000);sys.stdout.flush();time.sleep(10)'],
            self.root, environment(self.root))
        try:
            with self.assertRaisesRegex(ProbeFailure, 'conductor-output-limit'):
                child.finish(5)
        finally:
            child.abort_controller()
        self.assertLessEqual(len(child.raw()), 4194304)
        self.assertIsNotNone(child.child.returncode)
        self.assertFalse(any(thread.is_alive() for thread in child.threads))
        self.assertTrue(child.child.stdout.closed and child.child.stderr.closed)

    def test_deadline_does_not_replay_the_command(self):
        script = 'from pathlib import Path;import time;p=Path("effects");p.write_text("once");time.sleep(10)'
        child = Command([sys.executable, '-I', '-B', '-c', script], self.root, environment(self.root))
        try:
            with self.assertRaisesRegex(ProbeFailure, 'conductor-command-deadline'):
                child.finish(1)
        finally:
            child.abort_controller()
        self.assertEqual((self.root / 'effects').read_text(), 'once')
        self.assertIsNotNone(child.child.returncode)

    def test_bounded_binary_stdin_reaches_only_the_owned_child(self):
        payload = b'private-test-input\x00' * 1024
        child = Command([sys.executable, '-I', '-B', '-c',
            'import hashlib,sys;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())'],
            self.root, environment(self.root), input_bytes=payload)
        try:
            self.assertEqual(child.finish(5), 0)
            self.assertEqual(child.raw().strip().decode(), hashlib.sha256(payload).hexdigest())
            self.assertNotIn('private-test-input', str(child.receipt()))
        finally:
            child.abort_controller()
        with self.assertRaisesRegex(ProbeFailure, 'conductor-input-byte-limit'):
            Command([sys.executable, '-c', 'raise AssertionError("never starts")'],
                    self.root, environment(self.root), input_bytes=b'x' * (2 * 1024 * 1024 + 1))

    def test_required_unsupported_report_remains_a_non_success(self):
        from tools.dev_packaged_windows import Frontend
        report = {'commands': []}
        frontend = Frontend(Path(sys.executable), self.root, report)
        response = {'schemaVersion': 'latent.dev.result.v1', 'code': 'required-tests-failed',
                    'result': {'passed': False, 'cleanup': 'no-native-host-started'}}
        def command(exit_code):
            return Command([sys.executable, '-I', '-B', '-c',
                'import sys;print(' + repr(json.dumps(response)) + ');sys.exit(' + str(exit_code) + ')'],
                self.root, environment(self.root))
        frontend.command = lambda *_: command(3)
        with self.assertRaisesRegex(ProbeFailure, 'frontend-command-failed-test'):
            frontend.call('test')
        self.assertFalse(frontend.call('test', expected_test_failure=True)['passed'])
        frontend.command = lambda *_: command(0)
        with self.assertRaisesRegex(ProbeFailure, 'expected-required-test-failure-missing'):
            frontend.call('test', expected_test_failure=True)
        self.assertEqual(len(report['commands']), 3)

    def test_native_comparison_requires_all_three_exported_artifacts(self):
        from tools.dev_packaged_failures import require_same_artifacts
        shared = {key: 'sha256:' + hashlib.sha256(key.encode()).hexdigest()
                  for key in ('component', 'capsule', 'contracts')}
        node = {'os': 'linux', 'artifacts': {**shared, 'deployment': 'node-only',
                                           'evidence': 'node-only', 'packageSource': 'node-only'}}
        portable = {'productionNode': False, 'artifacts': shared}
        require_same_artifacts(node, portable)
        for key in shared:
            with self.subTest(changed=key), self.assertRaisesRegex(ProbeFailure, 'same-byte-real-node-native-comparison'):
                require_same_artifacts(node, {**portable, 'artifacts': {**shared, key: 'sha256:' + '0' * 64}})
            with self.subTest(missing=key), self.assertRaisesRegex(ProbeFailure, 'same-byte-real-node-native-comparison'):
                require_same_artifacts(node, {**portable, 'artifacts': {k: v for k, v in shared.items() if k != key}})
        with self.assertRaises(ProbeFailure):
            require_same_artifacts(node, {**portable, 'productionNode': True})
        with self.assertRaises(ProbeFailure):
            require_same_artifacts({**node, 'os': 'windows'}, portable)
        with self.assertRaises(ProbeFailure):
            require_same_artifacts(node, {**portable, 'artifacts': {**shared, 'unexpected': 'not-exported'}})

    def test_uncertain_recovery_is_preserved_and_never_accepted_as_success(self):
        from tools.dev_packaged_windows import Frontend
        report = {'commands': []}
        frontend = Frontend(Path(sys.executable), self.root, report)
        code = 'original-operation-unknown-or-expired-no-replay'
        response = {'schemaVersion': 'latent.dev.result.v1', 'code': code, 'uncertain': True}
        def selected(value, status):
            frontend.command = lambda *_: Command([sys.executable, '-I', '-B', '-c',
                'import sys;print(' + repr(json.dumps(value)) + ');sys.exit(' + str(status) + ')'],
                self.root, environment(self.root))
        selected(response, 5)
        with self.assertRaisesRegex(ProbeFailure, 'frontend-command-failed-recover'):
            frontend.call('recover')
        self.assertEqual(frontend.call('recover', expected_uncertain={code}), response)
        for value, status in ((response, 0), ({**response, 'uncertain': False}, 5),
                              ({**response, 'code': 'unrelated-transport-error'}, 5)):
            selected(value, status)
            with self.assertRaisesRegex(ProbeFailure, 'expected-uncertain-outcome-missing'):
                frontend.call('recover', expected_uncertain={code})
        self.assertEqual(len(report['commands']), 5)

    def test_second_recovery_accepts_status_metadata_without_replaying(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.dev_packaged_recovery import recover
        pending = {'id': 'original-operation', 'kind': 'release'}
        journal = {'pending': None, 'history': [pending]}
        result = {'outcomeKnown': True, 'category': 'success', 'data': {'receipt': {'operationId': pending['id']}}}
        responses = iter(({'code': 'recover-original-operation-before-new-mutation'}, result,
                          {'state': 'no-pending-operation', 'workflow': {'pending': None}}))
        calls = []
        def call(*args, **kwargs):
            calls.append((args, kwargs))
            return next(responses)
        with patch('tools.dev_packaged_recovery.observe', side_effect=[{'pending': pending}, journal, journal]):
            observed = recover(SimpleNamespace(call=call), {'workspace': 'test-packaged-rust'}, {'pending': pending})
        self.assertFalse(observed['effectReplay'])
        self.assertEqual([args[0] for args, _ in calls], ['deploy', 'recover', 'recover'])
        self.assertIn('expected_uncertain', calls[0][1])
        with patch('tools.dev_packaged_recovery.observe', side_effect=[{'pending': pending}, journal,
                   {'pending': None, 'history': [pending, pending]}]):
            responses = iter(({}, result, {'state': 'no-pending-operation'}))
            with self.assertRaisesRegex(ProbeFailure, 'second-recovery-replayed-or-changed-journal'):
                recover(SimpleNamespace(call=call), {'workspace': 'test-packaged-rust'}, {'pending': pending})

    def test_staged_conductors_load_without_source_checkout_imports(self):
        from tools.prepare_dev_packaged_probe import CONDUCTORS, ROOT
        for name in CONDUCTORS:
            shutil.copyfile(ROOT / 'tools' / (name + '.py'), self.root / (name + '.py'))
        names = [name for name in CONDUCTORS if name.startswith('dev_packaged_')]
        if os.name == 'nt':
            # These two OS provisioners require Unix account APIs and only run
            # inside Linux containers. The Unix contract lane imports them too.
            names = [name for name in names if name not in {'dev_packaged_linux_entry', 'dev_packaged_container_peer'}]
        script = ('import importlib,sys;sys.path.insert(0,' + repr(str(self.root)) + ');'
            '[importlib.import_module(name) for name in ' + repr(names) + '];'
            'from dev_packaged_guest import OBSERVER;compile(OBSERVER,"observer","exec");'
            'assert "tools" not in sys.modules;print("standalone-conductor-imports-passed")')
        child = Command([sys.executable, '-I', '-B', '-c', script], self.root, environment(self.root))
        try:
            self.assertEqual(child.finish(10), 0, bytes(child.outputs[1]).decode(errors='replace')[:2000])
            self.assertEqual(child.raw().strip(), b'standalone-conductor-imports-passed')
        finally:
            child.abort_controller()

    def test_ssh_observer_selects_only_the_two_explicit_unprivileged_accounts(self):
        from types import SimpleNamespace
        from tools.dev_packaged_guest import guest_argv
        workspace = self.root / 'test-packaged-rust'
        workspace.mkdir()
        config = {'kind': 'ssh', 'host': '127.0.0.1', 'port': 2222, 'ssh': '/usr/bin/ssh',
                  'knownHosts': '/private/known_hosts', 'identityFile': '/private/identity'}
        for user in ('lsfremote', 'lsfqa', 'root', 'unrelated'):
            (workspace / 'backend.json').write_text(json.dumps({**config, 'user': user}))
            item = {'workspace': workspace.name, 'user': user}
            if user in {'root', 'unrelated'}:
                with self.assertRaisesRegex(ProbeFailure, 'owned-loopback-ssh-observer-target'):
                    guest_argv(SimpleNamespace(state=self.root), item, ['/usr/bin/id'])
            else:
                command = guest_argv(SimpleNamespace(state=self.root), item, ['/usr/bin/id'])
                self.assertIn(user + '@127.0.0.1', command)
                self.assertIn('StrictHostKeyChecking=yes', command)
                self.assertIn('IdentitiesOnly=yes', command)

        for field in ('identityFile', 'knownHosts'):
            for invalid in ('relative', 'C:/keys/id', '/keys/../id', '/keys/%h', '/keys/id\\key', '/keys/id\x7f'):
                with self.subTest(field=field, path=invalid):
                    row = {**config, 'user': 'lsfqa', field: invalid}
                    (workspace / 'backend.json').write_text(json.dumps(row))
                    with self.assertRaisesRegex(ProbeFailure, 'literal-ssh-observer-path'):
                        guest_argv(SimpleNamespace(state=self.root),
                                   {'workspace': workspace.name, 'user': 'lsfqa'}, ['/usr/bin/id'])

    def test_modified_watch_probe_cannot_start_a_guest_command(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.dev_packaged_watch_observer import Observer, SOURCES
        from tools.dev_packaged_process import digest
        workspace = self.root / 'test-packaged-rust-watch'
        workspace.mkdir()
        helper_sha = 'sha256:' + '1' * 64
        (workspace / 'backend.json').write_text(json.dumps({'kind': 'linux', 'helperSha256': helper_sha}))
        pins = {}
        for name in SOURCES:
            path = self.root / name
            path.write_bytes(b'raise AssertionError("must never execute")\n')
            pins[name] = digest(path)
        config = {'faultProbe': str(self.root / 'dev_node_fault_probe.py'), 'watchProbeSha256': pins}
        item = {'workspace': workspace.name, 'profile': {'admission': 'trusted-local'}, 'helperSha256': helper_sha}
        api = SimpleNamespace(state=self.root)
        Observer(api, config, item)
        for name in SOURCES:
            path = self.root / name
            original = path.read_bytes()
            path.write_bytes(original + b'# altered after selection\n')
            try:
                with self.subTest(source=name), patch('tools.dev_packaged_watch_observer.Command') as spawn:
                    with self.assertRaisesRegex(ProbeFailure, 'separate-reviewed-watch-conductor-required'):
                        Observer(api, config, item).start('retention')
                    spawn.assert_not_called()
            finally:
                path.write_bytes(original)

    def test_modified_recovery_probe_cannot_start_a_guest_command(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.dev_packaged_authority import call
        from tools.dev_packaged_process import digest
        workspace = self.root / 'test-packaged-rust-expiry'
        workspace.mkdir()
        helper_sha = 'sha256:' + '1' * 64
        distribution = 'LSF-Dev-' + '2' * 16
        (workspace / 'backend.json').write_text(json.dumps({'kind': 'wsl2', 'helperSha256': helper_sha,
                                                           'distribution': distribution}))
        source = self.root / 'dev_packaged_recovery_guest.py'
        source.write_bytes(b'raise AssertionError("must never execute")\n')
        config = {'faultProbe': str(self.root / 'dev_node_fault_probe.py'), 'recoveryProbeSha256': digest(source)}
        api = SimpleNamespace(state=self.root, report={'commands': [], 'provision': {'distribution': distribution}})
        item = {'workspace': workspace.name, 'helperSha256': helper_sha}
        source.write_bytes(source.read_bytes() + b'# changed after approval\n')
        with patch('tools.dev_packaged_authority.Command') as spawn:
            with self.assertRaisesRegex(ProbeFailure, 'separate-reviewed-recovery-conductor-required'):
                call(api, config, item, 'configure-expiry')
            spawn.assert_not_called()

    @unittest.skipUnless(sys.platform == 'linux', 'actual unprivileged Linux helper authentication required')
    def test_watch_guest_rejects_changed_installed_helper_before_import(self):
        from tools.prepare_dev_packaged_probe import ROOT
        helper = self.root / 'helper.pyz'
        marker = self.root / 'unexpected-import'
        with zipfile.ZipFile(helper, 'w') as archive:
            archive.writestr('tools/__init__.py', 'from pathlib import Path;Path(' + repr(str(marker)) + ').touch()')
        helper.chmod(0o600)
        child = Command([sys.executable, '-I', '-B', ROOT / 'tools/dev_packaged_watch_guest.py',
            '--helper', helper, '--helper-sha256', 'sha256:' + '0' * 64,
            '--workspace', 'test-packaged-rust-watch', '--mode', 'retention'],
            self.root, environment(self.root), input_bytes=b'{}')
        try:
            self.assertEqual(child.finish(5), 1)
            self.assertIn(b'installed-helper-digest-mismatch', child.raw(1))
            self.assertFalse(marker.exists())
        finally:
            child.abort_controller()

    @unittest.skipUnless(sys.platform == 'linux', 'actual unprivileged Linux helper authentication required')
    def test_recovery_guest_rejects_changed_installed_helper_before_import(self):
        from tools.prepare_dev_packaged_probe import ROOT
        helper = self.root / 'helper.pyz'
        marker = self.root / 'unexpected-import'
        with zipfile.ZipFile(helper, 'w') as archive:
            archive.writestr('tools/__init__.py', 'from pathlib import Path;Path(' + repr(str(marker)) + ').touch()')
        helper.chmod(0o600)
        child = Command([sys.executable, '-I', '-B', ROOT / 'tools/dev_packaged_recovery_guest.py',
            '--helper', helper, '--helper-sha256', 'sha256:' + '0' * 64,
            '--workspace', 'test-packaged-rust-expiry', '--mode', 'configure-expiry'],
            self.root, environment(self.root), input_bytes=b'{}')
        try:
            self.assertEqual(child.finish(5), 1)
            self.assertIn(b'installed-helper-digest-mismatch', child.raw(1))
            self.assertFalse(marker.exists())
        finally:
            child.abort_controller()

    def test_failed_start_retains_actual_events_without_replaying_start(self):
        from tools.dev_packaged_windows import Frontend
        report = {'commands': []}
        frontend = Frontend(Path(sys.executable), self.root, report)
        response = {'schemaVersion': 'latent.dev.result.v1', 'code': 'backend-start-failed', 'uncertain': True}
        script = ('from pathlib import Path;import sys;Path("starts").write_text("once");'
                  'print(' + repr(json.dumps(response)) + ');sys.exit(5)')
        child = Command([sys.executable, '-I', '-B', '-c', script], self.root, environment(self.root))
        frontend.command = lambda *_, **_options: child
        try:
            with self.assertRaisesRegex(ProbeFailure, 'foreground-ended-before-required-event'):
                frontend.start('test-packaged-rust')
            self.assertEqual(report['startupFailures']['test-packaged-rust']['events'], [response])
            self.assertEqual((self.root / 'starts').read_text(), 'once')
            self.assertEqual(report['startupFailures']['test-packaged-rust']['process']['exitCode'], 5)
            stopped = {'state': 'stopped', 'reaped': True, 'cleanShutdown': False}
            frontend.call = lambda *_: stopped
            self.assertEqual(frontend.down('test-packaged-rust'), stopped)
            self.assertFalse(frontend.running)
            self.assertEqual(report['commands'][-1]['exitCode'], 5)
            self.assertEqual(report['startupFailures']['test-packaged-rust']['events'], [response])
        finally:
            child.abort_controller()

    def test_newcomer_walkthrough_requires_the_exact_staged_guide(self):
        from tools.dev_packaged_newcomer import reviewed_guide
        from tools.dev_packaged_process import digest
        guide = self.root / 'deliver-and-recover-a-capsule.md'
        guide.write_bytes(b'# Reviewed guide\n')
        config = {'faultProbe': str(self.root / 'dev_node_fault_probe.py'), 'conductorSourceCommit': 'a' * 40,
            'newcomerGuide': {'path': 'docs/learn/deliver-and-recover-a-capsule.md', 'sha256': digest(guide)}}
        self.assertEqual(reviewed_guide(config)['execution'], 'automated-public-command-walkthrough')
        self.assertFalse(reviewed_guide(config)['interactiveEditorReview'])
        guide.write_bytes(b'# Changed after staging\n')
        with self.assertRaisesRegex(ProbeFailure, 'exact-reviewed-newcomer-guide-required'):
            reviewed_guide(config)
        guide.unlink()
        with self.assertRaisesRegex(ProbeFailure, 'exact-reviewed-newcomer-guide-required'):
            reviewed_guide(config)

    def test_newcomer_invocation_cannot_accept_stale_revision_or_wrong_greeting(self):
        import base64
        from types import SimpleNamespace
        from tools.dev_packaged_newcomer import greeting
        (self.root / 'latent.project.json').write_text(json.dumps({'service': 'examples/my-greeting'}))
        selected = {'publication': 'publication:sha256:' + '1' * 64, 'componentDigest': 'sha256:' + '2' * 64}
        response = {'category': 'success', 'outcomeKnown': True, 'data': {
            'resolvedRevision': {'publicationId': selected['publication'], 'releaseDigest': selected['componentDigest']},
            'payload': {'data': base64.b64encode(b'[{"ok":"Welcome, Ada!"}]').decode()}}}
        api = SimpleNamespace(call=lambda *_: response)
        item = {'project': str(self.root), 'workspace': 'test-packaged-rust-newcomer'}
        self.assertIs(greeting(api, item, 'Welcome, Ada!', selected), response)
        with self.assertRaisesRegex(ProbeFailure, 'newcomer-greeting-value-or-selected-revision-mismatch'):
            greeting(api, item, 'Hello, Ada!', selected)
        for key in ('publicationId', 'releaseDigest'):
            original = response['data']['resolvedRevision'][key]
            response['data']['resolvedRevision'][key] = 'stale'
            with self.subTest(key=key), self.assertRaisesRegex(ProbeFailure, 'newcomer-greeting-value-or-selected-revision-mismatch'):
                greeting(api, item, 'Welcome, Ada!', selected)
            response['data']['resolvedRevision'][key] = original

    def test_newcomer_diagnostics_preserve_native_windows_and_utf8_paths(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.dev_packaged_newcomer import diagnostics_finished
        prior = b'LSF build-start\nold diagnostic\nLSF build-end\n'
        text = 'LSF build-start\nLSF C:/Author spaces-\u00fc/app/src/lib.rs:39:26: error : bad source\nLSF build-end\n'
        for encoding in ('cp1252', 'utf-8'):
            process = SimpleNamespace(raw=lambda _, encoding=encoding: prior + text.encode(encoding))
            with self.subTest(encoding=encoding), patch('tools.dev_packaged_newcomer.locale.getencoding', return_value='cp1252'):
                actual, observed_encoding = diagnostics_finished(process, after=len(prior))
                self.assertEqual(actual, text)
                self.assertEqual(observed_encoding, encoding)


if __name__ == '__main__':
    unittest.main()
