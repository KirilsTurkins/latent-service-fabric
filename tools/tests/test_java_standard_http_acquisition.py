"""Bounded public fixture acquisition; ordinary resolution and execution never replay."""
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import java_dependency_authoring as authoring
from tools import java_standard_http_library as owner
from tools import rust_capsule_build as runner
from tools.application_dependency_store import DependencyError
from tools.build_snapshot import canonical, digest


class PublicFixtureAcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.app = self.root / 'application'
        self.app.mkdir()
        self.declaration = {
            'formatVersion': 1,
            'repositories': [{'id': 'central', 'url': 'https://repo.maven.apache.org/maven2'}],
            'dependencies': [{'group': 'com.github.kevinsawicki', 'name': 'http-request',
                              'version': '6.0', 'scope': 'runtime', 'exclusions': []}],
            'localJars': [], 'selection': {'release': 25, 'runtimeProfile': 'java-teavm-c'}}
        self.declare()
        for name in ('sdk-lock.json', 'latent.dependencies.lock.json', 'Capsule.java'):
            (self.app / name).write_bytes(b'original input')
        self.candidate = self.root / 'candidate.json'
        self.now = 100.0
        self.stack.enter_context(patch.object(owner.time, 'monotonic', side_effect=lambda: self.now))
        self.sleep = self.stack.enter_context(patch.object(owner.time, 'sleep', side_effect=self.advance))
        output = self.root / 'commands'
        output.mkdir()
        self.commands = runner.Commands(owner.ROOT, output, {}, deadline_seconds=1800,
                                        command_seconds=300)
        self.process = self.stack.enter_context(patch.object(runner, 'run_bounded_result'))
        self.before = owner.snapshot(self.app)
        self.success = b'controlled candidate\n'

    def declare(self):
        (self.app / 'java-dependencies.json').write_bytes(canonical(self.declaration))

    def advance(self, seconds):
        self.now += seconds

    def failure(self, **changes):
        record = authoring.failure('resolve', DependencyError('java-public-maven-reported-rate-limit'))
        record.update(changes)
        return record

    def outcomes(self, *failures):
        outcomes = iter(failures)
        def execute(argv, **kwargs):
            self.assertLessEqual(kwargs['timeout_seconds'], self.commands.deadline - self.now)
            if argv[2] == 'review-lock':
                return subprocess.CompletedProcess(argv, 0, b'reviewed', b'')
            self.assertEqual(argv[2], 'resolve')
            candidate = Path(argv[argv.index('--candidate') + 1])
            observed = next(outcomes)
            if observed is None:
                candidate.write_bytes(self.success)
                return subprocess.CompletedProcess(argv, 0, b'captured', b'')
            raw = canonical(observed) if isinstance(observed, dict) else observed
            if raw is not False:
                candidate.with_name(candidate.name + '.failed.json').write_bytes(raw)
            return subprocess.CompletedProcess(argv, 1, b'', b'bounded acquisition failure')
        self.process.side_effect = execute

    def resolve(self):
        return owner.resolve_candidate(self.commands, self.app, self.candidate)

    def test_first_success_keeps_original_command_and_candidate(self):
        self.outcomes(None)
        self.assertEqual(self.resolve(), self.candidate)
        self.sleep.assert_not_called()
        self.assertEqual(self.process.call_count, 1)
        self.assertEqual(self.commands.records[0]['stage'], 'default-client-native-resolve')

    def test_mirror_fixture_retries_exact_public_rate_limit_and_preserves_input(self):
        self.declaration['repositories'] = [{'id': 'central-mirror', 'url': owner.CENTRAL_MIRROR}]
        self.declare()
        before = owner.snapshot(self.app)
        self.outcomes(self.failure(), None)
        self.assertEqual(self.resolve().name, 'candidate-attempt-2.json')
        self.assertEqual(owner.snapshot(self.app), before)

    def test_published_webb_retry_returns_the_successful_candidate_for_review(self):
        self.declaration['repositories'] = [{'id': 'central-mirror', 'url': owner.CENTRAL_MIRROR}]
        self.declaration['dependencies'][0].update(group='com.goebl', name='david-webb', version='1.3.0')
        self.declare()
        before = owner.snapshot(self.app)
        self.outcomes(self.failure(), None)
        selected = owner.resolve_candidate(self.commands, self.app, self.root / 'webb-candidate.json',
                                           coordinate='com.goebl:david-webb:1.3.0', stage_name='webb-native-resolve')
        self.assertEqual(selected.name, 'webb-candidate-attempt-2.json')
        self.assertEqual(selected.read_bytes(), self.success)
        self.assertEqual([row['stage'] for row in self.commands.records],
                         ['webb-native-resolve', 'webb-native-resolve-attempt-2'])
        self.assertEqual(owner.snapshot(self.app), before)

    def test_throttle_uses_fresh_candidates_and_retains_all_failure_evidence(self):
        self.outcomes(self.failure(), self.failure(), None)
        deadline = self.commands.deadline
        selected = self.resolve()
        self.assertEqual(selected.name, 'candidate-attempt-3.json')
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [30, 60])
        self.assertEqual([row['exitCode'] for row in self.commands.records], [1, 1, 0])
        self.assertEqual([row['stage'] for row in self.commands.records], [
            'default-client-native-resolve', 'default-client-native-resolve-attempt-2',
            'default-client-native-resolve-attempt-3'])
        self.assertEqual(self.commands.deadline, deadline)
        self.assertEqual(owner.snapshot(self.app), self.before)
        for name in ('candidate.json.failed.json', 'candidate-attempt-2.json.failed.json'):
            self.assertEqual(json.loads((self.root / name).read_bytes()), self.failure())
        self.assertEqual(len(list((self.commands.output / 'logs').glob('*.txt'))), 6)
        self.assertEqual(self.commands.retained, 2 * len(b'bounded acquisition failure') + len(b'captured'))
        self.assertTrue(all(call.args[0][-2:] == ['--gradle', 'gradle'] for call in self.process.call_args_list))

    def test_repeated_throttle_stops_after_three_original_bounded_commands(self):
        self.outcomes(self.failure(), self.failure(), self.failure())
        with self.assertRaisesRegex(ValueError, 'attempt-3 failed'):
            self.resolve()
        self.assertEqual(self.process.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertFalse((self.root / 'candidate-attempt-4.json').exists())

    def test_non_throttle_and_unverifiable_failure_receipts_never_retry(self):
        invalid = [False, b'{', b'null', b'x' * 4097, self.failure(reason='java-maven-resolution-failed-private-diagnostics-discarded'),
                   self.failure(reason='java-public-maven-reported-service-unavailable'),
                   self.failure(reason='java-pinned-resolver-version-mismatch'),
                   self.failure(stage='java-build'), self.failure(compilerExecution=True),
                   self.failure(automaticReplay=True), self.failure(formatVersion=True),
                   self.failure(compilerExecution=0), self.failure(automaticReplay=0),
                   self.failure(extra='unrecognized')]
        for index, observed in enumerate(invalid):
            with self.subTest(case=index):
                self.candidate = self.root / f'failure-{index}.json'
                self.process.reset_mock()
                self.outcomes(observed)
                with self.assertRaisesRegex(ValueError, 'native-resolve failed'):
                    self.resolve()
                self.assertEqual(self.process.call_count, 1)
        self.sleep.assert_not_called()

    def test_other_repository_private_trust_and_changed_dependency_disable_retry(self):
        configurations = [
            ('repositories', [{'id': 'central', 'url': 'https://other.invalid/maven2'}]),
            ('repositories', [dict(self.declaration['repositories'][0], credentials={'usernameEnv': 'SECRET'})]),
            ('repositories', [dict(self.declaration['repositories'][0], tlsTrust={'caFile': 'private.pem'})]),
            ('dependencies', [dict(self.declaration['dependencies'][0], version='7.0')]),
            ('localJars', [{'id': 'local', 'path': 'local.jar'}])]
        for index, (field, changed) in enumerate(configurations):
            with self.subTest(field=field, case=index):
                original = self.declaration[field]
                self.declaration[field] = changed
                self.declare()
                self.candidate = self.root / f'private-{index}.json'
                self.process.reset_mock()
                self.outcomes(self.failure())
                with self.assertRaisesRegex(ValueError, 'native-resolve failed'):
                    self.resolve()
                self.assertEqual(self.process.call_count, 1)
                self.declaration[field] = original
        self.sleep.assert_not_called()

    def test_stale_candidate_receipt_or_dangling_symlink_refuses_before_execution(self):
        for suffix in ('', '.failed.json', '.receipt.json'):
            path = self.candidate.with_name(self.candidate.name + suffix)
            for dangling in (False, True):
                with self.subTest(suffix=suffix, dangling=dangling):
                    if dangling:
                        path.symlink_to(self.root / 'absent')
                    else:
                        path.write_bytes(b'stale')
                    with self.assertRaisesRegex(ValueError, 'attempt-already-exists'):
                        self.resolve()
                    path.unlink()
        self.process.assert_not_called()

    def test_input_changes_after_failure_or_during_backoff_refuse_new_attempt(self):
        for during_sleep in (False, True):
            with self.subTest(during_sleep=during_sleep):
                self.candidate = self.root / f'mutation-{during_sleep}.json'
                self.process.reset_mock()
                self.outcomes(self.failure())
                execute = self.process.side_effect
                def mutate(argv, **kwargs):
                    result = execute(argv, **kwargs)
                    if not during_sleep:
                        (self.app / 'latent.dependencies.lock.json').write_bytes(b'changed lock')
                    return result
                self.process.side_effect = mutate
                if during_sleep:
                    self.sleep.side_effect = lambda _: (self.app / 'Capsule.java').write_bytes(b'changed source')
                with self.assertRaisesRegex(ValueError, 'resolution-inputs-changed'):
                    self.resolve()
                self.assertEqual(self.process.call_count, 1)
                (self.app / 'latent.dependencies.lock.json').write_bytes(b'original input')

    def test_deadline_cannot_be_renewed_by_backoff_or_oversleep(self):
        for oversleep in (False, True):
            with self.subTest(oversleep=oversleep):
                self.candidate = self.root / f'deadline-{oversleep}.json'
                self.process.reset_mock()
                self.outcomes(self.failure())
                self.commands.deadline = self.now + (100 if oversleep else 30)
                deadline = self.commands.deadline
                if oversleep:
                    self.sleep.side_effect = lambda _: self.advance(101)
                with self.assertRaisesRegex(ValueError, 'native-resolve failed'):
                    self.resolve()
                self.assertEqual(self.process.call_count, 1)
                self.assertEqual(self.commands.deadline, deadline)

    def test_partial_candidate_or_success_receipt_refuses_retry(self):
        for suffix in ('', '.receipt.json'):
            with self.subTest(suffix=suffix):
                self.candidate = self.root / ('partial' + str(len(suffix)) + '.json')
                self.process.reset_mock()
                self.outcomes(self.failure())
                execute = self.process.side_effect
                def partial(argv, **kwargs):
                    result = execute(argv, **kwargs)
                    self.candidate.with_name(self.candidate.name + suffix).write_bytes(b'partial')
                    return result
                self.process.side_effect = partial
                with self.assertRaisesRegex(ValueError, 'native-resolve failed'):
                    self.resolve()
                self.assertEqual(self.process.call_count, 1)
        self.sleep.assert_not_called()

    def test_process_and_retention_failures_do_not_retry(self):
        self.process.side_effect = RuntimeError('original process owner failure')
        with self.assertRaisesRegex(RuntimeError, 'original process owner failure'):
            self.resolve()
        self.assertEqual(self.process.call_count, 1)
        self.process.reset_mock()
        self.outcomes(self.failure())
        self.commands.max_retained_bytes = 1
        with self.assertRaisesRegex(ValueError, 'retention limit'):
            self.resolve()
        self.assertEqual(self.process.call_count, 1)
        self.sleep.assert_not_called()

    def test_nonstandard_exit_status_cannot_be_authorized_by_a_rate_limit_receipt(self):
        for status in (2, -9, True):
            with self.subTest(status=status):
                self.candidate = self.root / f'exit-{status}.json'
                self.process.reset_mock()
                self.outcomes(self.failure())
                execute = self.process.side_effect
                def change_status(argv, **kwargs):
                    result = execute(argv, **kwargs)
                    result.returncode = status
                    return result
                self.process.side_effect = change_status
                with self.assertRaisesRegex(ValueError, 'native-resolve failed'):
                    self.resolve()
                self.assertEqual(self.process.call_count, 1)
        self.sleep.assert_not_called()

    def test_failed_receipt_symlink_is_not_a_retry_signal(self):
        self.outcomes(self.failure())
        execute = self.process.side_effect
        def substitute(argv, **kwargs):
            result = execute(argv, **kwargs)
            failed = self.candidate.with_name(self.candidate.name + '.failed.json')
            saved = failed.with_name('other.json')
            failed.rename(saved)
            failed.symlink_to(saved)
            return result
        self.process.side_effect = substitute
        with self.assertRaisesRegex(ValueError, 'native-resolve failed'):
            self.resolve()
        self.assertEqual(self.process.call_count, 1)
        self.sleep.assert_not_called()

    def test_existing_second_attempt_is_not_removed_or_overwritten(self):
        old = self.root / 'candidate-attempt-2.json.failed.json'
        old.write_bytes(b'earlier evidence')
        self.outcomes(self.failure())
        with self.assertRaisesRegex(ValueError, 'attempt-already-exists'):
            self.resolve()
        self.assertEqual(old.read_bytes(), b'earlier evidence')
        self.assertEqual(self.process.call_count, 1)

    def test_changed_candidate_still_refuses_before_review_build_or_provider(self):
        self.outcomes(self.failure(), None)
        with patch.object(owner, 'project', return_value=self.app), \
                patch.object(owner, 'compiler_cache') as compiler, patch.object(owner, 'build') as build, \
                patch.object(owner, 'provider_controls') as provider:
            with self.assertRaisesRegex(ValueError, 'closure-changed-review-required'):
                owner.qualify(self.commands, {}, Path('/unused'), self.root / 'qualification')
        compiler.assert_not_called()
        build.assert_not_called()
        provider.assert_not_called()
        self.assertEqual(self.process.call_count, 2)

    def test_successful_retry_enters_review_and_compilation_only_once(self):
        self.outcomes(self.failure(), None)
        with patch.object(owner, 'project', return_value=self.app), \
                patch.object(owner, 'CANDIDATE', digest(self.success)), \
                patch.object(owner, 'compiler_cache', return_value=Path('/cache')), \
                patch.object(owner, 'build', side_effect=ValueError('original compile failure')) as build, \
                patch.object(owner, 'provider_controls') as provider:
            with self.assertRaisesRegex(ValueError, 'original compile failure'):
                owner.qualify(self.commands, {'examples/capsule_contracts': Path('/contracts'),
                    'examples/package': Path('/package')}, Path('/wasi'), self.root / 'qualification')
        self.assertEqual([call.args[0][2] for call in self.process.call_args_list], ['resolve', 'resolve', 'review-lock'])
        reviewed = self.process.call_args.args[0]
        self.assertTrue(reviewed[reviewed.index('--candidate') + 1].endswith('candidate-attempt-2.json'))
        self.assertEqual(build.call_count, 1)
        provider.assert_not_called()
        self.assertEqual(self.sleep.call_count, 1)


if __name__ == '__main__':
    unittest.main()
