"""Identify the individual native transaction tests in a successful CI push."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

from tools import sdk_network_qualification as actions
from tools.sdk_dependency_qualification import execution
from tools.sdk_network_cases import require

# The remaining criteria use signed guest, client and installed-host workflows.
NATIVE = frozenset(range(1, 9)) | frozenset(range(15, 21))
PREFIX = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z ')
COLOR = re.compile(r'\x1b\[[0-9;]*m')
BINARY = re.compile(r'\s*Running (?:unittests )?\S+ \((?:[^\s()]+/)?([\w-]+)-[a-f0-9]{16}\)')
TEST = re.compile(r'test ([a-zA-Z0-9_:]+) \.\.\. (ok|FAILED|ignored(?:, .*)?)')


def cases():
    raw = Path(__file__).with_name('transaction_ci_cases.json').read_bytes()
    groups = json.loads(raw)
    require(len(groups) == len(NATIVE) and {g['criterion'] for g in groups} == NATIVE, 'native case selection')
    for group in groups:
        require(group['behavior'] and group['issues'] and group['tests']
                and len(set(group['tests'])) == len(group['tests'])
                and all(re.fullmatch(r'[a-zA-Z0-9_]+(?:::[a-zA-Z0-9_]+)+', name) for name in group['tests']),
                'missing or repeated native boundary')
    return groups, actions.sha(raw)


def passed(log, selected):
    """Only direct libtest lines in a completed binary count. Omit shell echo and log tails."""
    binary, pending, hits = None, {}, {}
    for number, line in enumerate(log.decode('utf-8-sig', errors='replace').splitlines(), start=1):
        if not PREFIX.match(line):
            continue
        row = COLOR.sub('', PREFIX.sub('', line, count=1))
        if match := BINARY.fullmatch(row):
            binary, pending = match[1], {}
        elif row.startswith('test result: '):
            if row.startswith('test result: ok.') and ' 0 failed;' in row:
                hits.update(pending)
            binary, pending = None, {}
        elif binary and (match := TEST.fullmatch(row)):
            name = binary + '::' + match[1]
            if name in selected and match[2] == 'ok':
                pending[name] = number
    return hits


def focused(number, source):
    require(type(number) is int and number > 0 and re.fullmatch('[a-f0-9]{40}', source), 'exact push selection required')
    run = json.loads(actions.api(f'runs/{number}'))
    require(run['id'] == number and run['repository']['full_name'] == actions.REPOSITORY
            and run['path'] == '.github/workflows/ci.yml' and run['head_sha'] == source
            and run['event'] == 'push' and run['head_branch'] == 'development'
            and run['status'] == 'completed' and run['conclusion'] == 'success', 'successful development push required')
    jobs = actions.collection(json.loads(actions.api(f'runs/{number}/jobs?filter=all&per_page=100')), 'jobs')
    current = actions.only([job for job in jobs if job['run_attempt'] == run['run_attempt']
                            and re.fullmatch(r'Rust [0-9.]+ \(tests\)', job['name'])], 'one Rust test job required')
    job = execution(run, current, jobs)
    require(job['run_id'] == number and job['conclusion'] == 'success' and job['head_sha'] == source,
            'successful test producer required')
    log = actions.api(f"jobs/{job['id']}/logs", actions.MAX_ARCHIVE)
    groups, identity = cases()
    selected = {name for row in groups for name in row['tests']}
    hits = passed(log, selected)
    missing = sorted(selected - hits.keys())
    if missing:
        raise ValueError(f"{len(missing)} selected tests missing, first is {missing[0]}")
    return {'schemaVersion': 'latent.transaction-native-cases.v1', 'source': source, 'run': number,
            'attempt': job['run_attempt'], 'job': job['id'], 'logSha256': actions.sha(log), 'selection': identity,
            'distinctTests': len(hits), 'criteria': {str(row['criterion']): {
                'behavior': row['behavior'], 'issues': row['issues'], 'testLines': {name: hits[name] for name in row['tests']}
            } for row in groups}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ci-run', type=int, required=True)
    parser.add_argument('--checkout', required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(focused(args.ci_run, args.checkout), sort_keys=True))
    except (OSError, KeyError, TypeError, ValueError, IndexError) as error:
        parser.error(str(error) if type(error) is ValueError else 'invalid native CI selection')


if __name__ == '__main__':
    main()
