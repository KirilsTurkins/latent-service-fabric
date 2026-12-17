"""Report signed standard-socket results from the existing language workflow jobs at one commit."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import zipfile

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.application_dependencies import MAX_LOCK
from tools import sdk_network_cases as cases, sdk_network_tls
from tools.build_process import run_bounded_result
from tools.rust_capsule_project import decode_json

REPOSITORY = 'KirilsTurkins/latent-service-fabric'
API = 'repos/' + REPOSITORY + '/actions/'
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_MEMBER = 2 * 1024 * 1024
CHECKOUT = re.compile(rb'(?m)^[^\n]*\[command\][^\n]*git log -1 --format=%H\r?\n[0-9T:.\-]+Z ([0-9a-f]{40})\r?$')

# The C workflow builds both C and Rust clients against its installed provider.
OWNERS = {
    'c-stream-authority': ('Signed C standard sockets and canonical stream grants',
                           'c-stream-authority', (cases.c, cases.rust)),
    'go-smtp-tls-runtime': ('Actual ordinary SMTP and verified guest TLS over declared TCP',
                            'go-smtp-tls-runtime', (cases.go,)),
    'java-standard-socket': ('Ordinary Java Socket against the installed TCP provider',
                             'java-standard-socket', (cases.java,)),
    'dotnet-standard-socket': ('NativeAOT TcpClient against the installed TCP provider',
                               'dotnet-standard-socket', (cases.dotnet,)),
    'typescript-guest': ('Published TCP client with an authenticated standalone grant',
                         'signed-stream-reachability', (cases.typescript,)),
}


def sha(data):
    return 'sha256:' + hashlib.sha256(data).hexdigest()


def api(route, maximum=2 * 1024 * 1024):
    result = run_bounded_result(['gh', 'api', API + route], Path.cwd(), os.environ, 150, maximum)
    if result.returncode:
        raise ValueError('GitHub API request failed for ' + route.split('?')[0])
    return result.stdout


def collection(data, key):
    rows = data[key]
    cases.require(isinstance(rows, list) and data['total_count'] == len(rows) <= 100,
                  'incomplete GitHub ' + key)
    return rows


def only(rows, reason):
    cases.require(len(rows) == 1, reason)
    return rows[0]


def source_checkout(log, commit):
    first = CHECKOUT.search(log)
    cases.require(first is not None and first.group(1).decode('ascii') == commit,
                  'the job checkout differs from the requested commit')


class Reports:
    def __init__(self, archive):
        self.archive = archive
        self.members = {}
        self.read_digests = {}
        rows = archive.infolist()
        cases.require(len(rows) <= 8192, 'excessive artifact members')
        for row in rows:
            cases.require(row.filename not in self.members, 'duplicate artifact member')
            self.members[row.filename] = row

    def read_programme(self, directory, entry):
        # Uploading an additional product moves the original output under its
        # directory in Actions' archive. Preserve each actual member path in
        # the report and reject competing copies of the programme.
        nested = directory + '/' + entry
        cases.require((entry in self.members) != (nested in self.members),
                      'missing or ambiguous programme root for ' + directory)
        if entry in self.members:
            return self.read
        return lambda name, *args: self.read(directory + '/' + name, *args)

    def read(self, name, expected_digest=None):
        return decode_json(self.read_bytes(name, expected_digest))

    def read_bytes(self, name, expected_digest=None):
        row = self.members.get(name)
        limit = MAX_LOCK if name.endswith('/application-dependencies.json') else MAX_MEMBER
        cases.require(row is not None and 0 < row.file_size <= limit, 'missing or excessive member ' + name)
        with self.archive.open(row) as source:
            data = source.read(limit + 1)
        cases.require(len(data) == row.file_size, 'incomplete artifact member ' + name)
        identity = sha(data)
        if expected_digest is not None:
            cases.require(identity == cases.digest(expected_digest), 'original record digest differs for ' + name)
        self.read_digests[name] = identity
        return data


def completed_job(run, job_name):
    run_id, attempt = run['id'], run['run_attempt']
    jobs = collection(json.loads(api(f'runs/{run_id}/attempts/{attempt}/jobs?per_page=100')), 'jobs')
    matches = [row for row in jobs if row['name'] == job_name]
    if not matches:
        return None
    job = only(matches, 'ambiguous signed job')
    cases.require(job['run_id'] == run_id and job['status'] == 'completed', 'original signed job is incomplete')
    return job


def signed_artifact(artifacts, name, job, commit):
    start = datetime.fromisoformat(job['started_at'])
    end = datetime.fromisoformat(job['completed_at'])
    artifact = only([row for row in artifacts if row['name'] == name
                     and start <= datetime.fromisoformat(row['created_at']) <= end],
                    'expected one signed artifact from this job attempt')
    cases.require(not artifact['expired'] and artifact['workflow_run']['id'] == job['run_id']
                  and artifact['workflow_run']['head_sha'] == commit,
                  'artifact differs from the original job attempt')
    return artifact


RUST_SOCKETS = 'Signed Rust standard sockets and SMTP'
SHARED_HOST = 'Build the shared stream node and guest tools'


def host_identity(reports):
    row = reports.members.get('stream-host.sha256')
    names = ('capsule_authoring', 'capsule_contracts', 'latent', 'latentd', 'package')
    cases.require(row is not None and 0 < row.file_size <= 512, 'missing shared stream host identity')
    raw = reports.archive.read(row)
    pattern = ''.join(f'([a-f0-9]{{64}})  {name}\n' for name in names)
    match = re.fullmatch(pattern.encode('ascii'), raw)
    cases.require(match is not None, 'invalid shared stream host identity')
    return {name: 'sha256:' + value.decode('ascii') for name, value in zip(names, match.groups(), strict=True)}


def inspect_run(run, commit, *, catalogue=False):
    job_name, artifact_prefix, readers = OWNERS[Path(run['path']).stem]
    cases.require(run['repository']['full_name'] == REPOSITORY and run['head_sha'] == commit,
                  'workflow belongs to a different source')
    cases.require(run['status'] == 'completed' and run['conclusion'] == 'success', 'workflow has not passed')
    cases.require(run['event'] in ('pull_request', 'workflow_dispatch'), 'unexpected workflow trigger')
    run_id, attempt = run['id'], run['run_attempt']
    programme = {'workflow': run['path'], 'run': run_id, 'attempt': attempt, 'runUrl': run['html_url']}
    job = completed_job(run, job_name)
    if job is None:
        return {**programme, 'status': 'not-run'}
    if artifact_prefix == 'c-stream-authority':
        rust = completed_job(run, RUST_SOCKETS)
        if rust is not None:
            return parallel_streams(run, commit, programme, job, rust, catalogue)
    return inspect_clients(run_id, commit, programme, job, artifact_prefix, readers, catalogue)


def parallel_streams(run, commit, programme, c_job, rust_job, catalogue):
    host = completed_job(run, SHARED_HOST)
    cases.require(host and host['conclusion'] == 'success', 'missing shared stream host build')
    source_checkout(api(f"jobs/{host['id']}/logs", 32 * 1024 * 1024), commit)
    programme.update(hostJob=host['id'], hostJobUrl=host['html_url'], checkout=commit, status='passed',
                     languages={}, guestTls={}, jobsByLanguage={})
    for reader, job, prefix in ((cases.c, c_job, 'c-stream-authority'), (cases.rust, rust_job, 'rust-stream-authority')):
        part = inspect_clients(run['id'], commit, {}, job, prefix, (reader,), catalogue, shared=True)
        cases.require(part.get('status') == 'passed', 'missing signed stream client')
        identity = part.pop('sharedHost')
        cases.require(programme.setdefault('sharedHost', identity) == identity, 'stream host changed between clients')
        cases.require(all(v['nodeResidency'] and v['nodeResidency']['node']['executableSha256'] == identity['latentd']
                          for v in part['languages'][reader.__name__]), 'observed stream node differs from shared build')
        for field in ('languages', 'guestTls', 'socketCatalogue'):
            if field in part:
                programme.setdefault(field, {}).update(part.pop(field))
        for key in list(part):
            if key not in ('status', 'job', 'jobUrl', 'checkout', 'jobLogDigest', 'artifact', 'archiveDigest', 'members'):
                programme[key] = part.pop(key)
        programme['jobsByLanguage'][reader.__name__] = part
    return programme


def inspect_clients(run_id, commit, programme, job, artifact_prefix, readers, catalogue, *, shared=False):
    programme.update(job=job['id'], jobUrl=job['html_url'])
    if job['conclusion'] == 'skipped':
        return {**programme, 'status': 'not-run'}
    cases.require(job['conclusion'] == 'success', 'original signed job has not passed')
    log = api('jobs/' + str(job['id']) + '/logs', 32 * 1024 * 1024)
    source_checkout(log, commit)
    artifacts = collection(json.loads(api(f'runs/{run_id}/artifacts?per_page=100')), 'artifacts')
    artifact = signed_artifact(artifacts, artifact_prefix + '-' + commit, job, commit)
    cases.require(0 < artifact['size_in_bytes'] <= MAX_ARCHIVE, 'signed archive exceeds the download limit')
    data = api('artifacts/' + str(artifact['id']) + '/zip', MAX_ARCHIVE)
    cases.require(len(data) == artifact['size_in_bytes'] and sha(data) == cases.digest(artifact['digest']),
                  'artifact size or digest differs from GitHub')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        reports = Reports(archive)
        if shared:
            programme['sharedHost'] = host_identity(reports)
        observations, encrypted = {}, {}
        for reader in readers:
            read = reports.read_programme('java-standard-socket', 'node/mail/result.json') if reader is cases.java else reports.read
            variants = reader(read, checkout=commit) if reader in (cases.typescript, cases.go) else reader(read)
            if reader is cases.dotnet and 'runtimeCost' in (variants[0]['nodeResidency'] or {}):
                variants[0]['managedSocket'] = cases.managed_socket_costs(read, read('dotnet-mailkit-host/qualification.json'))
            if len(variants) > 1:
                cases.require(len({v['coordinate'] for v in variants}) == len(variants),
                              'outside library coordinates did not vary')
            observations[reader.__name__] = variants
            if catalogue:
                from tools.sdk_network_catalogue import entries
                programme.setdefault('socketCatalogue', {})[reader.__name__] = entries(read, reader.__name__, variants)
            encrypted[reader.__name__] = sdk_network_tls.observations(reader.__name__, reports)
        mail = sdk_network_tls.mail_delivery(reports, encrypted['typescript']) if 'typescript' in encrypted else {}
        if 'java' in encrypted:
            mail.update(sdk_network_tls.java_smtp(reports, encrypted['java'], observations['java']))
        curl = cases.curl_recovery(reports) if 'c' in observations else {}
    return {**programme, 'status': 'passed', 'checkout': commit, 'jobLogDigest': sha(log),
            'artifact': artifact['id'], 'archiveDigest': artifact['digest'],
            'members': reports.read_digests, 'languages': observations, 'guestTls': encrypted, **mail, **curl}


def collect(commit, run_ids, *, catalogue=False):
    cases.require(re.fullmatch(r'[0-9a-f]{40}', commit) is not None, 'expected a full source commit')
    cases.require(len(run_ids) <= len(OWNERS) and len(set(run_ids)) == len(run_ids), 'duplicate or excessive run IDs')
    selected = {}
    for run_id in run_ids:
        cases.require(type(run_id) is int and run_id > 0, 'invalid run ID')
        run = json.loads(api('runs/' + str(run_id)))
        owner = Path(run['path']).stem
        cases.require(run['id'] == run_id and owner in OWNERS and run['path'] == '.github/workflows/' + owner + '.yml'
                      and owner not in selected and run['head_sha'] == commit, 'unexpected workflow or source commit')
        selected[owner] = run
    report = {'schemaVersion': 'latent.sdk.signed-network-programmes.v1', 'repository': REPOSITORY,
              'commit': commit, 'programmes': {}, 'languages': {}}
    for owner, (job_name, _, readers) in OWNERS.items():
        run = selected.get(owner)
        programme = {'workflow': '.github/workflows/' + owner + '.yml', 'status': 'not-run'}
        if run is not None:
            cases.require(run['repository']['full_name'] == REPOSITORY and
                          run['event'] in ('pull_request', 'workflow_dispatch'), 'unexpected source or workflow trigger')
            programme.update(run=run['id'], attempt=run['run_attempt'], runUrl=run['html_url'])
            if run['status'] != 'completed':
                programme['status'] = 'in-progress'
            elif run['conclusion'] != 'success':
                programme.update(status='workflow-failed', conclusion=run['conclusion'])
                job = completed_job(run, job_name)
                if owner == 'c-stream-authority' and (not job or job['conclusion'] in ('skipped', 'success')):
                    for candidate in (SHARED_HOST, RUST_SOCKETS):
                        other = completed_job(run, candidate)
                        if other and other['conclusion'] not in ('skipped', 'success'):
                            job = other
                            break
                if job is not None:
                    programme.update(job=job['id'], jobUrl=job['html_url'], jobConclusion=job['conclusion'],
                                     failedSteps=[step['name'] for step in job['steps'] if step['conclusion'] == 'failure'])
            else:
                programme = inspect_run(run, commit, catalogue=catalogue)
        report['programmes'][owner] = programme
        for reader in readers:
            report['languages'][reader.__name__] = {'status': programme['status'], 'workflow': owner,
                                                     'run': run['id'] if run is not None else None}
    variants = [variant for programme in report['programmes'].values()
                for entries in programme.get('languages', {}).values() for variant in entries]
    report['costCoverage'] = {'installedClients': len(variants),
                              'sourceResolution': sum(row['sourceResolution'] is not None for row in variants),
                              'nodeResidency': sum(row['nodeResidency'] is not None for row in variants),
                              'componentBytes': sum(row['buildCosts']['componentBytes'] is not None for row in variants),
                              'authoringSeconds': sum(row['buildCosts']['authoringSeconds'] is not None for row in variants),
                              'releasePreparation': sum(row['releasePreparation'] is not None for row in variants)}
    report['complete'] = all(row['status'] == 'passed' for row in report['languages'].values())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--run', action='append', type=int, default=[], help='An existing signed workflow run ID')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--catalogue', type=Path, help='Also retain published package identities and render a complete Markdown catalogue')
    args = parser.parse_args()
    report = collect(args.commit, args.run, catalogue=args.catalogue is not None)
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(report, output, indent=2)
        output.write('\n')
    if args.catalogue is not None and report['complete']:
        from tools.sdk_network_catalogue import markdown
        rendered = markdown(report)
        with args.catalogue.open('x', encoding='utf-8', newline='\n') as output:
            output.write(rendered)
    for language, row in report['languages'].items():
        print(language, row['status'])
    return 0 if report['complete'] else 2


if __name__ == '__main__':
    sys.exit(main())
