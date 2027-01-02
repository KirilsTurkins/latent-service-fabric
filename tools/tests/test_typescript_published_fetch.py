"""Source/receipt refusals; these do not replace actual native qualification."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import socket
import time
import unittest

from tools import qualify_typescript_published_fetch as qualify
from tools import typescript_published_fetch_fixture as fixture
from tools.phase2_operator_process import WorkflowError
from tools.standard_http.peer import Peer


class PublishedFetchTests(unittest.TestCase):
    def test_named_client_profile_preserves_native_request_and_all_other_settings(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'config.json'
            original={'providers':{'activationRuntime':{'limits':dict(qualify.base.OWNER_LIMITS)}},
                'budgetProfile':{'maximumOutboundRequests':1},'execution':{'maximumWallTimeMillis':120000}}
            path.write_text(json.dumps(original))
            selected=qualify.client_owner_configuration(path)
            self.assertEqual(selected,{'name':'typescript-published-client-owners-v1',
                'limits':{**qualify.base.OWNER_LIMITS,'tasks':64,'queuedWork':64,'nativeOwners':256}})
            actual=json.loads(path.read_bytes())
            self.assertEqual(actual['providers']['activationRuntime']['limits']['nativeOwners'],256)
            actual['providers']['activationRuntime']['limits']=dict(qualify.base.OWNER_LIMITS)
            self.assertEqual(actual,original)
            before=path.read_bytes()
            with self.assertRaisesRegex(WorkflowError,'client-original-limits'):
                qualify.client_owner_configuration(path)
            self.assertEqual(path.read_bytes(),before)
        self.assertEqual(qualify.base.OWNER_LIMITS['tasks'],16)
        self.assertEqual(qualify.base.OWNER_LIMITS['queuedWork'],16)

    def test_failed_client_is_recorded_as_failure_and_never_relabelled_success(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temporary:
            client=type('Client',(),{'evidence':Path(temporary)})()
            row={'exitCode':4,'decoded':None}
            with patch('tools.capsule_invocation_diagnostics.capture') as capture:
                self.assertIs(qualify.checked_client_result(client,row,'1|ky:expected','ky-json'),False)
                capture.assert_called_once_with(client,row)
            expected=['buffered-reader-probe','buffered-json-probe']+[row[0] for row in qualify.VECTORS]
            qualify.require_original_clients(expected,[])
            with self.assertRaises(WorkflowError):qualify.require_original_clients(expected,['ky-json'])
            with self.assertRaises(WorkflowError):qualify.require_original_clients(expected[:-1],[])

    def test_reader_probes_and_closed_diagnostics_cannot_replace_client_success(self):
        self.assertIn(b"mode === 5",fixture.MAIN)
        self.assertIn(b"mode === 6",fixture.MAIN)
        self.assertIn(b"catch (error) { return diagnostic(error); }",fixture.MAIN)
        self.assertIn(b"labels.get(error.message) ?? 'unknown'",fixture.MAIN)
        self.assertNotIn(b'${error.message}',fixture.MAIN)
        self.assertEqual(qualify.VECTORS[0],('ky-json',0,'/conformance/json','ky:'))

    def test_caller_uses_original_global_clients_and_original_world_limits(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = fixture.project(Path(temporary)/'project', 'outside-fetch-alpha')
            value = json.loads((app/'capsule-project.json').read_bytes())
            self.assertEqual(value['world'], 'examples:typescript-fetch/service@1.0.0')
            self.assertEqual(value['limits']['outboundRequests'], 1)
            self.assertEqual(value['limits']['memoryBytes'], 134217728)
            self.assertEqual(value['limits']['wallTimeLimitMillis'], 120000)
            caller = (app/'src/default-client.ts').read_text()
            self.assertIn("import ky, {HTTPError} from 'ky'", caller)
            self.assertIn("import wretch from 'wretch'", caller)
            self.assertIn("await ky.get(url).json()", caller)
            self.assertIn("await wretch(url).get().json()", caller)
            self.assertNotRegex(caller, r'\bfetch\s*:\s*(?:[a-zA-Z_({])')
            self.assertIn("from 'outside-fetch-alpha'", caller)
            self.assertNotIn('latent:', caller)

    def test_outside_identity_cannot_escape_its_owned_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index, name in enumerate(('merchant-price-card', '@ledger-coop/receipt-card')):
                app = fixture.project(root/f'project-{index}', name)
                self.assertIn(f"from '{name}'", (app/'src/default-client.ts').read_text())
            for name in ('../escape', 'outside-fetch-../escape', 'unscoped/child', '@scope/..', 'x'*215):
                with self.subTest(name=name), self.assertRaises(WorkflowError):
                    fixture.project(Path(temporary)/'never-created', name)

    def test_private_source_is_transitive_ordinary_fetch_client_and_variants_differ(self):
        self.assertIn(b"import wretch from 'wretch'", fixture.PRIVATE)
        self.assertIn(b'return await wretch(url).get().json()', fixture.PRIVATE)
        self.assertNotIn(b'fetch: ', fixture.PRIVATE)
        self.assertEqual(len(set(qualify.IDENTITIES)), 2)
        self.assertEqual(len({name for name, _version in qualify.IDENTITIES}), 2)
        self.assertEqual(len({version for _name, version in qualify.IDENTITIES}), 2)
        self.assertEqual(fixture.PACKAGES, {'ky':'2.2.0','wretch':'3.0.9'})

    def test_default_error_helper_unsupported_is_never_claimed_as_http_error_qualification(self):
        errors = [row for row in qualify.VECTORS if row[2].endswith('/404')]
        self.assertEqual(len(errors), 2)
        self.assertEqual(errors[0], ('ky-http404-unsupported',3,'/conformance/status/404','ky:unsupported:response-status-text'))
        self.assertEqual(errors[1], ('wretch-http404-error',4,'/conformance/status/404','wretch:error:404'))
        self.assertIn("error.message === 'lsf-fetch-buffered-v1:unsupported:response-status-text'", fixture.CLIENT)
        self.assertNotIn('throwHttpErrors: false', fixture.CLIENT)
        self.assertNotIn('ignoreResponseError: true', fixture.CLIENT)

    def test_peer_requires_all_six_exact_authorized_contacts(self):
        self.assertEqual([row[1] for row in qualify.VECTORS], [0,1,2,3,4,0])
        credential = b'Bearer '+b'0'*64
        with closing(Peer(credential, maximum_seconds=10)) as peer:
            origin = peer.origin('primary')
            for _name, _mode, path, _expected in qualify.VECTORS:
                with socket.create_connection((origin['host'], origin['port']), timeout=2) as connection:
                    host = f"127.0.0.1:{origin['port']}".encode()
                    connection.sendall(b'GET '+path.encode()+b' HTTP/1.1\r\nHost: '+host+
                                       b'\r\nAuthorization: '+credential+b'\r\n\r\n')
                    connection.setblocking(False)
                    deadline, received = time.monotonic()+2, b''
                    while True:
                        peer.poll(.001)
                        try: chunk = connection.recv(4096)
                        except BlockingIOError: chunk = None
                        if chunk == b'': break
                        if chunk is not None: received += chunk
                        self.assertLess(time.monotonic(),deadline)
                    self.assertTrue(received.startswith(b'HTTP/1.1 '))
            peer.close()
            observation=peer.observation()
        self.assertEqual(qualify.peer_evidence(observation),observation)
        for key, value in (('startedRequests',7),('committedMutations',1),('openConnections',1)):
            with self.subTest(key=key), self.assertRaises((ValueError,WorkflowError)):
                qualify.peer_evidence(dict(observation,**{key:value}))


if __name__ == '__main__':
    unittest.main()
