"""Collect the six existing typed HTTP suites at a common checkout, without building guests."""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
import re
import sys
import zipfile

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import sdk_http_cases as cases, sdk_network_qualification as actions
from tools import sdk_managed_runtime as runtime
from tools.sdk_network_cases import digest, require

OWNERS = {
    'c-guest-authoring': ('Signed C standard clock and entropy profile', cases.c),
    'dotnet-guest': ('NativeAOT component qualification', cases.dotnet),
    'go-guest': ('Go runtime and complete capsule qualification', cases.go),
    'java-guest-feasibility': ('Actual Java sources, SDK ownership and enforced node', cases.java),
    'rust-worker-http-sdk': ('Build and execute the ordinary Cargo two-pool HTTP application', cases.rust),
    'typescript-guest': ('Finite signed default Fetch and one-shot JSON bodies', cases.typescript),
}


def download(run, job, prefix, artifacts, checkout):
    actions.source_checkout(actions.api(f"jobs/{job['id']}/logs", 32 * 1024**2), checkout)
    artifact = actions.signed_artifact(artifacts, prefix + '-' + checkout, job, run['head_sha'])
    size = artifact['size_in_bytes']
    require(0 < size <= 8 * 1024**2, 'HTTP report archive too large')
    data = actions.api(f"artifacts/{artifact['id']}/zip", size)
    require(len(data) == size and actions.sha(data) == digest(artifact['digest']), 'HTTP archive integrity')
    return artifact, data


def managed_tasks(run, artifacts, checkout):
    results = {}
    for owner, (name, _, _) in runtime.DOTNET.items():
        job = actions.completed_job(run, name)
        if not job or job['conclusion'] == 'skipped':
            continue
        require(job['conclusion'] == 'success' and job['run_attempt'] == run['run_attempt'],
                'unexpected .NET task job')
        artifact, data = download(run, job, owner, artifacts, checkout)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            reports = actions.Reports(archive)
            results[owner] = {**runtime.dotnet_tasks(reports, checkout, owner),
                              'job': job['id'], 'jobUrl': job['html_url'], 'artifact': artifact['id'],
                              'archiveDigest': artifact['digest'], 'members': reports.read_digests}
    return results


def observations(run, job, reader, checkout):
    prefix = 'rust-worker-http' if reader is cases.rust else 'sdk-http-' + reader.__name__
    archive_list = json.loads(actions.api(f"runs/{run['id']}/artifacts?per_page=100"))
    artifacts = actions.collection(archive_list, 'artifacts')
    artifact, data = download(run, job, prefix, artifacts, checkout)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        reports = actions.Reports(archive)
        extra = {}
        if reader is cases.typescript and any(path.startswith('scheduler/') for path in reports.members):
            result = reader(reports.read, checkout, with_scheduler=True)
        elif reader is cases.c:
            pair = reports.read('qualified.json')
            result = reader(lambda _: pair, checkout)
            if 'threadRuntime' in pair:
                extra['cRuntime'] = runtime.c_workers(pair)
        else:
            result = reader(reports.read, checkout)
        if reader is cases.java and any(path.endswith(('FIBERS-COMPILE.json', 'signed-runtime.log'))
                                        for path in reports.members):
            extra['javaRuntime'] = runtime.java_workers(reports)
        if reader is cases.go and any(path.endswith('-result/receipt.json') for path in reports.members):
            extra['goRuntime'] = runtime.go_runtime(reports.read, checkout)
    if reader is cases.dotnet:
        extra['dotnetRuntime'] = managed_tasks(run, artifacts, checkout)
    return {'artifact': artifact['id'], 'archiveDigest': artifact['digest'],
            'members': reports.read_digests, 'observations': result, **extra}


def collect(head, checkout, runs):
    require(all(re.fullmatch('[0-9a-f]{40}', value) for value in (head, checkout)), 'source identity')
    require(0 < len(runs) <= len(OWNERS) and all(type(run) is int and run > 0 for run in runs),
            'bounded workflow IDs')
    selected = {}
    for run_id in runs:
        run = json.loads(actions.api('runs/' + str(run_id)))
        workflow = Path(run['path']).stem
        require(run['id'] == run_id and run['repository']['full_name'] == actions.REPOSITORY
                and run['head_sha'] == head and run['event'] in ('pull_request', 'workflow_dispatch')
                and (run['event'] == 'pull_request' or checkout == head)
                and workflow in OWNERS and run['path'] == f'.github/workflows/{workflow}.yml'
                and workflow not in selected, 'unexpected or duplicate HTTP source')
        selected[workflow] = run
    languages = {}
    for workflow, (job_name, reader) in OWNERS.items():
        row = languages[reader.__name__] = {'workflow': workflow, 'status': 'not-run'}
        run = selected.get(workflow)
        if not run:
            continue
        row.update(run=run['id'], attempt=run['run_attempt'], url=run['html_url'])
        if run['status'] != 'completed':
            row.update(status='in-progress')
            continue
        job = actions.completed_job(run, job_name)
        if job:
            row.update(job=job['id'], jobUrl=job['html_url'], jobConclusion=job['conclusion'])
        if run['conclusion'] != 'success':
            row.update(status='workflow-failed', conclusion=run['conclusion'])
        elif job and job['conclusion'] != 'skipped':
            require(job['conclusion'] == 'success', 'HTTP owner did not succeed')
            if reader is not cases.rust and not any(
                    step['name'] == 'Retain the signed HTTP reports without the compiler workspace'
                    and step['conclusion'] == 'success' for step in job['steps']):
                row.update(status='report-not-produced')
                continue
            row.update(status='passed', **observations(run, job, reader, checkout))
    return {'schemaVersion': 'latent.sdk.typed-http.v1', 'checkout': checkout, 'head': head,
            'languages': languages, 'complete': all(row['status'] == 'passed' for row in languages.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--head', required=True)
    parser.add_argument('--checkout', required=True)
    parser.add_argument('--run', type=int, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = collect(args.head, args.checkout, args.run)
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    for language, row in result['languages'].items():
        print(language, row['status'])
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    sys.exit(main())
