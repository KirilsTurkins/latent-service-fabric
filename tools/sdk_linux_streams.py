"""Read the booted Linux x86 provider observations from the existing KUnit owner."""
import json
import re

from tools import sdk_network_qualification as actions
from tools.sdk_network_cases import require

OWNER = 'stream-linux-allocation-lifetime'
NAMED = ('provider-named-tls12', 'provider-named-tls13', 'provider-alias-cert-denied',
         'provider-cancel-tls12', 'provider-cancel-tls13')
CASES = ('provider', 'provider-dns', 'provider-cache', 'provider-address-denied', 'provider-alias',
         'provider-tls12', 'provider-tls13', 'provider-wrong-name', 'provider-untrusted',
         'provider-max-tls12', 'provider-max-tls13', 'provider-no-notify', 'provider-partial',
         'provider-cancel-before-connect', 'provider-cancel-after-write', *NAMED, 'provider-named-address-denied')
FIELDS = ('stackResidentBytes', 'rootsPeakBytes', 'tlsPeakBytes', 'dnsPeakBytes',
          'pendingBytes', 'finalFrees', 'priorDnsFrees')


def samples(log):
    rows = {}
    for line in log.splitlines():
        if b'"stackResidentBytes"' not in line or b'"case"' not in line:
            continue
        match = re.fullmatch(rb'\S+Z (\{.{1,512}\})', line)
        require(match, 'unexpected Linux provider output')
        row = json.loads(match[1])
        name = row.pop('case')
        require(name in CASES and name not in rows and row.keys() == set(FIELDS)
                and all(type(value) is int and 0 <= value < 2**32 for value in row.values()),
                'unknown or duplicate kernel observation')
        require(0 < row['stackResidentBytes'] <= 2 * 1024**2 and row['rootsPeakBytes'] <= 65536
                and row['tlsPeakBytes'] <= 262144 and row['dnsPeakBytes'] <= 65536
                and row['pendingBytes'] and row['finalFrees']
                and (row['priorDnsFrees'] > 0) == (name in NAMED), 'kernel owner observation incomplete')
        if name in NAMED:
            require(all(row[key] for key in FIELDS), 'missing resolver or TLS allocation')
        if name == 'provider-named-address-denied':
            require(row['dnsPeakBytes'] > 0 and row['tlsPeakBytes'] == row['rootsPeakBytes'] == 0,
                    'unexpected TLS admission after address denial')
        rows[name] = row
    require(set(rows) == set(CASES), 'missing Linux provider observations')
    return rows


def collect(run_id, head, checkout):
    run = json.loads(actions.api(f'runs/{run_id}'))
    require(run['id'] == run_id and run['repository']['full_name'] == actions.REPOSITORY
            and run['path'] == f'.github/workflows/{OWNER}.yml' and run['event'] == 'pull_request'
            and run['head_sha'] == head, 'unexpected Linux workflow')
    report = {'schemaVersion': 'latent.sdk.linux-provider.v1', 'head': head, 'checkout': checkout,
              'run': run_id, 'attempt': run['run_attempt'], 'status': run['conclusion'] or 'in-progress',
              'productionQualified': False}
    if run['conclusion'] != 'success':
        return report
    job = actions.completed_job(run, 'lifetime (x86)')
    require(job and job['conclusion'] == 'success' and job['run_attempt'] == run['run_attempt'],
            'missing x86 kernel boot')
    log = actions.api(f"jobs/{job['id']}/logs", 32 * 1024**2)
    actions.source_checkout(log, checkout)
    report.update(job=job['id'], samples=samples(log), status='passed')
    return report


def markdown(report):
    if report['status'] != 'passed':
        return ['## Linux stream ownership', '', 'The boot workflow did not complete successfully.', '']
    url = f"https://github.com/{actions.REPOSITORY}/actions/runs/{report['run']}/job/{report['job']}"
    return ['## Linux stream ownership', '', f'[Booted x86 job]({url}) and [measurements](linux-streams.json).',
            'Pending bytes were still charged at the first retirement poll for the last transport.',
            'The last two columns count its tracked frees and those of a separately retired resolver.',
            'Stack residency and the three peak allocations are bytes. The peaks occur at different times.',
            'These controlled loopback cases cover registered allocations only. Production remains disabled.', '',
            '| Case | Stack | Trust | TLS | DNS | Pending | Final frees | Prior DNS frees |',
            '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
            *['| ' + name + ' | ' + ' | '.join(f"{report['samples'][name][key]:,}" for key in FIELDS) + ' |'
              for name in CASES], '']
