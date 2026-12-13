"""Signed upstream libcurl and copied C IPv4 addresses on the opted-in stream node."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import re
import select
import socket
import subprocess
import tempfile
import time

from tools.c_guest import threading
from tools import c_libcurl_smtp
from tools import c_thread_runtime_node, outbound_stream_operator as stream, qualify_c_stream_authority as authority
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import audit_cleanup_ready
from tools.harbor_registry.dns import Fixture as DnsFixture
from tools.java_http_release_preparation import prepare
from tools.phase2_operator_process import require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.qualify_c_libcurl import http_exchange, stream_operator
from tools.qualify_resource_tenants import client_for_foreign, signed_inputs
from tools.resource_tenant_node import FOREIGN_TOKEN, SUBJECTS, require_denied_before_guest, scoped_deployment
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, finish_call, selected_revision, start_call
from tools.rust_capsule_project import read_json


def pending_lookup(dns, operator, deployment, peers):
    """Keep the original A reply private until the authenticated node snapshot returns."""
    try:
        require(dns.received.wait(10) and dns.count == 1, 'named-ipv4-no-first-query')
        node = operator.inspect(deployment)['nodeUsage']
        keys = ('stream_occupied_slots', 'stream_owners', 'stream_opening_owners', 'stream_connections')
        counts = {key: int(node['counters'][key]) for key in keys}
        require(node['scope'] == 'node' and not node['unavailable']
                and list(counts.values()) == [1, 1, 1, 0]
                and int(node['streamQuarantinedConnections']) == 0
                and not select.select(peers, [], [], 0)[0], 'named-ipv4-pending-opening')
        return counts
    finally:
        dns.release.set()


def copied_connections(listeners):
    seen = []
    for expected in (b'B', b'A'):
        ready, _, _ = select.select(listeners, [], [], 10)
        require(ready == [listeners[0]], 'named-ipv4-copy-target')
        connection, _ = listeners[0].accept()
        with connection:
            connection.settimeout(4)
            require(connection.recv(16) == expected and connection.recv(1) == b'', 'named-ipv4-copy-sequence')
            seen.append(expected.decode())
    return {'copiedAddresses': seen, 'contacts': len(seen)}


def audit_usage(client):
    entries = client.call('node', 'get', NODE_ID)['data']['inventory']['topology']['entries']
    journal, = [entry['attributes'] for entry in entries if entry['kind'] == 'store' and entry['name'] == 'audit-journal']
    return {key: int(journal[key]) for key in ('maximumRecords', 'audit_retained_records', 'audit_unknown_outcomes',
                                               'audit_reserved_records', 'audit_node_metadata_maximum_bytes')}


def record_tls_failure(client, row, peer, output):
    from tools.installed_smtp_rotation import original_stream_operations

    report = {}
    observations = {
        'peer': lambda: peer.result(timeout=12),
        'audit': lambda: audit_usage(client),
        'stream': lambda: original_stream_operations(client, row['activation'], row['startedAtUnixMillis'],
            time.time_ns() // 1_000_000 + 1, operations=stream.NAMED_OPERATIONS, max_pages=48),
    }
    for key, observe in observations.items():
        try:
            report[key] = observe()
        except Exception as error:
            reason = str(error)
            report[key] = {'error': reason if re.fullmatch(r'(?:smtp-starttls|libcurl-smtp|c-libcurl-https-response|c-libcurl-response)-[a-z-]+', reason)
                           else type(error).__name__}
    write_json(output / 'controls' / (row['activation'] + '-diagnostics.json'), report)


RECOVERY_CASES = {
    'starttls': ('starttls-not-offered', 'starttls-refused', 'starttls-wrong-root',
                 'starttls-wrong-pin', 'starttls-reply-lost'),
    'https-responses': ('https-http-error', 'https-truncated-body', 'https-truncated-tls',
                        'https-callback-refusal', 'https-redirect-denied'),
}


def execute_named(artifact: Path, native: Path, output: Path, *, tls_materials=None, recovery_artifact=None) -> dict:
    primary = named_node(artifact, native, output, tls_materials=tls_materials, suite='baseline')
    if tls_materials is None:
        return primary
    # Each complete conversation has its own installed grant and bounded journal.
    # Preserve the order of the lost SMTP reply and the fresh delivery on their original node.
    for suite, key in (('starttls', 'starttlsNode'), ('https-responses', 'httpsResponseNode'),
                       ('https-pool', 'httpsPoolNode'), ('https-cookies', 'httpsCookieNode')):
        destination = output / suite
        destination.mkdir(mode=0o700)
        selected = named_node(artifact, native, destination, tls_materials=tls_materials, suite=suite,
                              recovery_artifact=recovery_artifact if suite in RECOVERY_CASES else None)
        require(primary['component'] == selected['component']
                and primary['compilerObservation'] == selected['compilerObservation']
                and primary['cleanShutdown'] and selected['cleanShutdown'], 'named-curl-identical-admitted-component')
        controls = {suite + '-missing-grant', suite + '-revoked'}
        verified = [row for row in selected['cases'] if row['case'] not in controls]
        index = next(i for i, row in enumerate(primary['cases']) if row['case'] == 'issue-reference')
        primary['cases'][index:index] = verified
        primary['allowedContacts'] += selected['allowedContacts']
        primary['alternateContacts'] += selected['alternateContacts']
        primary[key] = {field: selected[field] for field in ('component', 'publication', 'packagingObservation',
                                                              'audit', 'cleanShutdown')}
        primary[key]['cases'] = [row['case'] for row in verified]
        if 'foreignRecovery' in selected:
            primary[key]['foreignRecovery'] = selected['foreignRecovery']
            primary[key]['status'] = selected['status']
        primary[key]['grantControls'] = [row for row in selected['cases'] if row['case'] in controls]
    return primary



def named_node(artifact: Path, native: Path, output: Path, *, tls_materials, suite: str, recovery_artifact=None) -> dict:
    two_hosts = suite in ('https-responses', 'https-pool', 'https-cookies')
    require((suite in ('baseline', 'starttls') or two_hosts) and (suite == 'baseline' or tls_materials),
            'named-curl-installed-suite')
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    built = read_json(artifact / 'BUILD-COMPLETE.json')
    require(built['packageAssembled'] and built['componentDigest'] == component['sha256'] and
            manifest['spec']['resources']['outboundRequests'] == 4, 'named-ipv4-built-component')
    cases = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-named-curl-')))
        cancellation = owners.enter_context(owned_cancellation())
        signed = work / 'signed'
        paired = recovery_artifact is not None
        require(not paired or suite in RECOVERY_CASES, 'named-curl-recovery-suite')
        signing = (['fixture-sign-client-and-recovery', signed, artifact, recovery_artifact] if paired
                   else ['demo-sign-neutral-resources', signed, artifact])
        subprocess.run([native / 'capsule_authoring', *signing], check=True, capture_output=True, timeout=60)
        service = authority.SERVICE if paired else signed_inputs(signed, component['sha256'])['service']
        package = signed / manifest['metadata']['name']
        source = read_json(package / 'deployment.json')
        packaging_identity = file_identity(package / 'build-observation.json')
        original = read_json(artifact / 'build-observation.json')
        derived = read_json(package / 'build-observation.json')
        original_inventory = {row['name']: row for row in original['materials'] if row['name'] != 'package-inputs'}
        derived_inventory = {row['name']: row for row in derived['materials']}
        original_identity = file_identity(artifact / 'build-observation.json')
        if paired:
            require(source == manifest and source['spec']['service'] == service and derived == original,
                    'named-ipv4-original-client-and-independent-resource')
        else:
            require(derived['source'] == original['source'] and derived['parameters'] == original['parameters']
                    and derived['componentDigest'] == component['sha256']
                    and all(derived_inventory.get(name) == row for name, row in original_inventory.items())
                    and derived_inventory['resource-original-build-observation']['digest'] == original_identity['sha256']
                    and derived_inventory['resource-neutral-derivation']['size'] > 0,
                    'named-ipv4-preserved-original-compiler-and-scoped-packaging')
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=4)) for _ in range(2)]
        port = peers[0].getsockname()[1]
        endpoints = [{'host': name, 'port': port, 'transport': 'tcp'}
                     for name in ('harbor.test', 'second.test', 'denied.test', '127.0.0.1', 'mail.test')]
        if two_hosts:
            endpoints.append({'host': 'redirect.test', 'port': port, 'transport': 'tcp'})
        # A copied reference has only the remainder of the cached DNS TTL.
        # Both names must stay usable across the two sequential connections.
        # The provider's named_ipv4 tests exercise expiry at the one-second TTL.
        dns = DnsFixture(ttl_seconds=5, hold_first_reply=suite == 'baseline')
        owners.callback(dns.close)
        mail_dns = DnsFixture(hostname='mail.test', ttl_seconds=5)
        owners.callback(mail_dns.close)
        resolver = {'kind': 'dns', 'server': dns.address, 'maximumTtlSeconds': dns.ttl_seconds}
        directory = work / 'node'
        config = authority.configuration(directory, signed, native / 'latentd', endpoints[0],
            nonblocking=True, additional_endpoints=endpoints[1:],
            named_resolvers={'harbor.test': resolver, 'denied.test': resolver,
                             'mail.test': {'kind': 'dns', 'server': mail_dns.address, 'maximumTtlSeconds': 5}},
            consumer_service=service, recovery_runtime=paired,
            threading_profile=threading.LARGE_LIBRARY_PROFILE if tls_materials else threading.PROFILE,
            extra_credentials=[{'tenant': 'foreign', 'role': 'operator', 'subject': SUBJECTS['foreign'],
                                'token': FOREIGN_TOKEN}])
        client = RecordingClient(native / 'latent', work, cancellation, time.monotonic() + 300,
                                 evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', directory, config, 'examples', 0)
        owners.callback(node.close)
        def publish_tenant(operator, tenant):
            published = operator.call('release', 'publish-package', package / 'package', '--evidence',
                package / 'evidence/index.json', '--operation-id', 'named-curl-publish-' + tenant,
                '--expected-generation', '0')
            require(published['outcomeKnown'] and published['data']['release']['digest'] == component['sha256'],
                    'named-ipv4-signed-release-' + tenant)
            path = operator.directory / 'scoped-deployment.json'
            write_json(path, source if paired else scoped_deployment(source, tenant))
            return published['data']['operation']['publication']['id'], path

        publication, manifest_path = publish_tenant(client, 'examples')
        preparations = {'examples': prepare(client, publication, 'examples', component['sha256'], output)}
        descriptors = {entry['capability']: entry for entry in node.startup_record['providers']
                       if entry['tenant'] == 'examples'}
        grants = authority.runtime_grants(client, node, descriptors, publication, service=service)
        target = deploy(client, manifest_path, publication, grants=grants)
        recovery = None
        if paired:
            from tools.c_libcurl_tenant_recovery import RecoveryService
            recovery = RecoveryService(client, node, work, output, signed, recovery_artifact,
                                       {'component': component['sha256'], 'publication': publication})
            foreign_publication = recovery.target['publication']
        else:
            foreign = client_for_foreign(client, node, work / 'foreign', output / 'foreign-controls')
            foreign_publication, foreign_manifest = publish_tenant(foreign, 'foreign')
            preparations['foreign'] = prepare(foreign, foreign_publication, 'foreign', component['sha256'], output)
            foreign_target = deploy(foreign, foreign_manifest, foreign_publication)
        require(publication != foreign_publication, 'named-ipv4-independent-publications')

        def observe(label, mode, expected, charge, *, budget=4, peer=None, dns_count=None, suffix='', audit=None,
                    inspect_resolution=False):
            before = dns.count + mail_dns.count
            invocation = {**target, 'budget': {**target['budget'], 'outboundRequests': budget}}
            # The operator's process owner installs signal handlers on this thread.
            # Start the guest once, inspect the pending lookup here, then reap it.
            process = start_call(client, invocation, 'greeting', 'greet', [mode + str(port) + suffix], 'named-curl-' + label)
            try:
                if inspect_resolution:
                    opening = pending_lookup(dns, operator, target['name'], peers)
            finally:
                row = finish_call(client, process)
            response = row['response']
            require(row['processReaped'] and response['outcomeKnown'], 'named-ipv4-original-result-' + label)
            if expected is None:
                require_denied_before_guest(row)
            else:
                revision = selected_revision(client, target)
                matched = row['exitCode'] == (0 if 'ok' in expected else 3) and row['decoded'] == [expected]
                if not matched and peer is not None:
                    record_tls_failure(client, row, peer, output)
                require(matched
                        and response['data']['resolvedRevision'] == revision and revision['releaseDigest'] == component['sha256'],
                        f"named-ipv4-client-result-{label}: exit={row['exitCode']} "
                        f"value={str(row['decoded'])[:120]} error={(response.get('error') or {}).get('code')}")
            use = response['data']['consumption']
            require(int(use['outboundRequests']) == charge and charge <= budget, 'named-ipv4-charge-' + label)
            seen = peer.result(timeout=12) if peer else None
            queries = dns.count + mail_dns.count - before
            if dns_count is not None:
                require(queries == dns_count, 'named-ipv4-dns-' + label)
            require(not dns.failed and not mail_dns.failed and not select.select(peers, [], [], 0.1)[0], 'named-ipv4-unexpected-contact-' + label)
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    'named-ipv4-retirement-' + label)
            cases.append({'case': label, 'value': row['decoded'], 'error': (response.get('error') or {}).get('code'),
                          'consumption': use, 'outboundRequestBudget': budget, 'dnsQueries': queries,
                          'contacts': seen.get('contacts', 1) if seen else 0, 'peer': seen,
                          'streamOwnersAfter': int(usage['counters']['stream_owners']),
                          'quarantinedConnectionsAfter': int(usage['streamQuarantinedConnections'])})
            if inspect_resolution:
                cases[-1]['duringResolution'] = opening
            if audit is not None:
                cases[-1]['streamAudit'] = audit(client, row, seen)
            if recovery is not None and label in RECOVERY_CASES[suite]:
                recovery.observe(peers, 'after-' + label, 'fresh', 'fresh:1')

        label_prefix = '' if suite == 'baseline' else suite + '-'
        observe(label_prefix + 'missing-grant', 'n', None, 0, dns_count=0)
        destinations = [endpoints[1], endpoints[5]] if two_hosts else [*endpoints[:2], endpoints[4]]
        operator = stream_operator(client, native, work, descriptors[stream.CAPABILITY],
                                   publication, destinations, named_ipv4=True, service=service,
                                   wall_time_millis=10000 if tls_materials else 5000)
        tcp = operator.grant()
        target = deploy(client, manifest_path, publication, generation=str(target['generation']),
                        grants=[*grants, tcp])
        if suite == 'https-responses':
            from tools import c_libcurl_https_responses
            with ThreadPoolExecutor(max_workers=1) as worker:
                c_libcurl_https_responses.signed_cases(observe, worker, peers, tls_materials['endpoint'])
            require(dns.count + mail_dns.count == 0, 'https-redirect-static-grants-and-denied-name')
        elif suite in ('https-pool', 'https-cookies'):
            from tools import c_libcurl_https_pool
            if suite == 'https-cookies':
                observe('cookie-storage-closed', 'U', {'ok': 'closed-file-operations'}, 0, dns_count=0)
            with ThreadPoolExecutor(max_workers=1) as worker:
                selected_cases = c_libcurl_https_pool.COOKIE_CASES if suite == 'https-cookies' else c_libcurl_https_pool.CASES
                c_libcurl_https_pool.signed_cases(observe, worker, peers, tls_materials['endpoint'], cases=selected_cases)
            require(dns.count + mail_dns.count == 0, 'c-libcurl-pool-static-destinations')
        elif suite == 'starttls':
            from tools import c_libcurl_starttls
            with ThreadPoolExecutor(max_workers=1) as worker:
                c_libcurl_starttls.signed_cases(observe, worker, peers, tls_materials)
            require(dns.count + mail_dns.count == 0, 'starttls-static-destination')
        else:
            observe('denied-before-dns', 'x', {'err': 'curl-error-6/http-0/'}, 0, dns_count=0)
            observe('ungranted-literal', 'e', {'err': 'curl-error-7'}, 0, dns_count=0)
            with ThreadPoolExecutor(max_workers=1) as worker:
                observe('unchanged-easy-dns', 'n', {'ok': 'http-200/qualified-body'}, 2, budget=2, dns_count=2,
                        peer=worker.submit(http_exchange, peers, hostname='harbor.test'), inspect_resolution=True)
                observe('unchanged-multi-static', 'q', {'ok': 'http-200/qualified-body'}, 2, budget=2, dns_count=0,
                        peer=worker.submit(http_exchange, peers, hostname='second.test'))
                observe('budget-used-by-lookup', 'q', {'err': 'curl-error-7/http-0/'}, 1, budget=1, dns_count=0)
                observe('interleaved-early-free', 'I', {'ok': 'named-copy-checked'}, 4,
                        peer=worker.submit(copied_connections, peers))
                observe('changed-port-ip-truncated-and-literal', 'C', {'ok': 'named-copy-checked'}, 1)
                observe('four-retained-addresses', 'L', {'ok': 'named-copy-checked'}, 4)
                c_libcurl_smtp.observe_cases(observe, worker, peers, plain_profile=tls_materials is None)
                if tls_materials is not None:
                    from tools import c_libcurl_https
                    c_libcurl_https.signed_cases(observe, worker, peers, tls_materials)
                require(mail_dns.count == 2, 'smtp-one-approved-address-lookup')
            # Issue a valid address in one Store. Only aggregate observations leave this temporary scope.
            before = dns.count
            original_evidence = client.evidence
            client.evidence = work / 'reference-controls'
            client.evidence.mkdir(mode=0o700)
            try:
                issued = call(client, target, 'greeting', 'greet', ['R' + str(port)], 'named-curl-issue-reference')
                require(issued['exitCode'] == 0 and issued['processReaped'] and issued['response']['outcomeKnown']
                        and issued['response']['data']['consumption']['outboundRequests'] == 1
                        and issued['response']['data']['resolvedRevision'] == selected_revision(client, target),
                        'named-ipv4-issued-reference')
                reference = issued['decoded'][0]['ok']
                require(isinstance(reference, str) and re.fullmatch('[a-f0-9]{32}', reference),
                        'named-ipv4-complete-address-reference')
                argument = 'F' + reference + str(port)
                fresh = call(client, target, 'greeting', 'greet', [argument], 'named-curl-fresh-store')
                require(fresh['exitCode'] == 0 and fresh['processReaped'] and fresh['response']['outcomeKnown']
                        and fresh['decoded'] == [{'ok': 'previous-reference-denied'}]
                        and fresh['response']['data']['consumption']['outboundRequests'] == 1
                        and fresh['response']['data']['resolvedRevision'] == selected_revision(client, target),
                        'named-ipv4-old-reference-with-current-grant-and-own-record')
                other = call(foreign, foreign_target, 'greeting', 'greet', [argument], 'named-curl-foreign-tenant')
                require_denied_before_guest(other)
            finally:
                client.evidence = original_evidence
            require(dns.count == before and not select.select(peers, [], [], 0.1)[0], 'named-ipv4-store-peer-isolation')
            for label, row, summary in [('issue-reference', issued, 'reference-issued'),
                                        ('fresh-granted-store', fresh, 'previous-reference-denied'),
                                        ('foreign-tenant-publication', other, None)]:
                use = row['response']['data']['consumption']
                same_tenant = row is not other
                usage = c_thread_runtime_node.usage(client if same_tenant else foreign,
                    target if same_tenant else foreign_target, idle=True)['nodeUsage']
                require(int(usage['counters']['stream_owners']) == int(usage['streamQuarantinedConnections']) == 0,
                        'named-ipv4-fresh-store-retirement')
                cases.append({'case': label, 'value': [{'ok': summary}] if summary else None,
                              'error': (row['response'].get('error') or {}).get('code'), 'consumption': use,
                              'outboundRequestBudget': 4, 'dnsQueries': 0, 'contacts': 0, 'peer': None,
                              'streamOwnersAfter': int(usage['counters']['stream_owners']),
                              'quarantinedConnectionsAfter': int(usage['streamQuarantinedConnections'])})
        operator.revoke()
        observe(label_prefix + 'revoked', 'n', None, 0, dns_count=0)
        unknown = sum(case.get('streamAudit', {}).get('unknownOutcomes', 0) for case in cases)
        audit_cleanup_ready(client, expected_unknown_outcomes=unknown)
        extra = {}
        if recovery is None:
            delete_all(foreign, [foreign_target['name']])
        else:
            recovery.observe(peers, 'after-revocation', 'binary', 'binary:00ff4180')
            result = recovery.finish()
            require([row['case'] for row in result['cases']] ==
                    ['after-' + key for key in (*RECOVERY_CASES[suite], 'revocation')], 'named-curl-recovery-order')
            extra['foreignRecovery'] = result
        delete_all(client, [target['name']])
        audit = audit_usage(client)
        require(0 < audit['audit_retained_records'] < audit['maximumRecords']
                and audit['audit_reserved_records'] == 0, 'named-curl-original-audit-capacity')
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'named-ipv4-clean-shutdown')
    return {'status': 'passed', **extra, 'component': component, 'publication': publication, 'foreignPublication': foreign_publication,
            'preparations': preparations, 'compilerObservation': original_identity, 'packagingObservation': packaging_identity,
            'audit': audit, 'cases': cases, 'allowedContacts': sum(v['contacts'] for v in cases), 'alternateContacts': 0, 'cleanShutdown': True}
