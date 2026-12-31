"""Normal captured published Fetch clients; genuine emitted execution required."""
from __future__ import annotations
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import sys
import tempfile
import time

from tools import qualify_typescript_fetch_runtime as base
from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import Process, WorkflowError, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy
from tools.rust_capsule_project import ROOT, fresh, read_file
from tools.standard_http.observations import validate as validate_peer
from tools.standard_http.vectors import DOMAIN, json_bytes

IDENTITIES = (('outside-fetch-alpha', '1.0.0'), ('outside-fetch-delta', '2.4.0'))
CLIENT_OWNER_PROFILE = 'typescript-published-client-owners-v1'
CLIENT_OWNER_LIMITS = {**base.OWNER_LIMITS, 'tasks': 64, 'queuedWork': 64, 'nativeOwners': 256}
VECTORS = (
    ('ky-json', 0, '/conformance/json', 'ky:'),
    ('wretch-json', 1, '/conformance/json', 'wretch:'),
    ('outside-json', 2, '/conformance/json', 'outside:'),
    ('ky-http404-unsupported', 3, '/conformance/status/404', 'ky:unsupported:response-status-text'),
    ('wretch-http404-error', 4, '/conformance/status/404', 'wretch:error:404'),
    ('ky-fresh', 0, '/conformance/json', 'ky:'),
)


def peer_evidence(value):
    validate_peer(value)
    expected = ['domain-json']*3+['http-404']*2+['domain-json']
    require(value['state'] == 'stopped' and value['startedRequests'] == len(expected)
            and value['completedResponseWrites'] == value['acceptedConnections'] == len(expected)
            and value['rejectedRequests'] == value['committedMutations'] == 0
            and [row.get('vector') for row in value['requests']] == expected
            and all(row['role'] == 'primary' for row in value['requests']),
            'published-fetch-exact-peer-contacts')
    return value


def checked_client_result(client, row, expected, name):
    try:
        base.require_result(row, expected, 1)
        return True
    except WorkflowError:
        # The existing redacted operator projection preserves the original
        # failed invocation. No error is reclassified and no request is retried.
        from tools.capsule_invocation_diagnostics import capture
        capture(client,row)
        original=client.evidence/'unexpected-invocation-diagnostics.json'
        if original.is_file():original.rename(client.evidence/('unexpected-'+name+'.json'))
        return False


def require_original_clients(observed, failed):
    expected=['buffered-reader-probe','buffered-json-probe']+[row[0] for row in VECTORS]
    require(not failed and observed==expected,'published-fetch-original-client-outcomes-failed')


def client_owner_configuration(path):
    """One explicit operator profile, independent of package or request identity."""
    value=json.loads(read_file(path))
    require(value['providers']['activationRuntime']['limits']==base.OWNER_LIMITS,
            'published-fetch-client-original-limits')
    value['providers']['activationRuntime']['limits']=dict(CLIENT_OWNER_LIMITS)
    path.write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
    return {'name':CLIENT_OWNER_PROFILE,'limits':dict(CLIENT_OWNER_LIMITS)}


def execute(artifact, native, output):
    output = fresh(output)
    record = {'schemaVersion': 'latent.typescript.published-fetch-execution.v1', 'status': 'in-progress',
              'fullTicketQualification': False, 'cases': [], 'diagnosticOwnerProfile': False}
    stage, expires = 'sign', time.monotonic()+300
    try:
        original = base.build_evidence(artifact)
        record['artifact'] = original
        environment = build_environment(output)
        signed = output/'releases'
        signed_result = run_bounded_result([str(native['capsule_authoring']), 'demo-sign', str(signed), str(artifact)],
            output, environment, timeout_seconds=30, max_output_bytes=65536)
        require(signed_result.returncode == 0, 'published-fetch-signing')
        with tempfile.TemporaryDirectory(prefix='lsf-published-fetch-') as private, \
                owned_cancellation() as cancellation, ExitStack() as cleanup:
            work = Path(private)
            for name in ('client', 'node', 'peer'): (work/name).mkdir(mode=0o700)
            credential = work/'peer/authorization'
            credential.write_text('Bearer '+secrets.token_hex(32), encoding='ascii'); credential.chmod(0o600)
            client = RecordingClient(native['latent'], work/'client', cancellation, expires,
                evidence=output/'controls', invocation_timeout_millis=120000, control_timeout_millis=125000)
            stage = 'peer'
            peer = Process([sys.executable, str(ROOT/'tools/java_standard_http_peer.py'), '--credential', str(credential)],
                work/'peer', environment, cancellation, maximum=65536)
            cleanup.callback(peer.close)
            startup = peer.line(min(expires, time.monotonic()+10))
            config = base.configuration(work/'node', signed, startup, credential)
            record['ownerProfile'] = client_owner_configuration(config)
            record['configurationIdentity'] = file_identity(config)
            stage = 'node'
            node = connect(client, native['latentd'], work/'node', config, 'examples', 1)
            cleanup.callback(node.close)
            probe = Probe(node, file_identity(native['latentd']))
            source = signed/'typescript-fetch'
            stage = 'publication'
            published = client.call('release', 'publish-package', source/'package', '--evidence', source/'evidence/index.json',
                '--operation-id', 'published-fetch-publish', '--expected-generation', '0')
            publication = published['data']['operation']['publication']['id']
            target = deploy(client, source/'deployment.json', publication)
            origin = startup['origins']['primary']
            address = f"http://{origin['host']}:{origin['port']}"
            for phase, selected in (('runtime-denied', None), ('http-denied', 'runtime')):
                stage = phase
                if selected is not None:
                    runtime, authorized = base.grants(client, node, publication, origin)
                    target = deploy(client, source/'deployment.json', publication,
                        generation=str(target['generation']), grants=runtime)
                row = call(client, target, 'typescript-fetch', 'run', [0, address+'/conformance/json'], 'published-fetch-'+phase)
                base.require_denied(row)
                record[phase] = row
                base.retire(client, probe, target, output, phase)
            target = deploy(client, source/'deployment.json', publication,
                generation=str(target['generation']), grants=authorized)
            for name, mode, expected in [('buffered-reader-probe',5,'1|buffered-reader-ready'),
                                         ('buffered-json-probe',6,'1|buffered-json-ready')]:
                stage = name
                row = call(client, target, 'typescript-fetch', 'run', [mode,address+'/conformance/json'],
                    'published-fetch-'+name)
                write_json(output/(name+'.json'), row)
                base.require_result(row,expected,0)
                base.retire(client,probe,target,output,name)
                record['cases'].append(name)
            failed=[]
            for name, mode, path, expected in VECTORS:
                stage = name
                row = call(client, target, 'typescript-fetch', 'run', [mode, address+path], 'published-fetch-'+name)
                write_json(output/(name+'.json'), row)
                if path == '/conformance/json': expected += json_bytes(DOMAIN).decode()
                passed=checked_client_result(client,row,'1|'+expected,name)
                base.retire(client, probe, target, output, name)
                if passed:record['cases'].append(name)
                else:failed.append(name)
                record['failedClientCases']=list(failed)
            delete_all(client, [target['name']])
            stop(client, node)
            record['shutdown'] = stopped_record(node)
            require(record['shutdown']['reaped'] and record['shutdown']['record']['clean'], 'published-fetch-clean-shutdown')
            peer.stop()
            record['peer'] = json.loads(bytes(peer.buffers[0]).splitlines()[0])
            peer_evidence(record['peer'])
            require(peer.owner.finished, 'published-fetch-peer-reaped')
            require_original_clients(record['cases'],failed)
        require(base.build_evidence(artifact) == original, 'published-fetch-built-artifact-changed')
        record.update(status='passed', signedExecution='passed', providerExecution='passed')
        write_json(output/'qualification.json', record)
        return record
    except BaseException:
        record.update(status='failed', stage=stage)
        write_json(output/'FAILED.json', record)
        raise
