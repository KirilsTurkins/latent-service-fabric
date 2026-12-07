"""Qualify one independently authorized, root-relative libfetch follow-up."""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import selectors
import sys
import tempfile
import time
from pathlib import Path

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import c_thread_runtime_node as owner
from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.c_guest.standard_facilities import FETCH_REDIRECT_PROFILE
from tools.phase2_operator_process import require, stopped_record
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import RecordingClient, configure, delete_all, deploy, sample
from tools.rust_capsule_project import ROOT, fresh, read_json, write_json
from tools.standard_http.observations import delta, require_zero_contact, validate
from tools.standard_http.peer import Peer
from tools.standard_http.vectors import head
from tools.static_api.node import policy

# Case, guest operation, first status, expected guest result, observed requests.
CASES = (
    ('missing-grant', 'get', 302, 'permission-denied', 0),
    ('found', 'get', 302, 'body:ok', 2),
    ('temporary-head', 'head', 307, 'head:2', 2),
    ('permanent-with-A', 'get-A', 301, 'body:ok', 2),
    ('permanent-preserve-with-A', 'get-A', 308, 'body:ok', 2),
    ('temporary-with-A', 'get-A', 302, 'redirect-refused', 1),
    ('path-denied', 'get', 302, 'permission-denied', 1),
    ('one-request-budget', 'get', 307, 'budget-exhausted', 1),
    ('absolute-other-origin', 'get', 302, 'redirect-refused', 1),
    ('network-path', 'get', 302, 'redirect-refused', 1),
    ('duplicate-location', 'get', 302, 'invalid-location', 1),
    ('missing-location', 'get', 302, 'redirect-refused', 1),
    ('second-redirect', 'get', 307, 'redirect-refused', 2),
    ('post', 'post', 307, 'redirect-refused', 1),
    ('see-other', 'get', 303, 'redirect-refused', 1),
    ('application-user', 'application-user', 302, 'unsupported-application-credentials', 0),
    ('application-password', 'application-password', 302, 'unsupported-application-credentials', 0),
    ('application-netrc', 'application-netrc', 302, 'unsupported-application-credentials', 0),
    ('application-auth', 'application-auth', 302, 'unsupported-application-credentials', 0),
    ('body-framing', 'post-framed', 307, 'redirect-refused', 1),
    ('fresh', 'get', 302, 'body:ok', 2),
    ('paired-complete', 'paired-read', 200, 'second-then-first-complete', 2),
    ('paired-abandon', 'paired-abandon', 200, 'first-abandoned-second-complete', 2),
    ('paired-one-request', 'paired-read', 200, 'second-refused-first-complete', 1),
    ('limited-memory', 'get', 200, None, 0),
    ('fresh-after-limited-memory', 'get', 200, 'body:ok', 1),
)
FIRST = b'/conformance/redirect'
FINAL = b'/conformance/json'


class RedirectPeer(Peer):
    case = None
    status = 0
    post_framing = None
    response_body = b'ok'

    def _complete_request(self, stream, record):
        path = record.parser.path
        body = record.parser.body
        if self.case == 'body-framing':
            headers = record.parser.headers
            require(body == b'sdk-body' and headers.get(b'content-type') == b'application/octet-stream'
                    and self.post_framing is None, 'c-libfetch-typed-post-original-body')
            content_length = headers.get(b'content-length')
            transfer_encoding = headers.get(b'transfer-encoding')
            require((content_length == b'8' and transfer_encoding is None) or
                    (content_length is None and transfer_encoding == b'chunked'), 'c-libfetch-typed-post-framing')
            self.post_framing = {'bodyBytes': len(body), 'contentType': 'application/octet-stream',
                                 'framing': 'content-length' if content_length is not None else 'chunked'}
        record.observation.update(state='request-complete', bodyBytes=len(body),
                                  bodySha256='sha256:' + hashlib.sha256(body).hexdigest())
        self._event('request-complete', record, bodyBytes=len(body))
        if record.vector.mutation:
            self.mutations += 1
            record.observation['mutationCommitted'] = True
            self._event('mutation-committed', record, total=self.mutations)
        if self.case.startswith('paired-'):
            require(path == FINAL and record.parser.method == b'GET', 'libfetch-pair-authorized-get')
            record.output = head(200, 4)
            record.suffix = b'A\0a\xff' if record.identity == self.first_paired_request else b'B\xffb\0'
            record.phase = 'sending-prefix'
            self._set_events(stream, record, selectors.EVENT_READ | selectors.EVENT_WRITE)
            return
        if path == FINAL and self.case != 'second-redirect':
            record.output = head(200, len(self.response_body)) + (b'' if record.parser.method == b'HEAD' else self.response_body)
        else:
            location = FINAL
            if self.case == 'absolute-other-origin':
                location = self.url('redirect-target').encode('ascii')
            elif self.case == 'network-path':
                location = self.url('redirect-target').removeprefix('http:').encode('ascii')
            elif self.case == 'path-denied':
                location = b'/conformance/body/oversized'
            elif self.case == 'second-redirect' and path == FINAL:
                location = FIRST
            fields = ((b'Location', location),)
            if self.case == 'duplicate-location':
                fields += ((b'Location', FIRST),)
            elif self.case == 'missing-location':
                fields = ()
            # The first response has a body. Its stream owner is closed before
            # opening the second request. HEAD has representation metadata only.
            record.output = head(self.status, 4, headers=fields)
            if record.parser.method != b'HEAD':
                record.output += b'skip'
        record.phase = 'sending'
        self._set_events(stream, record, selectors.EVENT_READ | selectors.EVENT_WRITE)


def install(client, node, target, peer, *, tenant='examples'):
    from tools.resource_tenant_node import SUBJECTS
    require(tenant in SUBJECTS, 'c-redirect-known-tenant')
    primary = tenant == 'examples'
    grants = owner.install(client, node, target, tenant=tenant, subject=SUBJECTS[tenant],
                           provider_service='c-runtime-host' if primary else 'foreign-runtime')
    descriptor, = [v for v in node.startup_record['providers'] if v['capability'] == owner.HTTP
                   and v['tenant'] == tenant]
    require(descriptor['service'] == ('http-host' if primary else 'foreign-http')
            and descriptor['profile'] == 'bounded-streaming-http-identity-v1'
            and descriptor['configurationEpoch'] == '1', 'c-redirect-installed-http-provider')
    policy(client, 'provider-binding', 'http-installed', {'formatVersion': 1, 'tenant': tenant,
        'capability': owner.HTTP, 'providerProfile': descriptor['profile'],
        'configurationDigest': descriptor['configurationDigest'], 'configurationEpoch': 1,
        'restriction': {'operations': []}})
    # The second origin is explicitly authorized for a GET. The selected
    # guest API still refuses to copy a Location with an authority.
    resources = [
        (peer.origin(), ['GET', 'HEAD'], [FIRST.decode(), FINAL.decode()]),
        (peer.origin(), ['POST'], ['/conformance/mutation/pending']),
        (peer.origin('secondary'), ['GET'], ['/conformance/redirect-target']),
    ]
    rules = []
    for index, (origin, methods, paths) in enumerate(resources):
        rules.append({'id': 'libfetch-redirect-' + str(index), 'effect': 'allow',
            'principals': [{'kind': 'administrator', 'subject': SUBJECTS[tenant]}],
            'services': [target['service']], 'publications': [target['publication']],
            'capability': owner.HTTP, 'operations': owner.HTTP_OPS,
            'resources': {'kind': 'http', 'origins': [origin], 'methods': methods,
                          'paths': paths, 'pathPrefixes': []},
            'ceiling': {'operations': 64, 'inputBytes': 65536, 'outputBytes': 262144,
                        'wallTimeMillis': 5000}})
    policy(client, 'policy', 'redirect-allow', {'formatVersion': 1, 'tenant': tenant, 'rules': rules})
    return grants, [*grants, {'capability': owner.HTTP, 'policy': 'redirect-allow'}]


def release_paired_bodies(peer, client, target, case, required):
    gates = sorted(peer.gates(), key=lambda gate: gate.request)
    if len(gates) != required:
        return None
    require(all(gate.phase == 'body' for gate in gates), 'libfetch-pair-original-body-gates')
    usage = owner.usage(client, target, idle=False)['nodeUsage']['counters']
    observed = {key: int(usage[key]) for key in ('io_calls', 'io_streams', 'broker_handles', 'broker_buffer_bytes')}
    require(observed['io_calls'] == observed['io_streams'] == required and
            len(peer.clients) == required and observed['broker_buffer_bytes'] > 0,
            'libfetch-pair-live-provider-owners')
    connections = len(peer.clients)
    for gate in reversed(gates):
        if case != 'paired-abandon' or gate != gates[0]:
            peer.release(gate)
    return {'openPeerConnections': connections, 'bodyGates': len(gates), 'providerCounters': observed}


def cell(client, probe, target, peer, output, scenario, *, activation_prefix='c-redirect-', observe_retirement=owner.retire):
    case, mode, peer.status, expected, contacts = scenario
    peer.case = case
    before = peer.observation()
    validate(before)
    activation = activation_prefix + case.lower()
    post = mode in ('post', 'post-framed')
    paired = mode.startswith('paired-')
    first = 'commit-pending' if post else 'redirect'
    if paired or mode == 'body-hex' or case in ('limited-memory', 'fresh-after-limited-memory'):
        first = 'domain-json'
    if paired:
        peer.first_paired_request = before['acceptedConnections'] + 1
    overlap = None
    invocation = target
    if case in ('one-request-budget', 'paired-one-request'):
        invocation = {**target, 'budget': {**target['budget'], 'outboundRequests': 1}}
    if case == 'limited-memory':
        invocation = {**target, 'budget': {**target['budget'], 'memoryBytes': 2 * 1024 * 1024}}
    process = owner.start_http_call(client, invocation, mode + '\n' + peer.url(first), activation)
    deadline = min(client.deadline, time.monotonic() + 10)
    failed = False
    try:
        while not process.owner.exited():
            client.cancellation.check()
            require(time.monotonic() < deadline, 'c-redirect-invocation-deadline')
            process.drain()
            peer.poll(0.01)
            if paired and overlap is None:
                overlap = release_paired_bodies(peer, client, target, case, contacts)
        row = owner.finish_call(client, process)
        response = row['response']
        require(row['processReaped'] and response['outcomeKnown'], 'c-redirect-original-call-outcome')
        consumption = response['data']['consumption']
        if case == 'limited-memory':
            require(row['exitCode'] == 4 and row['decoded'] is None and response['error']['code'] == 'resource-exhausted'
                    and response['data']['resolvedRevision'] == owner.selected_revision(client, target)
                    and 0 < owner.integer(consumption['peakMemoryBytes']) <= invocation['budget']['memoryBytes']
                    and owner.integer(consumption['outboundRequests']) == 0,
                    'libfetch-original-memory-refusal-before-contact')
        elif case == 'missing-grant':
            require(row['exitCode'] == 4 and row['decoded'] is None
                    and response['error']['code'] == 'permission-denied'
                    and all(owner.integer(consumption[k]) == 0 for k in ('cpuFuel', 'peakMemoryBytes', 'outboundRequests')),
                    'c-redirect-no-grant-no-guest')
        else:
            positive = mode == 'body-hex' or expected in (
                'body:ok', 'head:2', 'second-then-first-complete', 'first-abandoned-second-complete')
            require(row['exitCode'] == (0 if positive else 3)
                    and row['decoded'] == [{'ok' if positive else 'err': expected}],
                    'c-redirect-guest-outcome-' + case)
            require(response['requestDispatched'] and response['data']['resolvedRevision'] == owner.selected_revision(client, target)
                    and 0 < owner.integer(consumption['cpuFuel']) <= target['budget']['cpuFuel']
                    and 0 < owner.integer(consumption['peakMemoryBytes']) <= target['budget']['memoryBytes'],
                    'c-redirect-original-revision-and-budgets')
        while peer.observation()['openConnections']:
            require(time.monotonic() < deadline, 'c-redirect-peer-retirement')
            peer.poll(0.01)
        observed = peer.observation()
        validate(observed)
        change = delta(before, observed)
        write_json(output / ('peer-' + activation + '.json'), change)
        expected_paths = [first, 'domain-json'][:contacts]
        if paired:
            require(overlap is not None, 'libfetch-pair-physical-observation')
            writes = [row['responseBytesWritten'] for row in change['requests']]
            header_bytes = len(head(200, 4))
            expected_writes = [header_bytes + 4] * contacts
            if case == 'paired-abandon':
                expected_writes[0] = header_bytes
            require(writes == expected_writes, 'libfetch-pair-original-response-bytes')
        method = 'HEAD' if mode == 'head' else 'POST' if post else 'GET'
        require(change['acceptedConnections'] == change['startedRequests'] == contacts
                and [q['vector'] for q in change['requests']] == expected_paths
                and all(q['role'] == 'primary' and q['method'] == method and q['authorizationPresent']
                        and not q['cookiePresent'] and not q['proxyAuthorizationPresent'] for q in change['requests'])
                and change['committedMutations'] == int(post)
                and change['connectionBoundRejections'] == change['rejectedRequests'] == 0,
                'c-redirect-exact-authenticated-peer-contacts-' + case)
        require(owner.integer(consumption['outboundRequests']) == contacts, 'c-redirect-separate-request-budget-' + case)
        retirement = observe_retirement(client, probe, target, output, activation)
        peer.poll(0.03)
        require_zero_contact(observed, peer.observation())
        return {'case': case, 'method': method, 'exitCode': row['exitCode'], 'decoded': row['decoded'],
                'consumption': consumption, 'invocationMemoryLimit': invocation['budget']['memoryBytes'], 'revision': response['data'].get('resolvedRevision'),
                'peer': change, 'retirement': retirement, **({'responseOwners': overlap} if paired else {})}
    except BaseException:
        failed = True
        write_json(output / ('failed-peer-' + activation + '.json'), peer.observation())
        raise
    finally:
        owner.close_call(process, primary_failure=failed)


def run(artifact, native, output):
    output = fresh(output)
    component = file_identity(artifact / 'component.wasm', 8 * 1024**2)
    binary_ids = {name: file_identity(path) for name, path in native.items()}
    commands = Commands(ROOT, fresh(output / 'commands'), build_environment(output), deadline_seconds=240,
                        command_seconds=60)
    signed = output / 'signed'
    commands.run('sign-redirect-component', native['capsule_authoring'], 'demo-sign', signed, artifact)
    release, = read_json(signed / 'release-set.json')['releases']
    require(release['componentDigest'] == component['sha256'], 'c-redirect-signed-component')
    record = {'schemaVersion': 'latent.c.libfetch-relative-redirect.v1', 'runtimeProfile': FETCH_REDIRECT_PROFILE,
              'component': component, 'native': binary_ids, 'cases': [], 'status': 'incomplete'}
    try:
        with owned_cancellation() as cancellation, tempfile.TemporaryDirectory(prefix='lsf-c-redirect-') as name, \
                owner.owned_cleanup(record) as cleanup:
            work = Path(name)
            for part in ('client', 'node', 'credentials'):
                (work / part).mkdir(mode=0o700)
            secret = b'Bearer ' + secrets.token_hex(32).encode('ascii')
            credential = work / 'credentials/peer'
            credential.write_bytes(secret)
            credential.chmod(0o600)
            peer = RedirectPeer(secret, maximum_seconds=240)
            cleanup.callback(peer.close)
            client = RecordingClient(native['latent'], work / 'client', cancellation, commands.deadline,
                                     evidence=output / 'controls')
            config, settings = configure(work / 'node', signed, peer.origin()['port'], language='c')
            owner.configure_http(settings, read_json(artifact / 'capsule.json'), peer, credential)
            provider = settings['providers']['httpStreaming']['configuration']
            require(provider['limits']['maximumRedirects'] == 0 and
                    all(d['redirectDestinations'] == [] for d in provider['destinations']), 'c-redirect-no-host-follow')
            config.write_text(json.dumps(settings), encoding='utf-8')
            node = connect(client, native['latentd'], work / 'node', config, 'examples', 0)
            cleanup.callback(node.close)
            probe = Probe(node, binary_ids['latentd'])
            source = signed / owner.SERVICE
            publication = client.call('release', 'publish-package', source / 'package',
                '--evidence', source / 'evidence/index.json', '--operation-id', 'c-redirect-publish',
                '--expected-generation', '0')
            require(publication['outcomeKnown'] and publication['data']['release']['digest'] == component['sha256'],
                    'c-redirect-signed-publication')
            deployment = source / 'deployment.json'
            target = deploy(client, deployment, publication['data']['operation']['publication']['id'])
            require(not target['grants'], 'c-redirect-no-ambient-grants')
            runtime, all_grants = install(client, node, target, peer)
            for grants, cases in ((runtime, CASES[:1]), (all_grants, CASES[1:])):
                target = deploy(client, deployment, target['publication'], generation=str(target['generation']),
                                grants=grants)
                require(target['grants'] == grants, 'c-redirect-explicit-installed-grants')
                for case in cases:
                    record['cases'].append(cell(client, probe, target, peer, output, case))
            # Both simultaneous replies must carry their own live broker buffer credit.
            buffers = {row['case']: row['responseOwners']['providerCounters']['broker_buffer_bytes']
                       for row in record['cases'] if 'responseOwners' in row}
            require(min(buffers['paired-complete'], buffers['paired-abandon']) >= 2 * buffers['paired-one-request'],
                    'libfetch-pair-original-buffer-credit')
            delete_all(client, [target['name']])
            sample(client, probe, 'after-redirect-deletes', 0)
            stop(client, node)
            record['shutdown'] = stopped_record(node)
            end = peer.close()
            validate(end)
            require(end['openConnections'] == end['listeningOrigins'] == 0 and
                    end['startedRequests'] == sum(c[4] for c in CASES), 'c-redirect-signed-complete-contact-total')
            require(peer.post_framing is not None, 'c-libfetch-typed-framing-observed')
            record['postFraming'] = peer.post_framing
            record['peer'] = {'requests': end['startedRequests'], 'alternate': sum(r['role'] == 'secondary' for r in end['requests']),
                              'mutations': end['committedMutations'], 'openAfterStop': end['openConnections']}
            cancellation.check()
        require(file_identity(artifact / 'component.wasm', 8 * 1024**2) == component
                and {n: file_identity(p) for n, p in native.items()} == binary_ids, 'c-redirect-original-inputs')
        record['status'] = 'passed'
        write_json(output / 'signed.json', record)
        return record
    except BaseException:
        record['status'] = 'failed'
        write_json(output / 'FAILED.json', record)
        raise


def build(project, output, native, installed):
    from tools import c_capsule_build, c_thread_runtime_fixture as fixture
    project = fixture.prepare_http(project)
    (project / 'src/main.c').write_bytes((ROOT / 'sdk/c-guest/runtime-fixtures/libfetch/redirect-probe.c').read_bytes())
    manifest = project / 'capsule-project.json'
    values = read_json(manifest)
    values['runtimeProfile'] = FETCH_REDIRECT_PROFILE
    manifest.write_text(json.dumps(values), encoding='utf-8')
    c_capsule_build.build(project, output, native['capsule_contracts'], native['package'],
                          'https://github.com/KirilsTurkins/latent-service-fabric', installed=installed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('output', 'native', 'zig', 'wit-bindgen', 'wasm-tools'):
        parser.add_argument('--' + argument, type=Path, required=True)
    args = parser.parse_args()
    output = fresh(args.output.absolute())
    native = {n: args.native.resolve() / n for n in ('latent', 'latentd', 'capsule_contracts', 'package', 'capsule_authoring')}
    installed = {n: getattr(args, n.replace('-', '_')).resolve(strict=True) for n in ('zig', 'wit-bindgen', 'wasm-tools')}
    build(output / 'project', output / 'build', native, installed)
    run(output / 'build', native, output / 'node')
    from tools import c_http_body_tenants
    c_http_body_tenants.run(output / 'build', native, output / 'tenants')
