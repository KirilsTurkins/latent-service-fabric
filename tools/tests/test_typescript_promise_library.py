"""Finite acquisition/archive controls; none substitutes for a library build."""
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.typescript_guest import promise_library as owner


class Response(io.BytesIO):
    def geturl(self):
        return 'https://fixture.invalid/pinned-source'


class PromiseLibraryInputs(unittest.TestCase):
    def test_streamed_source_requires_exact_length_and_digest_before_use(self):
        for actual in (b'original', b'change!!', b'short', b'original-extra'):
            with self.subTest(actual=actual), tempfile.TemporaryDirectory() as directory:
                path = Path(directory)/'source.archive'
                pin = {'url': 'https://fixture.invalid/source', 'bytes': 8,
                       'sha256': hashlib.sha256(b'original').hexdigest()}
                with patch.object(owner.urllib.request, 'urlopen', return_value=Response(actual)):
                    if actual == b'original':
                        result = owner.acquire(path, pin, time.monotonic()+10)
                        self.assertEqual(result, {key: pin[key] for key in ('bytes', 'sha256')})
                        self.assertEqual(path.read_bytes(), actual)
                    else:
                        with self.assertRaisesRegex(ValueError, 'upstream-pin-differs|acquisition-bound'):
                            owner.acquire(path, pin, time.monotonic()+10)
                        self.assertTrue(path.exists())

    def test_partial_timeout_restarts_with_an_empty_file_and_a_new_digest(self):
        class Interrupted(Response):
            def read(self, size):
                if self.tell():
                    raise TimeoutError('stalled during response')
                return super().read(3)

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'source.archive'
            source = {'url': 'https://fixture.invalid/source', 'bytes': 8,
                      'sha256': hashlib.sha256(b'original').hexdigest()}
            with patch.object(owner.urllib.request, 'urlopen', side_effect=[
                    Interrupted(b'bad'), Response(b'original')]) as network, patch.object(owner.time, 'sleep'):
                self.assertEqual(owner.acquire(target, source, time.monotonic() + 60)['sha256'], source['sha256'])
            self.assertEqual(network.call_count, 2)
            self.assertEqual(target.read_bytes(), b'original')

    def test_retries_are_bounded_and_permanent_failures_stop_after_one_response(self):
        from urllib.error import HTTPError

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = {'url': 'https://fixture.invalid/source', 'bytes': 8,
                      'sha256': hashlib.sha256(b'original').hexdigest()}
            for code, attempts in ((404, 1), (503, 3)):
                failure = HTTPError(source['url'], code, 'unavailable', {}, None)
                with self.subTest(code=code), patch.object(owner.urllib.request, 'urlopen',
                        side_effect=failure) as network, patch.object(owner.time, 'sleep'):
                    with self.assertRaises(HTTPError):
                        owner.acquire(root / str(code), source, time.monotonic() + 60)
                    self.assertEqual(network.call_count, attempts)
            with patch.object(owner.urllib.request, 'urlopen', return_value=Response(b'corrupt!')) as network:
                with self.assertRaisesRegex(ValueError, 'upstream-pin-differs'):
                    owner.acquire(root / 'corrupt', source, time.monotonic() + 60)
                self.assertEqual(network.call_count, 1)

    def test_rate_limit_waits_for_server_window_and_never_extends_source_deadline(self):
        from urllib.error import HTTPError

        source = {'url': 'https://fixture.invalid/source', 'bytes': 8,
                  'sha256': hashlib.sha256(b'original').hexdigest()}

        def throttled(hint):
            return HTTPError(source['url'], 429, 'slow down', {'Retry-After': hint}, None)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(owner.urllib.request, 'urlopen', side_effect=[
                    throttled('17'), throttled('invalid'), Response(b'original')]), patch.object(owner.time, 'sleep') as sleep:
                result = owner.acquire(root / 'success', source, time.monotonic() + 300)
                self.assertEqual(result['sha256'], source['sha256'])
                self.assertEqual([x.args[0] for x in sleep.call_args_list], [17, 120])
            with patch.object(owner.time, 'time', return_value=120):
                self.assertEqual(owner.retry_delay(throttled('Thu, 01 Jan 1970 00:03:00 GMT'), 0), 60)
            with patch.object(owner.urllib.request, 'urlopen', side_effect=throttled('900')) as network, \
                    patch.object(owner.time, 'sleep') as sleep:
                with self.assertRaises(HTTPError):
                    owner.acquire(root / 'expired', source, time.monotonic() + 1000)
                sleep.assert_not_called()
                network.assert_called_once()

    def test_throttled_firefox_rebuild_requires_original_tag_commit_and_compressed_digest(self):
        from subprocess import CompletedProcess
        from urllib.error import HTTPError

        original = b'upstream tarball'
        source = dict(owner.SOURCES['firefox'], bytes=len(original), sha256=hashlib.sha256(original).hexdigest())
        failure = HTTPError(source['url'], 429, 'busy', {}, None)
        for actual, revision, refusal in (
                (original, owner.FIREFOX_COMMIT, None),
                (original + b'x', owner.FIREFOX_COMMIT, 'acquisition-bound'),
                (b'X' + original[1:], owner.FIREFOX_COMMIT, 'upstream-pin-differs'),
                (original, 'd' * 40, 'firefox-git-revision')):
            with self.subTest(refusal=refusal), tempfile.TemporaryDirectory() as directory:
                target = Path(directory) / 'source.archive'
                commands = []

                def run(command, cwd, environment, timeout_seconds, max_output_bytes):
                    self.assertTrue(0 < timeout_seconds <= 40)
                    self.assertEqual(environment['GIT_ALLOW_PROTOCOL'], 'https')
                    self.assertEqual(command[0], 'prlimit')
                    commands.append(command)
                    if 'fetch' in command:
                        self.assertIn('--depth=2', command)
                        self.assertIn('--no-recurse-submodules', command)
                        self.assertIn('https://github.com/bytecodealliance/firefox.git', command)
                    if 'archive' in command:
                        self.assertEqual(command[-1], owner.FIREFOX_COMMIT)
                        self.assertIn('tar.tgz.command=gzip -n -6', command)
                        (cwd / 'firefox.tar.gz').write_bytes(actual)
                    return CompletedProcess(command, 0, stdout=(revision + '\n').encode())

                with patch.dict(owner.SOURCES, firefox=source), patch.object(owner, 'run_bounded_result', run), \
                        patch.object(owner.urllib.request, 'urlopen', side_effect=failure) as network:
                    if refusal:
                        with self.assertRaisesRegex(ValueError, refusal):
                            owner.acquire(target, source, time.monotonic() + 40)
                    else:
                        result = owner.acquire(target, source, time.monotonic() + 40)
                        self.assertEqual(result['sha256'], source['sha256'])
                        self.assertEqual(target.read_bytes(), original)
                    network.assert_called_once()
                self.assertEqual(len(commands), 3 if revision != owner.FIREFOX_COMMIT else 4)
                self.assertEqual(list(target.parent.iterdir()), [target])

    def test_acquisition_expired_deadline_precedes_network_or_output(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(owner.urllib.request, 'urlopen') as network:
            target = Path(directory)/'source.archive'
            with self.assertRaisesRegex(ValueError, 'acquisition-deadline'):
                owner.acquire(target, {}, time.monotonic()-1)
            network.assert_not_called()
            self.assertFalse(target.exists())

    def test_post_build_archive_recheck_accepts_original_and_rejects_same_size_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pin = {'url': 'https://fixture.invalid/source', 'bytes': 8,
                   'sha256': hashlib.sha256(b'original').hexdigest()}
            with patch.object(owner.urllib.request, 'urlopen', return_value=Response(b'original')):
                captured = owner.acquire(root/'source.archive', pin, time.monotonic()+10)
            owner.recheck_archives(root, {'source':pin}, {'source':captured})
            (root/'source.archive').write_bytes(b'change!!')
            with self.assertRaisesRegex(ValueError, 'original-archive-changed'):
                owner.recheck_archives(root, {'source':pin}, {'source':captured})

    def test_installed_header_requires_exact_owned_regular_target_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); output = root/'owned'; output.mkdir()
            header = output/'installed.h'; header.write_bytes(b'original')
            identity = owner.installed_header_identity(output, header, b'original')
            self.assertEqual(identity['sha256'], 'sha256:'+hashlib.sha256(b'original').hexdigest())
            header.write_bytes(b'change!!')
            with self.assertRaisesRegex(ValueError, 'normal-header-export-differs'):
                owner.installed_header_identity(output, header, b'original')
            outside = root/'outside.h'; outside.write_bytes(b'original')
            with self.assertRaisesRegex(ValueError, 'target-escaped-build'):
                owner.installed_header_identity(output, outside, b'original')

    @staticmethod
    def carrier(path, names):
        with tarfile.open(path, 'w') as archive:
            root = tarfile.TarInfo('source'); root.type = tarfile.DIRTYPE; archive.addfile(root)
            for name, kind in names:
                member = tarfile.TarInfo(name)
                if kind == 'link':
                    member.type = tarfile.SYMTYPE; member.linkname = '../../outside'
                    archive.addfile(member)
                elif kind == 'device':
                    member.type = tarfile.CHRTYPE; archive.addfile(member)
                else:
                    member.size = 4; archive.addfile(member, io.BytesIO(b'data'))

    def test_normal_regular_carrier_preserves_original_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); archive = root/'source.tar'
            self.carrier(archive, [('source/file', 'file')])
            before = archive.read_bytes()
            selected = owner.extract(archive, root/'out', 'source', deadline=time.monotonic()+10)
            self.assertEqual((selected/'file').read_bytes(), b'data')
            self.assertEqual(archive.read_bytes(), before)

    def test_all_members_are_validated_before_any_regular_source_is_extracted(self):
        defects = [('source/../escape', 'file'), ('/absolute', 'file'), ('wrong/file', 'file'),
                   ('source\\file', 'file'), ('source/file', 'file'), ('source/./alias', 'file'),
                   ('source/link', 'link'), ('source/device', 'device')]
        for defect in defects:
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); archive = root/'source.tar'
                self.carrier(archive, [('source/file', 'file'), defect])
                with self.assertRaises((ValueError, tarfile.FilterError)):
                    owner.extract(archive, root/'out', 'source', deadline=time.monotonic()+10)
                self.assertEqual(list((root/'out').iterdir()), [])
                self.assertFalse((root/'outside').exists())

    def test_extracted_byte_member_count_and_original_deadline_bounds_fail_closed(self):
        for limit, value in (('MAX_EXTRACTED', 3), ('MAX_MEMBERS', 1), ('deadline', 0)):
            with self.subTest(limit=limit), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); archive = root/'source.tar'
                self.carrier(archive, [('source/file', 'file')])
                if limit == 'deadline':
                    with self.assertRaisesRegex(ValueError, 'archive-member'):
                        owner.extract(archive, root/'out', 'source', deadline=time.monotonic()-1)
                else:
                    with patch.object(owner, limit, value), self.assertRaisesRegex(ValueError, 'archive-bound'):
                        owner.extract(archive, root/'out', 'source', deadline=time.monotonic()+10)
                self.assertEqual(list((root/'out').iterdir()), [])
