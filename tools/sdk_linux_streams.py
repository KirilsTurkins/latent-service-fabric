"""Read the booted Linux x86 provider observations from the existing KUnit owner."""
import json
import re

from tools import sdk_network_qualification as actions
from tools.sdk_network_cases import require

OWNER = 'stream-linux-allocation-lifetime'
REUSE = 'provider-slot-reuse'
BROKER = 'provider-broker'
CANCELLED = 'provider-broker-cancelled'
TLS_BROKER = 'provider-broker-tls'
TLS_CANCELLED = 'provider-broker-tls-cancelled'
BASELINES = {CANCELLED: 'cancelledBaselineBytes', BROKER: 'brokerBaselineBytes',
             TLS_CANCELLED: 'tlsCancelledBaselineBytes', TLS_BROKER: 'tlsBrokerBaselineBytes'}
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
    cycles = []
    for line in log.splitlines():
        if b'BaselineBytes"' in line:
            match = re.fullmatch(rb'\S+Z (\{.{1,256}\})', line)
            require(match, 'unexpected Linux broker observation')
            entry = json.loads(match[1])
            key = next((name for name, field in BASELINES.items() if field in entry), None)
            require(key and key not in rows, 'unknown or duplicate Linux broker observation')
            baseline = BASELINES[key]
            minimum = 256 if key in (TLS_CANCELLED, TLS_BROKER) else 96
            require(set(entry) == {baseline, 'chargedBytes', 'pendingBytes', 'finalFrees'}
                    and all(type(value) is int and 0 <= value < 2**32 for value in entry.values())
                    and entry['chargedBytes'] >= minimum * 1024 and 0 < entry['pendingBytes'] <= 96 * 1024
                    and entry['finalFrees'] > 0, 'incomplete Linux broker ownership')
            rows[key] = entry
            continue
        if b'"reuseRound"' in line:
            match = re.fullmatch(rb'\S+Z (\{.{1,256}\})', line)
            require(match, 'unexpected Linux reuse observation')
            cycle = json.loads(match[1])
            require(set(cycle) == {'reuseRound', 'ownerGeneration', 'pendingBytes', 'finalFrees'}
                    and all(type(value) is int for value in cycle.values())
                    and cycle['reuseRound'] == len(cycles) < 4
                    and (cycles[-1]['ownerGeneration'] if cycles else 0) < cycle['ownerGeneration'] < 2**64
                    and 0 < cycle['pendingBytes'] <= 96 * 1024 and 0 < cycle['finalFrees'] < 2**32,
                    'incomplete Linux slot retirement')
            cycles.append(cycle)
            continue
        if b'"stackResidentBytes"' not in line or b'"case"' not in line:
            continue
        match = re.fullmatch(rb'\S+Z (\{.{1,512}\})', line)
        require(match, 'unexpected Linux provider output')
        row = json.loads(match[1])
        name = row.pop('case')
        require(name in (*CASES, REUSE) and name not in rows and row.keys() == set(FIELDS)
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
    require(set(CASES) <= rows.keys(), 'missing Linux provider observations')
    sessions = tuple(key for key in rows if key in BASELINES)
    require(sessions in ((), (BROKER,), (CANCELLED, BROKER), tuple(BASELINES)),
            'incomplete or out of order Linux broker sessions')
    if cycles or REUSE in rows or BROKER in rows:
        require(REUSE in rows and len(cycles) == 4
                and all(rows[REUSE][key] == cycles[-1][key] for key in ('pendingBytes', 'finalFrees'))
                and rows[REUSE]['tlsPeakBytes'] == rows[REUSE]['rootsPeakBytes'] == rows[REUSE]['dnsPeakBytes'] == 0,
                'missing or inconsistent Linux slot reuse')
        rows[REUSE]['generations'] = cycles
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
    lines = ['## Linux stream ownership', '', f'[Booted x86 job]({url}) and [measurements](linux-streams.json).',
            'Pending bytes were still charged at the first retirement poll for the last transport.',
            'The last two columns count its tracked frees and those of a separately retired resolver.',
            'Stack residency and the three peak allocations are bytes. The peaks occur at different times.',
            'These controlled loopback cases cover registered allocations only. Production remains disabled.', '',
            '| Case | Stack | Trust | TLS | DNS | Pending | Final frees | Prior DNS frees |',
            '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
            *['| ' + name + ' | ' + ' | '.join(f"{report['samples'][name][key]:,}" for key in FIELDS) + ' |'
              for name in (*CASES, REUSE) if name in report['samples']], '']
    if REUSE in report['samples']:
        lines += ['Four TCP connections used the same slot. The first request had no reply when it was',
                  'cancelled. Each later connection received only its own reply after attempts to read',
                  'through every earlier identity and scope. The final row is also in the table above.', '',
                  '| Round | Owner generation | Pending bytes | Final frees |',
                  '| ---: | ---: | ---: | ---: |']
        for cycle in report['samples'][REUSE]['generations']:
            lines.append(f"| {cycle['reuseRound'] + 1} | {cycle['ownerGeneration']} | "
                         f"{cycle['pendingBytes']:,} | {cycle['finalFrees']:,} |")
        lines.append('')
    if CANCELLED in report['samples']:
        prior = report['samples'][CANCELLED]
        lines += ['The first tenant cancelled a pending read after a partial reply.',
                  f"The activation reserved {prior['chargedBytes']:,} additional bytes. The kernel retained "
                  f"{prior['pendingBytes']:,} tracked bytes at the first retirement poll and observed "
                  f"{prior['finalFrees']} final frees.",
                  'The next tenant received a new socket generation on the same slot and a different scope.', '']
    if BROKER in report['samples']:
        broker = report['samples'][BROKER]
        lines += ['The sealed broker session used the test factory in the same boot.',
                  f"The activation held {broker['brokerBaselineBytes']:,} bytes before connecting and added "
                  f"{broker['chargedBytes']:,} bytes while connected.",
                  f"The kernel still held {broker['pendingBytes']:,} tracked bytes on the first retirement poll. "
                  f"It reported {broker['finalFrees']} final frees.",
                  'The activation charge and connection count returned to their starting values.',
                  'The activation charge is a reservation. The kernel observation covers registered allocations.', '']
    if TLS_BROKER in report['samples']:
        lines += ['The host TLS test repeated the handoff with an independent trust root and two handshakes.',
                  'The first tenant cancelled after one decrypted byte. The next tenant read a split reply and EOF.',
                  '', '| Host TLS session | Initial bytes | Additional reservation | Pending kernel bytes | Final frees |',
                  '| --- | ---: | ---: | ---: | ---: |']
        for key, label in ((TLS_CANCELLED, 'Cancelled'), (TLS_BROKER, 'Fresh tenant')):
            row = report['samples'][key]
            lines.append(f"| {label} | {row[BASELINES[key]]:,} | {row['chargedBytes']:,} | "
                         f"{row['pendingBytes']:,} | {row['finalFrees']} |")
        lines.append('')
    return lines
