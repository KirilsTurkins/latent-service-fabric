"""Worker library capture and bounded compiler invocation."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import java_capsule_project, java_dependency_authoring
from tools import java_dependency_resolution as resolution, java_fiber_library_inputs as capture
from tools import java_registry_tls, qualify_java_fibers
from tools.java_guest import compiler as compiler_module, compiler_profile_distribution as distribution


class PublishedJavaWorkerOwnership(unittest.TestCase):
    def test_native_capture_selects_the_public_mirror_for_both_pinned_worker_libraries(self):
        class ReachedResolver(Exception):
            pass

        def verify(project, candidate, *, gradle):
            config = java_dependency_authoring.configuration(project)
            self.assertEqual(config['repositories'], [{'id': 'central-mirror', 'url': resolution.CENTRAL_MIRROR}])
            coordinates = {':'.join(row[key] for key in ('group', 'name', 'version')) for row in config['dependencies']}
            self.assertEqual(coordinates, set(capture.LIBRARIES))
            self.assertFalse(candidate.exists())
            self.assertEqual(gradle, 'gradle')
            raise ReachedResolver

        with tempfile.TemporaryDirectory() as temporary, patch.object(capture, 'resolve', side_effect=verify):
            with self.assertRaises(ReachedResolver):
                capture.capture(Path(temporary) / 'capture', gradle='gradle')

    def test_expired_parent_refuses_before_capture_transaction_trust_or_sdk_io(self):
        with patch('time.monotonic', return_value=100), \
                patch.object(capture, 'fresh', side_effect=AssertionError('capture opened')), \
                patch.object(java_dependency_authoring, 'transaction', side_effect=AssertionError('transaction opened')), \
                patch.object(java_registry_tls, 'certificates', side_effect=AssertionError('trust opened')):
            calls = (lambda: capture.capture(Path('absent'), gradle='gradle', _deadline=105),
                lambda: resolution.resolve(Path('absent'), Path('candidate'), _deadline=105),
                lambda: java_registry_tls.prepare(Path('absent'), {}, Path('work'), Path('java'), {}, _deadline=105),
                lambda: distribution.extract(Path('absent'), Path('absent'), _deadline=105),
                lambda: qualify_java_fibers.prepare(Path('absent'), Path('sdk'),
                    fixture='worker-libraries', _deadline=105))
            for call in calls:
                with self.assertRaisesRegex(ValueError, 'deadline'):
                    call()
            with self.assertRaisesRegex(ValueError, 'deadline'):
                qualify_java_fibers.prepare(Path('absent'), Path('sdk'), fixture='threads', _deadline=1000)

    def test_real_resolver_path_clips_each_child_and_preserves_default_timeouts(self):
        class CapturedEnough(Exception):
            pass
        for deadline, expected in ((None, [30, 30, 300]), (1000, [25, 25, 295]), (122, [17, 17, 17])):
            with self.subTest(deadline=deadline), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                app = java_capsule_project.create(root / 'app', 'greeting')
                java_dependency_authoring.edit(app, 'add', coordinate='org.apache.commons:commons-lang3:3.14.0')
                tool = root / 'tool'
                tool.write_bytes(b'source-control-tool-not-executable')
                timeouts = []

                def runner(argv, cwd, env, timeout, maximum):
                    timeouts.append(timeout)
                    if len(timeouts) == 3:
                        self.assertIn('captureRuntime', argv)
                        raise CapturedEnough()
                    version = b'openjdk version "25.0.5.1+2"' if len(timeouts) == 1 else b'Gradle 9.9.3'
                    return SimpleNamespace(returncode=0, stdout=version, stderr=b'')

                with patch.object(resolution.shutil, 'which', return_value=str(tool)), \
                        patch.object(resolution, 'run_bounded_result', side_effect=runner), \
                        patch.object(java_registry_tls, 'prepare', return_value=((), {}, {}, None)) as trust, \
                        patch('time.monotonic', return_value=100):
                    options = {} if deadline is None else {'_deadline': deadline}
                    with self.assertRaises(CapturedEnough):
                        resolution.resolve(app, root / 'candidate.json', gradle=str(tool), **options)
                    self.assertEqual(timeouts, expected)
                    self.assertEqual(trust.call_args.kwargs, options)
                    self.assertFalse((root / 'candidate.json').exists())

    def test_actual_compiler_runner_keeps_original_argv_and_cleanup_inside_selected_caps(self):
        for parent, expected in ((None, 600), (2000, 595), (130, 25)):
            with self.subTest(parent=parent), tempfile.TemporaryDirectory() as temporary:
                compiler = compiler_module.Compiler.__new__(compiler_module.Compiler)
                compiler._parent_deadline, compiler.deadline = parent, 3000
                compiler.directory, compiler.environment = Path(temporary), {}
                compiler.paths, compiler.records, compiler.retained_bytes = {'java': Path('fixed-java')}, [], 0
                result = SimpleNamespace(returncode=0, stdout=b'42', stderr=b'')
                with patch.object(compiler_module, 'run_bounded_result', return_value=result) as run, \
                        patch('time.monotonic', return_value=100):
                    self.assertEqual(compiler.run('reference', 'java', '-cp', 'original', 'Main'), '42\n')
                    self.assertEqual(run.call_args.args[0], ['fixed-java', '-cp', 'original', 'Main'])
                    self.assertEqual(run.call_args.kwargs['timeout_seconds'], expected)
                self.assertEqual(compiler.records[0]['exitCode'], 0)

if __name__ == '__main__':
    unittest.main()
