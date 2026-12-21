"""Guard the installed component comparison independently of product execution."""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.dev_workflow.common import DevError
from tools.experience import guest_cost as cost, guest_fixture as fixture


class GuestSamples(unittest.TestCase):
    def setUp(self):
        self.payload = {'data': base64.b64encode(b'[{"ok":1}]').decode(), 'encoding': 'base64',
                        'mediaType': 'application/json', 'byteLength': '10'}
        self.sample = ({'expect': {'category': 'success'}, 'mediaType': 'application/json',
                        'contract': 'demo', 'function': 'quote', 'service': 'test'}, b'[2,false]', [{'ok': 1}])
        self.costs = {'cpuFuel': 12, 'wallTimeMicros': 20, 'peakMemoryBytes': 5,
                      'childCalls': 0, 'outboundRequests': 0}
        self.reply = {'activationId': 'guest-cost-7', 'resolvedRevision': {'publicationId': 'pub', 'releaseDigest': 'sha'},
                      'payload': self.payload, 'consumption': self.costs}

    def invoke(self):
        def call(*args, data, expect):
            self.assertEqual(self.sample[1], data)
            self.assertEqual(self.sample[0]['expect']['category'], expect)
            self.assertIn('guest-cost-7', args)
            return {'data': self.reply}
        return cost.invoke(call, self.sample, {'wallTimeLimitMillis': 5000}, 'pub', 'sha', 7)

    def test_exact_outcome_and_publication(self):
        self.assertEqual(12, self.invoke()['cpuFuel'])
        for key in ('publicationId', 'releaseDigest'):
            with patch.dict(self.reply['resolvedRevision'], {key: 'wrong'}), self.assertRaises(DevError):
                self.invoke()
        with patch.dict(self.reply, activationId='prior'), self.assertRaises(DevError):
            self.invoke()
        with patch.dict(self.payload, byteLength='12'), self.assertRaises(DevError):
            self.invoke()

    def test_declared_error_payload_is_checked(self):
        self.reply['declaredError'] = {'payload': self.reply.pop('payload')}
        self.sample[0]['expect']['category'] = 'declared-error'
        self.sample[2][0] = {'err': 1}
        with self.assertRaises(DevError):
            self.invoke()
        answer = json.dumps(self.sample[2], separators=(',', ':')).encode()
        self.payload.update(data=base64.b64encode(answer).decode(), byteLength=str(len(answer)))
        self.assertEqual(20, self.invoke()['wallTimeMicros'])

    def test_reject_other_workspace_paths(self):
        for name in ('live', '../test-' + 'e' * 24, 'test-' + 'e' * 23):
            with self.assertRaises(DevError):
                fixture.installed({'workspace': name})

    def test_symbolic_link_rejected_before_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'data'
            source.mkdir(mode=0o700)
            pointer = source / 'pointer'
            if fixture.os.name == 'posix':
                pointer.symlink_to(root)
                with self.assertRaisesRegex(DevError, 'unexpected fixture entry'):
                    fixture.copy_data(source, root / 'copy')
            else:
                # The Windows test account cannot create links or inspect POSIX owners.
                pointer.touch()
                with patch.object(fixture, 'private'), patch.object(Path, 'is_symlink', return_value=True), \
                        self.assertRaisesRegex(DevError, 'unexpected fixture entry'):
                    fixture.copy_data(source, root / 'copy')
            self.assertFalse((root / 'copy').exists())
