"""Include shared real-peer and signed socket tests in the SDK source report."""
from __future__ import annotations

import io
import json
import re
import zipfile

from tools import qualify_host_stream_tls_provider as provider
from tools import sdk_network_qualification as actions
from tools.sdk_network_cases import digest, require

HOST = 'host-stream-tls-parser'
COMPANION = 'nonblocking-streams'
OWNERS = {
    HOST: ('Bounded provider real-peer ownership controls', 'host-tls-provider-reference'),
    COMPANION: ('Signed original-socket handoff, immediate transfers and poll', COMPANION),
}
TLS = {'signed_host_tls::signed_tls_cancel_before_handle_releases_only_the_original_opening',
       'signed_host_tls::signed_tls_handshake_trap_and_recovery'}
TCP = {'signed_nonblocking_companion_uses_one_original_connection_and_retires_every_owner',
       'traps_wrong_kind_stale_resources_and_oversized_write_retire_actual_owners',
       'revoking_a_policy_during_canonical_read_closes_the_real_socket',
       'cancelling_a_suspended_canonical_read_closes_socket_before_reuse',
       'canonical_guest_reads_partial_chunks_eof_and_reuses_no_authenticated_socket'}


def passed(log, required, *, filtered=False):
    names = re.findall(rb'^test ([a-zA-Z0-9_:]+) \.\.\. ok$', log, re.M)
    tests = [name.decode('ascii') for name in names]
    totals = re.findall(rb'^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; (\d+) filtered out;',
                        log, re.M)
    require(required <= set(tests) and len(tests) == len(set(tests)) and len(totals) == 1
            and int(totals[0][0]) == len(tests) and (filtered or totals[0][1] == b'0'),
            'incomplete signed provider controls')
    return sorted(tests)


def companion(log):
    tests = passed(log, TCP)
    rows = [json.loads(line.removeprefix(b'NONBLOCKING_STREAM_CASE '))
            for line in log.splitlines() if line.startswith(b'NONBLOCKING_STREAM_CASE ')]
    expected = [{'scenario': index, 'outboundRequests': requests, 'value': value,
                 'liveConnections': 0, 'hostMemoryBytesAfterCleanup': 0}
                for index, (requests, value) in enumerate(((1, 4), (1, 1), (0, 2)))]
    require(rows == expected and all(type(value) is int for row in rows for value in row.values()),
            'nonblocking socket attempts or cleanup differ')
    return {'signedCases': tests, 'observations': rows}


def host(receipt, original, signed, checkout, buffers=None):
    require(receipt['schemaVersion'] == 'lsf.host-tls-provider-reference.v1'
            and receipt['sourceRevision'] == checkout and receipt['sourceBefore'] == receipt['sourceAfter']
            and receipt['testExitCode'] == 0 and not receipt['ignored']
            and receipt['productionInstallation'] is receipt['accountingQualified'] is False,
            'unexpected TLS provider source or qualification')
    cases = provider.outcomes(original, set(receipt['cases']))
    require(cases == receipt['cases'], 'provider case list differs')
    measurements = receipt['allocationProfiles']
    require(set(measurements) == {'maximum', 'exchange', 'denied', 'abort', 'reuse', 'plaintext'},
            'incomplete TLS allocation profiles')
    profiles = {}
    for key, row in measurements.items():
        require(row['case'] in cases, 'unobserved TLS allocation case')
        profiles[key] = {'case': row['case'], 'traceSha256': row['traceSha256']}
        for group in ('transport', 'trustConfiguration'):
            sample = row[group]
            require(type(sample['peakBytes']) is int and 0 <= sample['peakBytes'] <= sample['allowanceBytes']
                    and sample['remainingBytes'] == 0, 'unretired TLS provider allocation group')
            profiles[key][group] = sample
    extra = {}
    if buffers is not None or 'peerThreadStackResidency' in receipt:
        require(buffers is not None and 'peerThreadStackResidency' in receipt,
                'missing isolated stack evidence')
        peer = provider.worker_stack_residency(buffers, peer=True)
        require(peer == receipt['peerThreadStackResidency']
                and provider.worker_stack_residency(buffers) == receipt['testThreadStackResidency']
                and provider.established_socket_buffers(buffers) == receipt['establishedSocketBuffers'],
                'inconsistent TLS stack or socket measurements')
        extra['peerThreadStackResidency'] = peer
    return {'signedCases': passed(signed, TLS, filtered=True), 'providerCases': cases, **extra,
            'compiler': receipt['compiler'], 'testExecutableSha256': receipt['testExecutableSha256'],
            'provider': receipt['sourceBefore']['selectedProvider']['package'],
            'compiledTls': receipt['compiledTls'], 'allocationProfiles': profiles,
            'testThreadStackResidency': receipt['testThreadStackResidency'],
            'establishedSocketBuffers': receipt['establishedSocketBuffers']}


def read_archive(owner, reports, checkout):
    def log(name):
        member = reports.members.get(name)
        require(member and 0 < member.file_size <= 4 * 1024**2, 'missing or excessive test log')
        return reports.archive.read(member)

    if owner == COMPANION:
        return companion(log('nonblocking-streams.log'))
    sample = 'established-socket-buffers.stdout.log'
    return host(reports.read('receipt.json'), log('tests.stdout.log'), log('signed-component.log'), checkout,
                log(sample) if sample in reports.members else None)


def collect(owner, run_id, head, checkout):
    name, prefix = OWNERS[owner]
    run = json.loads(actions.api(f'runs/{run_id}'))
    require(run['id'] == run_id and run['repository']['full_name'] == actions.REPOSITORY
            and run['path'] == f'.github/workflows/{owner}.yml' and run['event'] == 'pull_request'
            and run['head_sha'] == head, 'unexpected provider workflow')
    report = {'schemaVersion': 'latent.sdk.stream-provider.v1', 'head': head, 'checkout': checkout,
              'owner': owner, 'run': run_id, 'attempt': run['run_attempt'], 'productionQualified': False,
              'status': run['conclusion'] or 'in-progress'}
    if run['conclusion'] != 'success':
        return report
    job = actions.completed_job(run, name)
    require(job and job['conclusion'] == 'success' and job['run_attempt'] == run['run_attempt'],
            'missing signed provider job')
    actions.source_checkout(actions.api(f"jobs/{job['id']}/logs", 32 * 1024**2), checkout)
    artifacts = actions.collection(json.loads(actions.api(f'runs/{run_id}/artifacts?per_page=100')), 'artifacts')
    item = actions.signed_artifact(artifacts, prefix + '-' + checkout, job, head)
    size = item['size_in_bytes']
    require(0 < size <= 16 * 1024**2, 'provider archive too large')
    data = actions.api(f"artifacts/{item['id']}/zip", size)
    require(len(data) == size and actions.sha(data) == digest(item['digest']), 'provider archive integrity')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        results = read_archive(owner, actions.Reports(archive), checkout)
    return {**report, **results, 'job': job['id'], 'artifact': item['id'], 'digest': item['digest'],
            'status': 'passed'}


def markdown(reports):
    if not OWNERS.keys() & reports.keys():
        return []
    lines = ['## Shared stream provider tests', '',
             'Both suites use the integration checkout. The host TLS provider runs in a private test binary.',
             'The allocation measurements cover the indicated groups. Production installation remains disabled.', '']
    for owner in OWNERS:
        report = reports.get(owner, {'status': 'not-run'})
        if report['status'] != 'passed':
            lines.append(f"- {owner} is {report['status']}.")
            continue
        link = f"https://github.com/{actions.REPOSITORY}/actions/runs/{report['run']}/job/{report['job']}"
        if owner == HOST:
            amount = report['allocationProfiles']['maximum']['transport']['peakBytes']
            text = (f"{len(report['providerCases'])} provider cases and {len(report['signedCases'])} signed TLS cases. "
                    f"The maximum-chain transport peaked at {amount:,} bytes and released all tracked bytes.")
        else:
            text = (f"{len(report['signedCases'])} signed socket tests. The three v2 calls made one, one and zero "
                    "outbound requests. Each finished with zero live connections and zero held host bytes.")
        lines.append(f'- [{owner}]({link}) passed {text} [Details]({owner}.json)')
    host_report = reports.get(HOST, {})
    if host_report.get('status') == 'passed' and 'peerThreadStackResidency' in host_report:
        lines.extend(['', 'The maximum-chain exchange runs on two threads. These stack samples include',
                      'earlier work and the test harness. They show resident bytes at each barrier.', '',
                      '| Protocol | Thread | Mapping | Before | Established | Retired |',
                      '| --- | --- | ---: | ---: | ---: | ---: |'])
        for version in ('TLS 1.3', 'TLS 1.2'):
            for label, key in (('Provider', 'testThreadStackResidency'), ('Peer', 'peerThreadStackResidency')):
                sample = host_report[key][version]
                sizes = ' | '.join(f"{sample['residentBytes'][phase]:,}" for phase in ('before', 'established', 'retired'))
                lines.append(f"| {version} | {label} | {sample['mappingBytes']:,} | {sizes} |")
    return [*lines, '']
