import io
import json
import unittest
from unittest.mock import patch
import warnings
import zipfile

from tools import sdk_network_cases as cases, sdk_network_qualification as qualification


class NetworkQualificationTests(unittest.TestCase):
    def test_absent_or_failed_run_keeps_the_aggregate_incomplete(self):
        commit = 'a' * 40
        empty = qualification.collect(commit, [])
        self.assertFalse(empty['complete'])
        self.assertEqual(len(empty['languages']), 6)
        self.assertEqual({row['status'] for row in empty['languages'].values()}, {'not-run'})
        failed = {'id': 42, 'path': '.github/workflows/c-stream-authority.yml', 'head_sha': commit,
                  'status': 'completed', 'conclusion': 'failure', 'repository': {'full_name': qualification.REPOSITORY},
                  'run_attempt': 1, 'event': 'pull_request', 'html_url': '/runs/42'}
        job = {'id': 87, 'name': qualification.OWNERS['c-stream-authority'][0], 'run_id': 42, 'status': 'completed',
               'conclusion': 'failure', 'html_url': '/jobs/87', 'steps': [{'name': 'Signed client', 'conclusion': 'failure'}]}
        with patch.object(qualification, 'api', side_effect=[
                json.dumps(failed).encode(), json.dumps({'total_count': 1, 'jobs': [job]}).encode()]):
            result = qualification.collect(commit, [42])
        self.assertEqual(result['languages']['c']['status'], 'workflow-failed')
        self.assertEqual(result['languages']['rust']['run'], 42)
        self.assertEqual(result['programmes']['c-stream-authority']['runUrl'], '/runs/42')
        self.assertEqual(result['programmes']['c-stream-authority']['conclusion'], 'failure')
        self.assertEqual(result['programmes']['c-stream-authority']['jobUrl'], '/jobs/87')
        self.assertEqual(result['programmes']['c-stream-authority']['failedSteps'], ['Signed client'])
        self.assertFalse(result['complete'])

    def test_only_the_actual_checkout_can_identify_the_tested_commit(self):
        commit, other = 'a' * 40, 'b' * 40
        prefix = b'2026-12-07T01:00:00Z '
        command = prefix + b'[command]/usr/bin/git log -1 --format=%H\n'
        correct = command + prefix + commit.encode() + b'\n'
        qualification.source_checkout(correct, commit)
        with self.assertRaisesRegex(ValueError, 'checkout differs'):
            qualification.source_checkout(command + prefix + other.encode() + b'\n' + correct, commit)
        with self.assertRaisesRegex(ValueError, 'checkout differs'):
            qualification.source_checkout(prefix + commit.encode() + b'\n', commit)

    def test_skipped_programme_produces_a_not_run_record(self):
        commit = 'a' * 40
        name = qualification.OWNERS['typescript-guest'][0]
        run = {'path': '.github/workflows/typescript-guest.yml', 'repository': {'full_name': qualification.REPOSITORY},
               'id': 35, 'run_attempt': 2, 'head_sha': commit, 'event': 'pull_request', 'html_url': '/runs/35',
               'status': 'completed', 'conclusion': 'success'}
        job = {'name': name, 'id': 15, 'run_id': 35, 'status': 'completed', 'conclusion': 'skipped', 'html_url': '/jobs/15'}
        with patch.object(qualification, 'api', return_value=json.dumps({'total_count': 1, 'jobs': [job]}).encode()) as read:
            result = qualification.inspect_run(run, commit)
        self.assertEqual(result['status'], 'not-run')
        self.assertEqual(result['job'], 15)
        read.assert_called_once()

    def test_oversized_signed_archive_is_refused_before_download(self):
        commit = 'a' * 40
        owner = 'go-smtp-tls-runtime'
        name, prefix, _ = qualification.OWNERS[owner]
        run = {'path': '.github/workflows/' + owner + '.yml', 'repository': {'full_name': qualification.REPOSITORY},
               'id': 42, 'run_attempt': 1, 'head_sha': commit, 'event': 'workflow_dispatch', 'html_url': '/runs/42',
               'status': 'completed', 'conclusion': 'success'}
        job = {'id': 17, 'name': name, 'run_id': 42, 'status': 'completed', 'conclusion': 'success',
               'html_url': '/jobs/17', 'started_at': '2026-12-07T01:00:00Z', 'completed_at': '2026-12-07T01:10:00Z'}
        artifact = {'id': 11, 'name': prefix + '-' + commit, 'workflow_run': {'id': 42, 'head_sha': commit},
                    'created_at': '2026-12-07T01:09:00Z', 'expired': False, 'size_in_bytes': qualification.MAX_ARCHIVE + 1}
        checkout = b'2026-12-07T01:00:01Z [command]git log -1 --format=%H\n2026-12-07T01:00:02Z ' + commit.encode() + b'\n'
        responses = [json.dumps({'total_count': 1, 'jobs': [job]}).encode(), checkout,
                     json.dumps({'total_count': 1, 'artifacts': [artifact]}).encode()]
        with patch.object(qualification, 'api', side_effect=responses) as read:
            with self.assertRaisesRegex(ValueError, 'download limit'):
                qualification.inspect_run(run, commit)
        self.assertEqual(read.call_count, 3)

    def test_duplicate_members_and_incomplete_inventories_are_rejected(self):
        buffer = io.BytesIO()
        with warnings.catch_warnings(), zipfile.ZipFile(buffer, 'w') as archive:
            warnings.simplefilter('ignore', UserWarning)
            archive.writestr('result.json', '{}')
            archive.writestr('result.json', '{}')
        with zipfile.ZipFile(buffer) as archive, self.assertRaisesRegex(ValueError, 'duplicate artifact member'):
            qualification.Reports(archive)
        with self.assertRaisesRegex(ValueError, 'incomplete GitHub'):
            qualification.collection({'total_count': 101, 'jobs': []}, 'jobs')
        with self.assertRaisesRegex(ValueError, 'duplicate signed case'):
            cases.by_case([{'case': 'echo'}, {'case': 'echo'}])

    def test_costs_preserve_zero_denial_and_unreported_wall_time(self):
        accepted = {'cpuFuel': '9', 'peakGuestBytes': '64', 'outboundRequests': 1}
        denied = {'cpuFuel': '0', 'peakGuestBytes': 0, 'outboundRequests': '0'}
        rows = {'accepted': accepted, 'denied': denied, 'fresh': dict(accepted, wallTimeMicros='17')}
        def costs():
            return cases.invocation_costs(rows, 'accepted', 'denied', 'fresh', memory_field='peakGuestBytes')
        self.assertIsNone(costs()['accepted']['wallTimeMicros'])
        self.assertEqual(costs()['fresh']['wallTimeMicros'], 17)
        self.assertEqual(costs()['denied']['cpuFuel'], 0)
        for value in (True, '00', '-1', 2**64, 'NaN', None):
            denied['cpuFuel'] = value
            with self.assertRaisesRegex(ValueError, 'invocation counter'):
                costs()

    def test_package_identity_and_original_peer_observations_are_required(self):
        component = 'sha256:' + '1' * 64
        result = {'status': 'passed', 'sourcePackage': 'is-port-reachable@4.0.0', 'componentDigest': component,
                  'cases': [{'case': 'granted', 'reachable': True, 'peerContacts': 1},
                            {'case': 'alternate-port', 'reachable': False, 'peerContacts': 0}],
                  'revoked': 'permission-denied', 'streamOwners': 0, 'quarantinedConnections': 0,
                  'deploymentDeleted': True, 'drain': {'restarted': {'reachable': True, 'peerContacts': 1}},
                  'cleanShutdown': True}
        built = {'packageAssembled': True, 'componentDigest': component, 'observationDigest': 'sha256:' + '2' * 64}
        files = {'result/result.json': result, 'artifact/BUILD-COMPLETE.json': built}
        revision = {'releaseDigest': component, 'publicationId': 'one-publication'}
        consumption = {'cpuFuel': '21', 'peakMemoryBytes': '100', 'outboundRequests': 1, 'wallTimeMicros': '48'}
        restarted = result['drain']['restarted']
        restarted.update(resolvedRevision=revision, consumption=consumption)
        for name, ok in (('granted', True), ('alternate-port', False)):
            files['result/' + name + '.json'] = {
                'outcomeKnown': True, 'exitCode': 0, 'result': [ok], 'resolvedRevision': revision,
                'consumption': dict(consumption, outboundRequests=int(ok))}
        observed = cases.typescript(files.__getitem__)[0]
        self.assertEqual(observed['componentDigest'], component)
        self.assertEqual(observed['invocationCosts']['after-restart']['peakGuestBytes'], 100)
        files['result/granted.json']['resolvedRevision'] = dict(revision, publicationId='another-publication')
        with self.assertRaisesRegex(ValueError, 'different invocation or revision'):
            cases.typescript(files.__getitem__)
        files['result/granted.json']['resolvedRevision'] = revision
        built['componentDigest'] = 'sha256:' + '0' * 64
        with self.assertRaisesRegex(ValueError, 'differs from the original assembled build'):
            cases.typescript(files.__getitem__)
        built['componentDigest'] = component
        result['cases'][1]['peerContacts'] = 1
        with self.assertRaisesRegex(ValueError, 'peer, grant or retirement'):
            cases.typescript(files.__getitem__)


if __name__ == '__main__':
    unittest.main()
