"""Collect the two outside-checkout template builds for each transaction compiler."""

import argparse
import io
import json
import re
import zipfile

from tools import sdk_network_qualification as actions
from tools.dev_workflow.common import TRANSACTION_HOST_ABI
from tools.dev_workflow.project import LANGUAGES
from tools.sdk_dependency_qualification import execution
from tools.sdk_network_cases import digest, require

TEMPLATES = ('transactional-aggregate', 'order-draft')
TIMERS = ('wallNs', 'controllerCpuNs', 'childUserMicros', 'childSystemMicros', 'majorFaults', 'minorFaults')


def costs(value):
    require(value['platform'] == 'linux-x86_64', 'unsupported build host')
    result = {}
    for step in ('sourceToPackage', 'unchangedVerification', 'signing'):
        row = value[step]
        require(set(row) == set(TIMERS) and all(type(n) is int and 0 <= n < 2**64 for n in row.values())
                and 0 < row['wallNs'] <= 7200 * 10**9, 'missing or invalid transaction build measurement')
        result[step] = {field: row[field] for field in TIMERS}
    return result


def template(row, language, source, packager):
    build = row['build']
    signed, package = build['artifacts'], build['package']
    require(row['outsideCheckout'] is True and row['cacheHit'] is True and row['authorPathIncludesSpacesAndUnicode'] is True
            and row['portable'] == 'unsupported' and row['nodeQualified'] is False,
            'transaction build must remain separate from node execution')
    require(build['schemaVersion'] == 'latent.dev.build.v1' and build['hostAbi'] == TRANSACTION_HOST_ABI
            and build['host'] == 'linux-x86_64' and build['target'] == 'wasm-component'
            and build['authority'] == 'observed-local-build' and build['packager'] == packager
            and build['template']['revision'] == source and build['template']['ownerIssue'] == LANGUAGES[language],
            'wrong compiler, template revision or packager')
    require(row['signedComponent'] == signed['component'] == package['componentDigest']
            and row['signedCompanion'] == signed['transactionBinding'] and package['kind'] == 'capsule'
            and package['executionAuthorized'] is False and package['trustEvaluated'] is False,
            'different signed component, binding or admission boundary')
    return {'template': digest(build['template']['sha256']), 'appSource': digest(build['source']),
            'recipe': digest(build['recipe']), 'buildKey': digest(build['buildKey']),
            'component': digest(signed['component']), 'transactionBinding': digest(signed['transactionBinding']),
            'package': digest(package['packageDigest']), 'signedPackage': digest(row['signedPackage']),
            'testSigner': digest(row['testSigner']), 'toolInventory': digest(build['toolInventory']),
            'buildHost': costs(row['buildHost'])}


def compiler(reports, language, source):
    require(set(reports.members) == {'receipt.json', 'candidate-archive.json'}, 'unexpected transaction build members')
    result = reports.read('receipt.json')
    archive = reports.read('candidate-archive.json')
    require(archive['name'] == f'latent-dev-linux-x86_64-{language}-transaction-tools.zip'
            and type(archive['size']) is int and 0 < archive['size'] <= 4 * 1024**3, 'wrong compiler archive')
    require(result['schemaVersion'] == f'latent.dev.{language}-tools-test.v1' and result['passed'] is True
            and result['language'] == language and result['cleanup'] == 'reaped' and result['hostAbi'] == TRANSACTION_HOST_ABI
            and result['publisherAuthenticated'] is False and result['wslQualified'] is False
            and set(result['templates']) == set(TEMPLATES), 'incomplete transaction template builds')
    host = result['host']
    require(host['os'] == 'linux' and host['architecture'] == 'x86_64'
            and type(host['effectiveUser']) is int and host['effectiveUser'] > 0, 'unprivileged Linux build host required')
    packager = digest(result['packager'])
    rows = {name: template(result['templates'][name], language, source, packager) for name in TEMPLATES}
    for key in ('toolInventory', 'testSigner', 'buildKey', 'component', 'template', 'transactionBinding'):
        require(len({row[key] for row in rows.values()}) == (1 if key in ('toolInventory', 'testSigner') else 2),
                'mismatched transaction builds or reused template')
    return {'toolBundle': digest(archive['sha256']), 'bundleBytes': archive['size'],
            'packager': packager, 'templates': rows, 'receipt': reports.read_digests['receipt.json'],
            'host': {key: host[key] for key in ('os', 'architecture', 'kernel', 'libc')}}


def run_inputs(number, workflow):
    require(type(number) is int and number > 0, 'positive run ID required')
    run = json.loads(actions.api(f'runs/{number}'))
    require(run['id'] == number and run['repository']['full_name'] == actions.REPOSITORY
            and run['path'] == f'.github/workflows/{workflow}.yml' and run['status'] == 'completed'
            and run['conclusion'] == 'success', 'successful selected candidate workflow required')
    jobs = actions.collection(json.loads(actions.api(f'runs/{number}/jobs?filter=all&per_page=100')), 'jobs')
    artifacts = actions.collection(json.loads(actions.api(f'runs/{number}/artifacts?per_page=100')), 'artifacts')
    return run, jobs, artifacts


def read_artifact(inputs, name, artifact_name, reader, maximum):
    run, jobs, artifacts = inputs
    current = actions.only([item for item in jobs if item['name'] == name and item['run_attempt'] == run['run_attempt']],
                           'one job required per selected producer')
    job = execution(run, current, jobs)
    require(job['run_id'] == run['id'] and job['status'] == 'completed' and job['conclusion'] == 'success',
            'matching successful transaction job required')
    artifact = actions.signed_artifact(artifacts, artifact_name, job, run['head_sha'])
    require(0 < artifact['size_in_bytes'] <= maximum, 'transaction report archive size')
    data = actions.api(f"artifacts/{artifact['id']}/zip", maximum)
    require(len(data) == artifact['size_in_bytes'] and actions.sha(data) == digest(artifact['digest']),
            'transaction report archive integrity')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        public = reader(actions.Reports(archive))
    return {'job': job['id'], 'attempt': job['run_attempt'], 'artifact': artifact['id'],
            'archiveDigest': artifact['digest'], **public}


def collect(number, source):
    require(re.fullmatch(r'[a-f0-9]{40}', source), 'exact compiler checkout required')
    inputs = run_inputs(number, 'developer-tools')
    run = inputs[0]
    require(run['head_sha'] == source and run['event'] in ('push', 'workflow_dispatch')
            and run['head_branch'] == 'development', 'selected development developer-tools build required')
    guests = {}
    for language in LANGUAGES:
        guests[language] = read_artifact(inputs, f'Guest tool bundle and maintained application builds ({language})',
            f'developer-{language}-transaction-build-{source}',
            lambda reports, lang=language: compiler(reports, lang, source), 1024 * 1024)
    require(len({row['toolBundle'] for row in guests.values()}) == len(LANGUAGES), 'repeated transaction compiler bundle')
    return {'schemaVersion': 'latent.transaction-build-matrix.v1', 'run': number, 'checkout': source,
            'hostAbi': TRANSACTION_HOST_ABI, 'languages': guests, 'nodeExecution': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--developer-run', type=int, required=True)
    parser.add_argument('--checkout', required=True)
    parser.add_argument('--packaged-run', type=int)
    args = parser.parse_args()
    try:
        result = collect(args.developer_run, args.checkout)
        if args.packaged_run is not None:
            from tools.transaction_installed_matrix import installed
            result['installed'] = installed(args.packaged_run, result)
        print(json.dumps(result, sort_keys=True))
    except (ValueError, KeyError, TypeError, IndexError, OSError, zipfile.BadZipFile) as error:
        parser.error(str(error) if type(error) is ValueError else 'invalid transaction artifact')


if __name__ == '__main__':
    main()
