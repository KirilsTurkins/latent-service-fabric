"""Read an approved packaged schedule without installing or executing candidates."""
import io
import json
import zipfile

from tools import sdk_network_qualification as actions
from tools.sdk_network_cases import digest, require

JOBS = {'windows': 'Actual packaged Windows and WSL2 schedule',
        'linux': 'Actual packaged direct Linux and explicit SSH schedule'}
SELECTION = 'packaged-support/selection.json'
RECEIPTS = {
    'windows': {'packaged-observation/observation.json': 'windows-probe',
                'packaged-recovery/observation.json': 'recovery-probe'},
    'linux': {'packaged-linux/observation.json': 'linux-probe',
              'packaged-linux/host-observation.json': 'linux-container',
              'packaged-devcontainer/observation.json': 'devcontainer-probe',
              'packaged-devcontainer/host-observation.json': 'devcontainer-host'},
}


def candidate_runs(plan, source, developer_id):
    require(plan['independentPolicyApproved'] is True and plan['consentProvisionAndInstall'] is True
            and plan['sourceCommit'] == source and plan['candidateRuns']['developer']['id'] == developer_id,
            'packaged schedule differs from the selected developer build')
    result = {}
    for kind, workflow in [('developer', 'developer-tools'), ('runtime', 'native-runtime')]:
        policy = plan[f'approved{kind.title()}Policy']
        candidate = plan['candidateRuns'][kind]
        require(candidate['sourceCommit'] == policy['sourceCommit'] == source
                and candidate['conclusion'] == 'success' and type(candidate['id']) is int
                and policy['repository'] == actions.REPOSITORY and policy['purpose'] == 'candidate'
                and policy['workflow'] == f'.github/workflows/{workflow}.yml'
                and policy['version'] == plan['version'], 'mixed packaged candidate selection')
        result[kind] = candidate['id']
    return result


def installed(item, source):
    tools = item['tools']
    tests = item['tests']
    require(tools['publisherAuthenticated'] is True and tools['sourceCommit'] == source
            and tests['passed'] is True and tests['results']
            and all(case['status'] == 'passed' for case in tests['results']), 'unverified installed application')
    return {'helper': digest(item['helperSha256']), 'nodeCases': len(tests['results'])}


def outside_project(item, source):
    if 'outsideProject' not in item:
        return {'status': 'not-run'}
    outside = item['outsideProject']
    result = installed({**item, 'tests': outside['tests']}, source)
    transfer, build = outside['transfer'], outside['build']
    component = digest(build['artifacts']['component'])
    require(outside['passed'] is True and outside['shutdown']['reaped'] is True
            and item['profile']['admission'] == 'trusted-local'
            and result['nodeCases'] == 3 and outside['greeting'] == 'From local crates, Ada!'
            and transfer['artifacts'] >= 2 and transfer['bytes'] > 0
            and transfer['platformLock'] == item['authoredSource']['app/sdk-lock.json']
            and build['source'] == digest(transfer['snapshot'])
            and build['recipe'] == digest(transfer['recipe']) != item['build']['recipe']
            and outside['deployment']['componentDigest'] == component != item['build']['artifacts']['component'],
            'installed outside project did not match the reviewed transfer')
    return {**result, 'status': 'passed', 'component': component,
            'lock': digest(transfer['lock']), 'snapshot': build['source'], 'objects': digest(transfer['objects']),
            'artifacts': transfer['artifacts'], 'bytes': transfer['bytes']}


def windows(report, source, languages):
    require(report['distroAfterPurge']['registered'] is False
            and set(report['languages']) == set(languages)
            and report['portableExecution'] == 'native-windows-after-owned-wsl-distribution-purge',
            'missing WSL or native portable test')
    results = {}
    for language, item in report['languages'].items():
        row = installed(item, source)
        portable = item['portable']
        def common(result):
            return [(case['id'], case['status'], case['category'], case['payloadSha256'])
                    for case in result['results']]
        require(portable['passed'] is True and portable['environment'] == 'portable'
                and portable['cleanup'] == 'owned-native-host-reaped'
                and common(portable) == common(item['tests']), 'portable outcomes differ from WSL')
        results[language] = {**row, 'portableCases': len(portable['results'])}
    return {'applications': results, 'distributionPurged': True,
            'outsideRustProject': outside_project(report.get('newcomerApplication', {}), source)}


def linux(report, source):
    backends = report['backends']
    require(set(backends) == {'linux', 'ssh'} and all(row['passed'] is True for row in backends.values())
            and report['environment'] == 'fresh-ubuntu-24.04-os-container-with-network-none'
            and len(report['absentHostCompilers']) == 9, 'missing isolated Linux or SSH run')
    results = {name: installed(row['application'], source) for name, row in backends.items()}
    captured = backends['linux']['application']['separateOfflineAuthoring']
    require(captured['publisherAuthenticated'] is True and captured['artifacts'] >= 2
            and captured['wrongLock'] == 'dependency-lock-identity-mismatch'
            and captured['build'] == 'not-run-in-disconnected-container', 'missing separate Rust transfer')
    return {'rustBackends': results, 'offlineRustTransfer': {
        'lock': digest(captured['lock']), 'artifacts': captured['artifacts'], 'build': captured['build']}}


def devcontainer(report, source):
    item = report['application']
    require(len(report['absentCompilers']) == 9 and item['down']['reaped'] is True
            and item['finalDown']['reaped'] is True
            and report['cleanup'] == 'owned-remote-node-reaped-workspace-purged-client-state-retained',
            'missing isolated devcontainer restart or cleanup')
    return {**installed(item, source), 'editorTasks': digest(report['editorTasksSha256']),
            'remoteNodeReaped': True}


def recovery(report, source):
    concurrent = report['concurrent']
    require(report['phase'] == 'complete' and report['distroStopped']['running'] is False
            and concurrent['controllerUnchanged'] is True and concurrent['actorUnchanged'] is True
            and report['expiry']['otherWorkspaceDeploymentUnchanged'] is True,
            'recovery conflict or cleanup unconfirmed')
    cases = {}
    for kind, code in [('expiry', 'original-activation-receipt-unavailable-no-replay'),
                       ('unknown', 'original-operation-unknown-or-expired-no-replay')]:
        workspace = report['workspaces'][kind]
        outcome = report[kind]['noReplay']
        require(outcome['recovery']['code'] == code and outcome['recovery']['uncertain'] is True
                and outcome['effectReplay'] is False and outcome['sameOriginalRetained'] is True
                and outcome['journalBefore'] == outcome['journalAfter'] == workspace['retainedJournal']
                and workspace['shutdown']['reaped'] is True, 'uncertain operation was not preserved')
        cases[kind] = {**installed(workspace, source), 'code': code, 'effectReplay': False}
    return {'cases': cases, 'conflictingDeploymentPreserved': True, 'distributionStopped': True}


def unpack(data, platform, source, languages):
    # The conductor permits 16 MiB per receipt. Never copy full job payloads,
    # workspace paths, command arguments or arbitrary failure strings to the report.
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = actions.Reports(archive).members
        def read(name):
            require(0 < members[name].file_size <= 16 * 1024**2, 'packaged observation exceeds conductor limit')
            return json.loads(archive.read(name))
        selection = read(SELECTION)
        result = {}
        for path, kind in RECEIPTS[platform].items():
            report = read(path)
            require(report['schemaVersion'] == f'latent.dev.packaged-{kind}.v1'
                    and report['passed'] is True and report['sourceCommit'] == source,
                    'packaged schedule did not pass on this source')
            if kind.endswith('-probe'):
                require(report['sourceCheckoutUsedByApplication'] is False and report['runtimeCompiled'] is False,
                        'expected installed products')
            if kind == platform + '-probe':
                result.update(windows(report, source, languages) if platform == 'windows' else linux(report, source))
            elif kind == 'devcontainer-probe':
                result['devcontainer'] = devcontainer(report, source)
            elif kind == 'recovery-probe':
                result['recovery'] = recovery(report, source)
        return selection, result


def collect(run_id, dependencies):
    source = dependencies['checkout']
    require(dependencies['complete'] and dependencies['head'] == source, 'expected a complete candidate build')
    run = json.loads(actions.api(f'runs/{run_id}'))
    require(run['id'] == run_id and run['event'] == 'workflow_dispatch'
            and run['repository']['full_name'] == actions.REPOSITORY
            and run['path'] == '.github/workflows/developer-packaged-qualification.yml',
            'unexpected packaged workflow')
    artifacts = actions.collection(json.loads(actions.api(f'runs/{run_id}/artifacts?per_page=100')), 'artifacts')
    result = {'run': run_id, 'attempt': run['run_attempt'], 'source': source, 'conductor': run['head_sha'],
              'workflowConclusion': run['conclusion'], 'platforms': {}}
    selected = None
    for platform, name in JOBS.items():
        row = result['platforms'][platform] = {'status': 'not-run'}
        if run['status'] != 'completed':
            row.update(status='in-progress')
            continue
        job = actions.completed_job(run, name)
        if not job or job['conclusion'] == 'skipped':
            continue
        row.update(job=job['id'], status=job['conclusion'])
        if job['conclusion'] != 'success':
            continue
        artifact_name = f"packaged-{platform}-observation-{run_id}-{run['run_attempt']}"
        artifact = actions.signed_artifact(artifacts, artifact_name, job, run['head_sha'])
        require(0 < artifact['size_in_bytes'] <= actions.MAX_ARCHIVE, 'invalid packaged archive size')
        data = actions.api(f"artifacts/{artifact['id']}/zip", actions.MAX_ARCHIVE)
        require(len(data) == artifact['size_in_bytes'] and actions.sha(data) == digest(artifact['digest']),
                'packaged archive integrity')
        plan, observation = unpack(data, platform, source, dependencies['languages'])
        require(plan['conductorSourceCommit'] == run['head_sha'] and (selected is None or selected == plan),
                'different packaged conductor or policy')
        selected = plan
        result['candidateRuns'] = candidate_runs(plan, source, dependencies['run'])
        row.update(status='passed', artifact=artifact['id'], archiveDigest=artifact['digest'], **observation)
    result['passed'] = run['conclusion'] == 'success' and all(
        row['status'] == 'passed' for row in result['platforms'].values())
    return result
