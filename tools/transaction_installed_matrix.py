"""Join the installed schedules to the selected compiler bundle without running downloaded code."""

import json
import re

from tools import sdk_network_qualification as actions
from tools.dev_packaged_transaction import SOURCES
from tools.dev_workflow.common import TRANSACTION_HOST_ABI
from tools.sdk_network_cases import digest, require
from tools.sdk_packaged_installation import JOBS, SELECTION, candidate_runs, recovery
from tools.transaction_build_matrix import LANGUAGES, read_artifact, run_inputs

ADDITIONAL = {'dotnet': '.NET', 'go': 'Go', 'java': 'Java', 'rust': 'Rust', 'typescript': 'TypeScript'}


def windows_cost(commands):
    samples = [item['windowsProcess'] for item in commands if item.get('windowsProcess') is not None]
    measured = [item for item in samples if item['available'] is True]
    require(measured and all(item['scope'] == 'windows-direct-process'
            and all(type(item[key]) is int and item[key] >= 0 for key in ('user100ns', 'system100ns')) for item in measured),
            'missing direct Windows controller measurements')
    peaks = [row['peakWorkingSetBytes'] for row in measured if 'peakWorkingSetBytes' in row]
    return {'scope': 'windows-direct-process', 'processes': len(measured),
            'timingUnavailable': len(samples) - len(measured), 'noProcessObservation': len(commands) - len(samples),
            'user100ns': sum(row['user100ns'] for row in measured), 'system100ns': sum(row['system100ns'] for row in measured),
            'memorySamples': len(peaks), 'largestPeakWorkingSetBytes': max(peaks, default=None)}


def checked_decisions(value):
    """Check original identities without comparing the current remaining lifetime."""
    if value['installedOperator'] is False:
        return False
    original = value['rejected']['transactionCommand']
    lost = value['discarded']
    observed = value['originalOutcomes']
    rejected, committed = observed['rejected'], observed['committed']
    effect = value['observedEffect']
    identity = ('commandId', 'attemptId', 'receiptId')
    require(value['installedOperator'] is True and rejected['clientKey'] == original['clientKey'] != lost['operation']
            and rejected['disposition'] == 'COMMAND_OUTCOME_REJECTED' and rejected['applicationStateCommitted'] is False
            and rejected['effectIds'] == [] and rejected['receiptId'] is original['receiptId'] is None
            and all(rejected[key] == original[key] and rejected[key] for key in ('commandId', 'attemptId'))
            and observed['wrongEffect'] == 'transaction-status-effect-not-in-original-commit'
            and committed['clientKey'] == lost['operation'] and committed['disposition'] == 'COMMAND_OUTCOME_COMMITTED'
            and committed['applicationStateCommitted'] is True
            and all(committed[key] == lost['commit'][key] and committed[key] for key in identity)
            and all(committed[key] == lost[key] for key in ('commandId', 'attemptId'))
            and committed['effectIds'] == lost['commit']['effectIds'] == [effect['effectId']]
            and effect['disposition'] == 'EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED' and effect['dispatchAttempt'] == 1,
            'different original decisions or provider acknowledgement')
    return True


def portable_refusal(value, frontend):
    boundary = value['portableBoundary']
    exported = boundary['export']
    refusal = boundary['refusal']
    require(value['target'] == 'wsl' and boundary['bundle'] == frontend['bundle']
            and exported['source'] == 'exact-owned-build-read-only-export'
            and set(exported['files']) == {'component', 'capsule', 'contracts'}
            and all(digest(row['sha256']) == value['build']['artifacts'][key]
                    for key, row in exported['files'].items())
            and refusal['uncertain'] is False and refusal['code'] == 'portable-transaction-profile-not-qualified',
            'portable refusal must cover the selected Windows frontend and the original WSL build')
    return refusal['code']


def application(value, matrix, language, target):
    selected, build, install = value['tools'], value['build'], value['installation']
    compiler = matrix['languages'][language]
    template = compiler['templates']['transactional-aggregate']
    require(value['passed'] is True and value['target'] == target and value['language'] == selected['language'] == language
            and selected['publisherAuthenticated'] is True and selected['hostAbi'] == build['hostAbi'] == TRANSACTION_HOST_ABI
            and selected['sourceCommit'] == install['sourceCommit'] == build['template']['revision'] == matrix['checkout']
            and selected['version'] == install['version'] and install['profile'] == 'local-experimental-v1'
            and 'sha256:' + selected['bundle'] == compiler['toolBundle']
            and build['template']['sha256'] == template['template'] and build['toolInventory'] == template['toolInventory'],
            'installed runtime, compiler or template differs from reviewed selection')
    stopped = value['afterCreate']
    require(stopped['state'] == 'stopped' and stopped['reaped'] is True and stopped['cleanShutdown'] is True
            and stopped['dataRetained'] is True and stopped['node']
            and value['management']['state'] == value['active']['state'] == 'ready'
            and value['management']['node'] == stopped['node'] == value['active']['node'],
            'missing retained namespace activation restart')
    publication = value['publication']
    component = digest(build['artifacts']['component'])
    require(component == publication['componentDigest'] and publication['deployed'] is False
            and value['activation']['activated'] is True and value['namespace']['audited'] is True
            and all(value[key]['publication'] == publication['publication']
                    for key in ('activation', 'review', 'authority', 'deployment', 'retained')),
            'not the original signed transaction publication')
    require(all(value[name]['status'] == 'passed' for name in ('firstRead', 'rejected', 'freshRead')),
            'missing rejection or read scenario')
    lost, retained = value['discarded'], value['retained']
    event = retained['accepted']
    require(lost['applications'] == 1 and lost['accepted'] == event and event['sequence'] == 1
            and lost['commit']['effectIds'] == [event['effectId']] and retained['retainedCount'] == '1'
            and all(lost[key] == retained[key] and lost[key] for key in ('commandId', 'attemptId')),
            'lost original result, repeated delivery or missing retained read')
    require(value['retirement']['peerRetired'] is True and value['purge']['state'] == 'purged',
            'incomplete owned workspace retirement')
    require(value['watchExercised'] is True, 'missing compiler failure and correction')
    original, preserved = digest(value['originalSource']), digest(value['preservedSource'])
    failed = value['failedEdit']
    require(failed['phase'] == 'build' and failed['uncertain'] is False
            and failed['path'] == SOURCES[language] and failed['code'] == 'guest-build-failed-last-deployment-retained',
            'unconfirmed failure in the selected guest source')
    final = value['finalDown']
    edited = digest(value['editedComponent'])
    require(edited != component and preserved != original and value['correctedBuild']
            and value['afterEditRestart'] == value['afterEdit'] == {**retained, 'afterEdit': True}
            and final['node'] == stopped['node'] and final['state'] == 'stopped' and final['reaped'] is True
            and final['cleanShutdown'] is True and final['dataRetained'] is True, 'lost last deployed revision')
    return {'language': language, 'backend': target, 'component': component,
            'application': digest(build['source']), 'packager': digest(build['packager']),
            'runtime': digest(install['archiveSha256']), 'manifest': digest(install['releaseManifestSha256']),
            'compiler': compiler['toolBundle'], 'recovered': True, 'eventPayload': digest(event['payloadSha256']),
            'originalKeyLookups': checked_decisions(value), 'editAndFailure': True, 'editedComponent': edited,
            'editedSource': preserved, 'purged': True}


def read_report(reports, path, kind, source):
    require(0 < reports.members[path].file_size <= 16 * 1024**2, 'oversized packaged observation')
    with reports.archive.open(path) as stream:
        raw = stream.read(16 * 1024**2 + 1)
    require(len(raw) == reports.members[path].file_size, 'incomplete packaged observation')
    value = json.loads(raw)
    require(value['schemaVersion'] == f'latent.dev.packaged-{kind}.v1' and value['sourceCommit'] == source
            and value['passed'] is True, 'failed or mixed packaged host observation')
    if kind.endswith('-probe'):
        require(value['sourceCheckoutUsedByApplication'] is False and value['runtimeCompiled'] is False,
                'installed applications must run outside checkout')
    return value


def schedule(reports, matrix, key, conductor):
    plan = reports.read(SELECTION)
    source = matrix['checkout']
    runs = candidate_runs(plan, source, matrix['run'])
    require(plan['conductorSourceCommit'] == conductor, 'different packaged conductor')
    result = {'candidates': runs, 'selection': reports.read_digests[SELECTION]}
    if key == 'windows':
        report = read_report(reports, 'packaged-observation/observation.json', 'windows-probe', source)
        recovered = read_report(reports, 'packaged-recovery/observation.json', 'recovery-probe', source)
        require(recovered['frontend']['bundle'] == report['frontend']['bundle']
                and 'transactionApplication' not in report, 'different or duplicate Windows schedule')
        control = recovered['transactionApplication']
        result['wsl'] = application(control, matrix, 'c', 'wsl')
        result['portableRefusal'] = portable_refusal(control, recovered['frontend'])
        result['recovery'] = recovery(recovered, source)
        result['frontend'] = windows_cost(report['commands'])
        result['recoveryFrontend'] = windows_cost(recovered['commands'])
        return result
    language = 'c' if key == 'linux' else key
    host = read_report(reports, 'packaged-linux/host-observation.json', 'linux-container', source)
    require(host['containerShutdown'] == {'stopped': True, 'exitCode': 0}, 'unconfirmed Linux host shutdown')
    report = read_report(reports, 'packaged-linux/observation.json', 'linux-probe', source)
    require(report['transactionLanguage'] == language, 'unexpected Linux compiler')
    direct = report['backends']['linux']['transactionApplication']
    result['direct'] = application(direct, matrix, language, 'direct')
    if key == 'linux':
        result['ssh'] = application(report['backends']['ssh']['transactionApplication'], matrix, 'c', 'ssh')
        read_report(reports, 'packaged-devcontainer/host-observation.json', 'devcontainer-host', source)
        container = read_report(reports, 'packaged-devcontainer/observation.json', 'devcontainer-probe', source)
        result['container'] = application(container['transactionApplication'], matrix, 'c', 'container')
        clients = direct['externalClientSelections']
        require(clients['execution'] is False and set(clients['clients']) == set(LANGUAGES)
                and clients['sourceCommit'] == source and clients['releaseManifestSha256'] == result['direct']['manifest'],
                'client distribution must match the installed runtime')
        result['clientSelections'] = {name: digest(clients['clients'][name]) for name in LANGUAGES}
    return result


def installed(number, matrix):
    inputs = run_inputs(number, 'developer-packaged-qualification')
    run = inputs[0]
    require(run['event'] == 'workflow_dispatch' and re.fullmatch('[a-f0-9]{40}', run['head_sha']),
            'selected approved packaged schedule required')
    jobs = {**JOBS, **{key: f'Packaged {name} transaction on Linux' for key, name in ADDITIONAL.items()}}
    selections = {}
    for key, name in jobs.items():
        prefix = ('packaged-' if key in JOBS else 'transaction-') + key
        selections[key] = read_artifact(inputs, name, f"{prefix}-observation-{number}-{run['run_attempt']}",
            lambda reports, lane=key: schedule(reports, matrix, lane, run['head_sha']), actions.MAX_ARCHIVE)
    require(len({row['selection'] for row in selections.values()}) == 1, 'mixed approved policy selections')
    identities = {(row[target]['runtime'], row[target]['manifest']) for row in selections.values()
                  for target in ('direct', 'wsl', 'ssh', 'container') if target in row}
    require(len(identities) == 1, 'mixed installed runtime selections')
    return {'run': number, 'conductor': run['head_sha'], 'schedules': selections}
