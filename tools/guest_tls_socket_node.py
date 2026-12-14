"""Admit signed guest TLS clients and run direct, STARTTLS and hostname-verification exchanges."""
from contextlib import ExitStack, contextmanager
from pathlib import Path
import hashlib
import socket
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time

from tools import qualify_java_standard_socket as sockets, resource_tenant_node as tenants
from tools.build_process_signals import owned_cancellation
from tools.java_checkpoint_gc_fixture import ACTIVATION, CLOCKS
from tools.installed_smtp_rotation import original_stream_operations
from tools.java_http_release_preparation import prepare
from tools.java_resource_runtime_node import OPERATIONS, _grant
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.rust_capsule_node import AuditPageRecordingClient, TenantJournalReader, delete_all, deploy
from tools.rust_capsule_project import fresh
from tools.run_oci_registry_tests import tls_certificates

HOST = 'mail.capsule.test'
RANDOM = 'latent:random/random@0.1.0'
CASES = (('direct', HOST, 'TLSv1.3:pong'), ('starttls', HOST, 'TLSv1.2:pong'),
         ('starttls', 'other.capsule.test', 'TLS peer rejected'),
         ('direct', HOST, 'TLS peer rejected'), ('direct', HOST, 'TLSv1.3:pong'))
REPLACEMENT = 3


def _identity(pki):
    def fingerprint(name):
        der = ssl.PEM_cert_to_DER_cert((pki / name).read_text(encoding='ascii'))
        return 'sha256:' + hashlib.sha256(der).hexdigest()

    return {'root': fingerprint('ca.pem'), 'leaf': fingerprint('server.pem')}


def issuer_contexts(pki):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pki / 'server.pem', pki / 'server.key')
    with tempfile.TemporaryDirectory(prefix='lsf-other-issuer-') as name:
        other = Path(name)
        tls_certificates(other, dns_names=(HOST,))
        replacement = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        replacement.load_cert_chain(other / 'server.pem', other / 'server.key')
        trusted, alternate = _identity(pki), _identity(other)
        require(all(trusted[key] != alternate[key] for key in trusted), 'tls-duplicate-peer-identity')
    return context, replacement, trusted, alternate


@contextmanager
def peer(pki):
    context, replacement, trusted, alternate = issuer_contexts(pki)
    presented = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(8)
            # The stock and signed clients each run the same sequential series.
            # Pick the chain before any I/O. Extra connections fail the final trace.
            changed = len(presented) % len(CASES) == REPLACEMENT
            selected = replacement if changed else context
            try:
                if self.request.recv(1, socket.MSG_PEEK) != b'\x16':
                    plain = self.request.makefile('rb', buffering=0)
                    with plain:
                        if plain.readline(32) != b'STARTTLS\n': return
                    self.request.sendall(b'OK\n')
                presented.append((alternate if changed else trusted)['leaf'])
                with selected.wrap_socket(self.request, server_side=True) as channel:
                    with channel.makefile('rb') as incoming:
                        if incoming.readline(32) == b'ping\n':
                            channel.sendall(b'pong\n')
                            self.server.exchanges.append(channel.version())
                    channel.unwrap().close()
            except (ssl.SSLError, ConnectionError):
                pass  # Failed verification terminates before application data.

    with loopback(Handler) as listener:
        listener[1].trust = {'trusted': trusted, 'alternate': alternate, 'presented': presented}
        yield listener


class Exchanges(list):
    """Keep accepted connections distinct from completed application exchanges."""
    def __init__(self, listener):
        super().__init__()
        self.listener = listener
        self.accepted = 0


class LoopbackServer(socketserver.ThreadingTCPServer):
    def get_request(self):
        request = super().get_request()
        self.exchanges.accepted += 1
        return request


@contextmanager
def loopback(handler):
    with LoopbackServer(('127.0.0.1', 0), handler) as server:
        server.daemon_threads = True
        server.exchanges = Exchanges(server.socket)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_address[1], server.exchanges
        finally:
            server.shutdown()
            worker.join(5)


class GuestControlClient(AuditPageRecordingClient):
    """Keep the original management failure even when its installation is temporary."""

    def __init__(self, *args, failure_path, **kwargs):
        super().__init__(*args, **kwargs)
        self.failure_path = failure_path

    def _record_control_result(self, arguments, value):
        super()._record_control_result(arguments, value)
        # Creating a deployment starts with a successful absence check.
        creating = (value['category'] == 'not-found' and value['command'] == 'deployment get'
                    and '--operation-snapshot' in arguments)
        if value['category'] != 'success' and not creating and not self.failure_path.exists():
            failure = value.get('error') or {}
            write_json(self.failure_path, {
                'category': value['category'], 'command': value['command'],
                'code': failure.get('code'), 'outcomeKnown': value['outcomeKnown'],
                'requestDispatched': value['requestDispatched'], 'attempt': self.calls,
            })


def _signed_installation(work, preparation, output, cancel, cli, binary, signed, package, manifest, capsule,
                         component, service, port, language, hostname, connect_host, indexed_cases, invoke,
                         recovery_artifact, exchanges):
    with ExitStack() as owners:
        directory = work / 'node'
        mail = language == 'typescript' and any(case[0] == 'smtp' for _, case in indexed_cases)
        java_mail = language == 'java' and any(case[0] == 'smtp-send' for _, case in indexed_cases)
        # The original connect call's grant bounds the entire socket lifetime.
        # Match it to the SMTP provider window while retaining the two-second
        # idle limit and the same byte and operation caps as a single TLS ping.
        config, endpoint = sockets.installed(directory, signed, binary, port, capsule,
                                            service, hostname=hostname, transfer_bytes=16384, tls_peer=HOST,
                                            language=language, smtp_delivery=mail, java_mail=java_mail,
                                            managed_recovery=language == 'dotnet' and recovery_artifact is not None)
        client = GuestControlClient(cli, work, cancel, time.monotonic() + 400,
            failure_path=output / ('case-' + str(indexed_cases[0][0]) + '-control.json'),
            evidence=work / 'controls', invocation_timeout_millis=120000, control_timeout_millis=15000)
        node = connect(client, binary, directory, config, 'examples', 0)
        owners.callback(node.close)
        if language == 'typescript' or java_mail:
            document = read_json(client.config)
            limit = read_json(config)['limits']['maximumComponentBytes']
            document['profiles'][0]['limits'] = {'maximumComponentBytes': limit}
            client.config = work / 'component-client.json'
            write_json(client.config, document)
        release = client.call('release', 'publish-package', package / 'package', '--evidence', package / 'evidence/index.json',
                              '--operation-id', 'guest-tls-publish', '--expected-generation', '0')
        require(release['data']['release']['digest'] == component, 'guest-tls-signed-package')
        publication = release['data']['operation']['publication']['id']
        prepare(client, publication, 'examples', component, preparation)
        target = deploy(client, manifest, publication)
        foreign = None
        if recovery_artifact is not None:
            args = (client, node, work, preparation, signed, recovery_artifact,
                    {'component': component, 'publication': publication})
            if language == 'dotnet':
                from tools.dotnet_socket_tenant_recovery import ManagedResource
                foreign = ManagedResource(*args, [exchanges.listener])
            elif language == 'typescript':
                from tools.typescript_socket_tenant_recovery import TimerService
                foreign = TimerService(*args)
            else:
                foreign = sockets.recovery.JavaResourceService(*args)
        for clock in CLOCKS:
            name, profile, kind, operations = tenants.PROFILES[clock]
            target = _grant(client, node, manifest, publication, target, 'examples', capability=clock,
                            name=name, profile=profile, kind=kind, operations=operations, service='runtime-host')
        # NativeAOT seeds the CLR through bytes and fills its cryptographic buffers through u64-value.
        # Nodemailer draws Math.random() to select even a single numeric
        # address. Its MIME boundaries and connection ID use randomBytes.
        random_operations = ('bytes', 'u64-value') if language == 'dotnet' or mail else ('bytes',)
        target = _grant(client, node, manifest, publication, target, 'examples', capability=RANDOM, name='random',
                        profile='system-random-v1', kind='random', operations=random_operations, service='runtime-host')
        if any(row['contract'] == ACTIVATION for row in capsule['imports']):
            target = _grant(client, node, manifest, publication, target, 'examples', capability=ACTIVATION,
                            name='activation', profile='activation-owned-v1', kind='clock', operations=OPERATIONS,
                            service='activation-host')
        host = connect_host
        grant_args = sockets.operator_arguments(client, work, node, {**endpoint, 'host': host}, publication,
                                                service, hostname=hostname, smtp_delivery=mail)
        grant = sockets.operator('grant', grant_args)
        target = deploy(client, manifest, publication, grants=[*target['grants'], grant], generation=str(target['generation']))
        journal_records = read_json(config)['audit']['records']
        rows = []
        for i, (mode, name, expected) in indexed_cases:
            start = time.time_ns() // 1_000_000
            row, passed = invoke(client, target, i, mode, host, name, port, expected)
            write_json(output / ('case-' + str(i) + '.json'), row)
            if mail:
                limits = read_json(config)['providers']['outboundStreams']['configuration']['limits']
                write_json(output / 'case-smtp-budget.json', {'connection': limits, 'grant': sockets.SMTP_BUDGET,
                    'component': capsule['execution']['limits']})
            if not passed:
                journal = original_stream_operations(TenantJournalReader(client, work / 'journal', journal_records),
                    row['activation'], start, time.time_ns() // 1_000_000 + 1,
                    operations=sockets.stream.NAMED_OPERATIONS, page_size=128, record_limit=journal_records)
                write_json(output / ('case-' + str(i) + '-journal.json'), journal)
            require(passed, 'guest-tls-' + mode + '-' + str(i))
            # Each independent exchange starts with the previous activation and
            # its durable stream outcomes retired, including a failed handshake.
            idle = tenants.provider_idle(client, target)
            if foreign is not None and expected == 'TLS peer rejected':
                foreign.after_tls_rejection(exchanges)
            if language == 'typescript':
                sockets.audit_cleanup_ready(client)
                counters = idle['counters']
                write_json(output / ('case-' + str(i) + '-usage.json'), {
                    'journalCapacity': journal_records,
                    'retainedRecords': int(counters['audit_retained_records']),
                    'retainedBytes': int(counters['audit_retained_bytes']),
                    'streamOwners': int(counters['stream_owners']),
                })
            rows.append(expected)
        recovery = foreign.finish() if foreign is not None else None
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'guest-tls-node-shutdown')
        return rows, recovery


def execute(artifact, native, pki, output, *, language, reference_name, reference, invoke, hostname, connect_host=HOST,
            cases=CASES, peer_factory=peer, volatile_installations=False, expected_exchanges=('TLSv1.3', 'TLSv1.2'),
            recovery_artifact=None):
    output = fresh(output)
    component = sockets.identity(artifact / 'component.wasm')
    if language == 'typescript' or (language == 'java' and any(case[0] == 'smtp-send' for case in cases)):
        size = (artifact / 'component.wasm').stat().st_size
        write_json(output / 'case-component.json', {'componentDigest': component, 'componentBytes': size})
        require(size <= 32 * 1024 * 1024, language + '-mail-component-envelope')
    cli, binary, signer = (native / name for name in ('latent', 'latentd', 'capsule_authoring'))
    with tempfile.TemporaryDirectory(prefix='lsf-signed-tls-') as name, owned_cancellation() as cancel, ExitStack() as owners:
        work = Path(name)
        port, exchanges = owners.enter_context(peer_factory(pki))
        challenge = hasattr(exchanges, 'trust')
        stock = reference(work, port)
        mail = language == 'typescript' and 'smtp-delivered' in expected_exchanges
        if mail:
            require(exchanges == list(expected_exchanges), 'stock-smtp-single-delivery')
        signed = work / 'signed'
        if recovery_artifact is None:
            signing = ['demo-sign-neutral-resources', signed, artifact]
        else:
            require(language in ('java', 'dotnet', 'typescript') and challenge and len(cases) == len(CASES)
                    and [row[2] == 'TLS peer rejected' for row in cases] == [False, False, True, True, False],
                    'tls-recovery-profile')
            signing = ['fixture-sign-client-and-recovery', signed, artifact, recovery_artifact]
        subprocess.run([signer, *signing], check=True, capture_output=True, timeout=90)
        name = read_json(artifact / 'deployment.json')['metadata']['name']
        package = signed / name
        deployment = read_json(package / 'deployment.json')
        if recovery_artifact is None:
            require(deployment['metadata'].get('tenant') is None and deployment['spec']['service'] == name
                    and deployment['spec']['grants'] == [], 'guest-tls-neutral-deployment')
            deployment['metadata'].update(tenant='examples', name='resource-examples')
        else:
            require(deployment == read_json(artifact / 'deployment.json') and deployment['spec']['grants'] == []
                    and deployment['spec']['service'] == 'examples/' + name, 'tls-original-deployment')
        manifest = work / 'deployment.json'
        write_json(manifest, deployment)
        service = deployment['spec']['service']
        cases = tuple(enumerate(cases))
        # A JS handshake produces thousands of audited runtime operations.
        # Isolate the protocol test from runner filesystem latency without
        # disabling a journal operation.
        # The separate stream lifecycle run uses normal persistent storage.
        installations = work
        if volatile_installations:
            require(language == 'typescript', 'guest-tls-volatile-installation-profile')
            installations = Path(owners.enter_context(
                tempfile.TemporaryDirectory(prefix='lsf-tls-node-', dir='/dev/shm')))
        if language == 'typescript':
            groups = [(case,) for case in cases]
        elif challenge:
            groups = [cases[:REPLACEMENT], cases[REPLACEMENT:]]
        else:
            groups = [cases]
        rows = []
        capsule = read_json(artifact / 'capsule.json')
        recoveries = []
        for index, group in enumerate(groups):
            installation = fresh(installations / ('installation-' + str(index)))
            preparation = fresh(output / ('installation-' + str(index))) if len(groups) > 1 else output
            # The JS cases have separate journals. Recover on the same node
            # as the failed handshake, before this installation is closed.
            second = recovery_artifact if any(case[2] == 'TLS peer rejected' for _, case in group) else None
            observed, recovered = _signed_installation(installation, preparation, output, cancel, cli, binary, signed,
                package, manifest, capsule, component, service, port, language, hostname, connect_host, group,
                invoke, second, exchanges)
            if recovered is not None:
                recoveries.append(recovered)
            rows.extend(observed)
        if challenge:
            expected_exchanges = (*expected_exchanges, 'TLSv1.3')
            require(exchanges.accepted == len(exchanges.trust['presented']) == 2 * len(CASES), 'tls-no-replay')
        require(exchanges == list(expected_exchanges) * 2, 'guest-peer-application-records')
    result = {'component': component, reference_name: stock, 'signedComponent': rows}
    if challenge:
        result['trustChallenge'] = exchanges.trust
    if recovery_artifact is not None:
        count = 4 if language == 'dotnet' else 3
        require(len(recoveries) == 2 and all(len(r['cases']) == count for r in recoveries), 'tls-both-recoveries')
        for key, recovery in zip(('foreignRecovery', 'untrustedPeerRecovery'), recoveries):
            result[key] = {**recovery, 'peerConnections': exchanges.accepted, 'cleanShutdown': True}
    if mail:
        result['budget'] = read_json(output / 'case-smtp-budget.json')
        result['peer'] = {'stock': exchanges[:len(expected_exchanges)], 'signed': exchanges[len(expected_exchanges):]}
        result['usage'] = read_json(output / 'case-0-usage.json')
    if volatile_installations:
        result['nodeStorage'] = {'kind': 'volatile-linux-shm', 'durabilityQualified': False}
    write_json(output / 'result.json', result)
    return result
