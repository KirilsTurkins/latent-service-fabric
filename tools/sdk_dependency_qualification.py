"""Collect the six installed dependency workflows without rebuilding a guest."""
import argparse
import io
import json
import math
from pathlib import Path
import re
import sys
import zipfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import sdk_network_qualification as actions
from tools.sdk_network_cases import digest, require

LANGUAGES = ('c', 'dotnet', 'go', 'java', 'rust', 'typescript')
STAGES = ('initial', 'updated', 'removed')
MAX_ARCHIVE = 8 * 1024 * 1024
PROFILES = {
    'c': ('c-context144-sync-cooperative-v1',),
    'dotnet': ('runtime-managed',),
    'go': ('go-component-activation-v3',),
    'java': ('teavm-activation-fibers-v1',),
    'rust': ('rust-standard-owned-thread-v1',),
    'typescript': ('spidermonkey-public-sync-v1', 'spidermonkey-activation-promises-clocks-imports-v1'),
}
CAPACITIES = ('tasks', 'executors', 'queuedWork', 'waits', 'timers', 'results', 'nativeOwners')


def number(value, minimum=0):
    require(type(value) is int and minimum <= value <= 2 ** 53 - 1, 'invalid measurement')
    return value


def build_cost(value):
    measured = {key: number(value[key]) for key in ('elapsedMicros', 'compileMicros', 'snapshotBytes', 'componentBytes')}
    require(measured['compileMicros'] <= measured['elapsedMicros'] and measured['componentBytes'] > 0,
            'invalid build timing or size')
    return measured


def runtime_selection(language, report):
    worker = report.get('workerProfile')
    selection = report.get('runtimeProfile')
    if worker is not None:
        require(language in ('c', 'rust') and not selection and isinstance(worker, dict), 'ambiguous worker profile')
        selection = worker['profile']
    limits = report.get('runtimeLimits')
    # Older uploads have no profile or only a selected compiler. Do not
    # manufacture missing runtime settings from the current fixture.
    if selection is None and limits is None:
        return {}
    require(selection in PROFILES[language], 'unexpected dependency runtime profile')
    result = {'runtimeProfile': selection}
    if limits is not None:
        require(isinstance(limits, dict) and set(limits) == set(CAPACITIES)
                and selection != 'spidermonkey-public-sync-v1', 'unexpected activation limits')
        result['runtimeLimits'] = {key: number(limits[key], 1) for key in CAPACITIES}
    return result


def warm_ownership(measurement):
    from tools.phase2_operator_process import WorkflowError
    from tools.sdk_runtime_costs import FIELDS, KINDS, MEMORY, retired_cost
    require(isinstance(measurement, dict) and set(measurement) == {'before', 'after'}, 'warm broker boundaries')
    for row in measurement.values():
        require(isinstance(row, dict) and set(row) in (set(FIELDS), set(FIELDS + MEMORY))
                and all(number(value) >= 0 for value in row.values())
                and row['broker_session_limit'] == 128
                and all(row['runtime_' + kind] == 0 for kind in KINDS), 'warm broker sample')
    try:
        return retired_cost(measurement['before'], measurement['after'], require_stacks=False)
    except WorkflowError as error:
        raise ValueError(str(error)) from error


def first_ownership(observed):
    """Keep only closed groups of per-invocation values from the signed helper."""
    from tools.sdk_runtime_costs import KINDS, EVENTS
    require(isinstance(observed, dict) and observed.get('status') == 'observed'
            and observed.get('scope') == 'isolated-node-interval'
            and number(observed['reusableStores']) == 1, 'first invocation unavailable')
    groups = {'peakSums': KINDS, 'refusedRoots': KINDS, 'lifecycleRoots': EVENTS,
              'guardedStacks': ('mappings', 'mappedBytes', 'unmaps', 'unmappedBytes'),
              'nativeMemory': ('releasedLedgers', 'reservedPeakSumBytes', 'confirmedPeakSumBytes')}
    row = {'reusableStores': 1}
    for group, keys in groups.items():
        sample = observed.get(group)
        require(isinstance(sample, dict) and set(sample) == set(keys), 'missing first invocation counters')
        row[group] = {key: number(sample[key]) for key in keys}
    stacks, memory = row['guardedStacks'], row['nativeMemory']
    require(stacks['mappings'] == stacks['unmaps'] and stacks['mappedBytes'] == stacks['unmappedBytes']
            and bool(stacks['mappings']) == bool(stacks['mappedBytes'])
            and memory['releasedLedgers'] == 1 and memory['confirmedPeakSumBytes'] <= memory['reservedPeakSumBytes']
            and sum(row['peakSums'].values()) <= 8192
            and all(value <= 1 for group in ('refusedRoots', 'lifecycleRoots') for value in row[group].values()),
            'first invocation ownership mismatch')
    if 'releaseObservation' in observed:
        release = observed['releaseObservation']
        row['releaseObservation'] = {'samples': number(release['samples'], 1),
                                     'elapsedMicros': number(release['elapsedMicros'])}
        require(row['releaseObservation']['samples'] <= 201, 'excessive retirement samples')
    return row


def tenant_retirement(tenant):
    from tools.sdk_runtime_costs import KINDS
    require(tenant['scope'] == 'tenant' and tenant['executionPermission'] is False
            and tenant['outcome'] == 'tenant-sessions-idle' and number(tenant['observations'], 1) <= 16
            and all(tenant[key] == '0' for key in ('sessions', 'occupiedSessionSlots', 'roots', 'liveChildren',
                        'delegatedBytes', 'retiredWithResources', 'outstandingLedgers'))
            and set(tenant['resources']) == set(KINDS)
            and all(row['held'] == row['fullRoots'] == '0' for row in tenant['resources'].values())
            and tenant['memory'] == dict.fromkeys(('confirmedNativeBytes', 'reservedNativeBytes',
                                                  'pendingGrowthBytes', 'runtimePeakSumBytes'), '0'),
            'tenant resources not retired')
    return {'outstandingLedgers': 0, 'observations': tenant['observations'], 'outcome': 'tenant-sessions-idle'}


def plain_control(sample, component, measured):
    require(sample['component'] == component and ('ownership' in sample) == measured,
            'plain control changed component or measurement mode')
    values = {key: number(sample['consumption'][key], int(key in ('cpuFuel', 'peakMemoryBytes')))
              for key in ('cpuFuel', 'peakMemoryBytes', 'wallTimeMicros', 'childCalls', 'outboundRequests')}
    require(values['childCalls'] == values['outboundRequests'] == 0, 'unexpected plain control dispatch')
    return {'component': component, 'consumption': values, 'clientMicros': number(sample['clientMicros'], 1),
            **({'ownership': first_ownership(sample['ownership'])} if measured else {})}


def resident_pages(samples):
    phases = ('first', 'warm', 'plain')
    fields = ('residentBytes', 'proportionalBytes', 'anonymousBytes', 'privateBytes', 'sharedBytes', 'swapBytes')
    require(isinstance(samples, dict) and set(samples) == set(phases), 'incomplete node memory comparison')
    result = {}
    for phase in phases:
        sample = samples[phase]
        require(isinstance(sample, dict) and set(sample) == set(fields), 'unexpected memory fields')
        counts = {key: number(sample[key]) for key in fields}
        rss = counts['residentBytes']
        require(counts['privateBytes'] + counts['sharedBytes'] == rss
                and 0 < counts['proportionalBytes'] <= rss and counts['anonymousBytes'] <= rss
                and all(value % 1024 == 0 for value in counts.values()), 'inconsistent node memory')
        result[phase] = counts
    return result


def project(language, report, checkout):
    require(report['schemaVersion'] == f'latent.{language}.dependency-watch-qualification.v1'
            and report['passed'] is True and report['phase'] == 'complete'
            and report['admission'] == 'explicit-signed-fixture-per-reviewed-build'
            and report['sourceCandidate'] is True and report['publisherAuthenticated'] is False
            and report['cleanHost'] is False and report['originalInputsRemovedBeforeCompile'] is True,
            'unrecognized signed dependency run')
    require(report['deploymentCount'] == len(STAGES) and
            [row['id'] for row in report['stages'] if row['passed'] is True] == list(STAGES)
            and len(report['stages']) == len(STAGES) == len(report['shutdowns'])
            and [row['id'] for row in report['shutdowns'] if row['cleanShutdown'] is True
                 and row['reaped'] is True and row['state'] == 'stopped' and row['watchExitCode'] == 0] == list(STAGES),
            'incomplete deployment or shutdown')
    seconds = report['durationSeconds']
    require(type(seconds) in (float, int) and math.isfinite(seconds) and 0 < seconds <= 5400,
            'invalid dependency workflow duration')
    result = {'status': 'signed-builds', 'durationSeconds': seconds,
              **runtime_selection(language, report),
              **{name: digest(report[name]) for name in ('helper', 'sourceProbe', 'qualifier')}}
    transfer = report.get('offlineTransfer')
    if not transfer:
        return result
    result.update(status='offline-builds', transfer={
        **{name: digest(transfer[name]) for name in ('lock', 'objects', 'snapshot', 'recipe')},
        'bytes': number(transfer['bytes'], 1), 'artifacts': number(transfer['artifacts'], 1)})
    if 'refusals' in transfer:
        require(transfer['refusals'] == ['dependency-lock-identity-mismatch', 'dependency-artifact-integrity'],
                'offline transfer refusal mismatch')
        result['transfer']['refusals'] = transfer['refusals']
    frontend = report.get('packagedFrontend')
    if not frontend:
        return result
    require(frontend['sourceCommit'] == checkout, 'frontend checkout mismatch')
    result['frontend'] = {'build': digest(frontend['build']), 'executable': digest(frontend['executable']),
                          'files': number(frontend['files'], 2), 'bytes': number(frontend['bytes'], 1)}
    if not report.get('buildCosts'):
        result['status'] = 'packaged-builds'
        return result
    costs = {}
    for stage in STAGES:
        value = report['buildCosts'][stage]
        item = {key: digest(value[key]) for key in ('source', 'recipe', 'buildKey', 'component')}
        fresh, reused = build_cost(value['fresh']), build_cost(value['reused'])
        require(reused['compileMicros'] == 0 and fresh['componentBytes'] == reused['componentBytes']
                and fresh['snapshotBytes'] == reused['snapshotBytes'], 'cache hit differs from initial build')
        runtime = {name: number(value['runtime'][name], 1) for name in (
            'deployMicros', 'firstClientMicros', 'warmClientMicros',
            'firstRssBytes', 'firstPeakRssBytes', 'firstThreads', 'warmRssBytes', 'warmPeakRssBytes', 'warmThreads')}
        require(all(runtime[key + 'PeakRssBytes'] >= runtime[key + 'RssBytes'] for key in ('first', 'warm')),
                'node peak below current resident set')
        if any(key in value['runtime'] for key in ('firstConsumption', 'warmConsumption')):
            for key in ('firstConsumption', 'warmConsumption'):
                sample = value['runtime'].get(key)
                require(isinstance(sample, dict), 'incomplete first and warm consumption')
                runtime[key] = {field: number(sample[field], int(field in ('cpuFuel', 'peakMemoryBytes')))
                                for field in ('cpuFuel', 'peakMemoryBytes', 'wallTimeMicros', 'childCalls', 'outboundRequests')}
                require(runtime[key]['outboundRequests'] == runtime[key]['childCalls'] == 0,
                        'unexpected dependency invocation dispatch')
        if 'warmBroker' in value['runtime']:
            runtime['warmOwnership'] = warm_ownership(value['runtime']['warmBroker'])
        if 'tenantAfterWarm' in value['runtime']:
            require(stage == 'initial' and 'warmOwnership' in runtime, 'unexpected tenant status')
            runtime['tenantAfterWarm'] = tenant_retirement(value['runtime']['tenantAfterWarm'])
        if 'firstOwnership' in value['runtime']:
            require('nativeMemory' in runtime.get('warmOwnership', {}) and 'firstConsumption' in runtime,
                    'missing paired measurements')
            runtime['firstOwnership'] = first_ownership(value['runtime']['firstOwnership'])
        if 'plainControl' in value['runtime']:
            require('warmConsumption' in runtime, 'missing warm call for plain control')
            runtime['plainControl'] = plain_control(value['runtime']['plainControl'], item['component'],
                                                    'firstOwnership' in runtime)
        if 'residentPages' in value['runtime']:
            require('plainControl' in runtime, 'missing control for resident memory')
            runtime['residentPages'] = resident_pages(value['runtime']['residentPages'])
        costs[stage] = {**item, 'fresh': fresh, 'reused': reused, 'runtime': runtime}
        if 'resolution' in value:
            sample = value['resolution']
            fields = {'resolveMicros', 'reviewMicros', 'offlineMicros'}
            if language in ('go', 'rust', 'typescript'):
                fields.add('nativeLockMicros')
            require(set(sample) == fields | {'lock', 'lockBytes'}, 'incomplete resolution measurements')
            costs[stage]['resolution'] = {'lock': digest(sample['lock']), 'lockBytes': number(sample['lockBytes'], 1),
                                          **{key: number(sample[key]) for key in sorted(fields)}}
    if any('resolution' in item for item in costs.values()):
        require(all('resolution' in item for item in costs.values())
                and costs['initial']['resolution']['lock'] == transfer['lock'],
                'missing or mismatched reviewed lock')
    require(all(costs['initial'][key] == transfer[field] for key, field in (('source', 'snapshot'), ('recipe', 'recipe')))
            and len({row['buildKey'] for row in costs.values()}) == 3, 'reviewed build identities differ')
    measured = [stage for stage, item in costs.items() if 'firstConsumption' in item['runtime']]
    require(not measured or len(measured) == len(STAGES), 'incomplete deployment measurements')
    observed = [stage for stage, item in costs.items() if 'warmOwnership' in item['runtime']]
    require(not observed or len(observed) == len(STAGES), 'incomplete warm ownership measurements')
    first = [stage for stage, item in costs.items() if 'firstOwnership' in item['runtime']]
    require(not first or len(first) == len(STAGES), 'incomplete first ownership measurements')
    controls = [stage for stage, item in costs.items() if 'plainControl' in item['runtime']]
    require(not controls or len(controls) == len(STAGES), 'incomplete same-component control measurements')
    pages = [stage for stage, item in costs.items() if 'residentPages' in item['runtime']]
    require(not pages or len(pages) == len(STAGES), 'incomplete node memory measurements')
    result.update(status='passed', builds=costs)
    return result


def inspect(language, run, job, artifacts, checkout):
    prefix = language + '-dependency-watch-'
    suffix = checkout if language in ('c', 'typescript') else f"{run['id']}-{job['run_attempt']}"
    artifact = actions.signed_artifact(artifacts, prefix + suffix, job, run['head_sha'])
    require(0 < artifact['size_in_bytes'] <= MAX_ARCHIVE, 'dependency archive exceeds limit')
    data = actions.api(f"artifacts/{artifact['id']}/zip", MAX_ARCHIVE)
    require(len(data) == artifact['size_in_bytes'] and actions.sha(data) == digest(artifact['digest']),
            'dependency archive digest mismatch')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        reports = actions.Reports(archive)
        row = reports.read('public-qualification.json')
        if not row.get('packagedFrontend'):
            actions.source_checkout(actions.api(f"jobs/{job['id']}/logs", actions.MAX_ARCHIVE), checkout)
        result = project(language, row, checkout)
    return {**result, 'artifact': artifact['id'], 'archiveDigest': artifact['digest'],
            'receipt': reports.read_digests['public-qualification.json']}


def execution(run, job, jobs):
    """Resolve a copied success to the job that actually produced its archive."""
    # A failed-jobs rerun assigns fresh job IDs even to jobs GitHub didn't
    # execute again. Match the runner and entire execution interval, never
    # just a language or the presence of a successful earlier artifact.
    if job['conclusion'] != 'success' or job['run_attempt'] == 1:
        return job
    fields = ('run_id', 'head_sha', 'name', 'runner_id', 'started_at', 'completed_at', 'status', 'conclusion')
    require(job['head_sha'] == run['head_sha'] and all(job[key] for key in fields),
            'incomplete developer job identity')
    same = [row for row in jobs if all(row.get(key) == job[key] for key in fields)]
    first = min(row['run_attempt'] for row in same)
    return actions.only([row for row in same if row['run_attempt'] == first],
                        'ambiguous developer job execution')


def collect(run_id, checkout, *, selected=LANGUAGES):
    require(re.fullmatch('[a-f0-9]{40}', checkout), 'expected a checkout commit')
    run = json.loads(actions.api(f'runs/{run_id}'))
    require(run['id'] == run_id and run['repository']['full_name'] == actions.REPOSITORY
            and run['path'] == '.github/workflows/developer-tools.yml'
            and run['event'] in ('pull_request', 'workflow_dispatch', 'push'), 'unexpected workflow')
    attempt = run['run_attempt']
    jobs = actions.collection(json.loads(actions.api(f'runs/{run_id}/jobs?filter=all&per_page=100')), 'jobs')
    artifacts = actions.collection(json.loads(actions.api(f'runs/{run_id}/artifacts?per_page=100')), 'artifacts')
    languages = {}
    for language in selected:
        name = f'Guest tool bundle and maintained application builds ({language})'
        matches = [job for job in jobs if job['name'] == name and job['run_attempt'] == attempt]
        if not matches:
            languages[language] = {'status': 'not-run'}
            continue
        job = actions.only(matches, 'ambiguous language job')
        require(job['run_id'] == run_id, 'unexpected job owner')
        producer = execution(run, job, jobs)
        item = {'job': producer['id'], 'attempt': producer['run_attempt']}
        if producer['id'] != job['id']:
            item['carriedForward'] = {'job': job['id'], 'attempt': attempt}
        if job['status'] != 'completed':
            item['status'] = 'in-progress'
        elif job['conclusion'] != 'success':
            item['status'] = job['conclusion']
        else:
            item.update(inspect(language, run, producer, artifacts, checkout))
        languages[language] = item
    for field in ('helper', 'sourceProbe'):
        require(len({row[field] for row in languages.values() if field in row}) <= 1, 'mixed controller inputs')
    complete = (run['conclusion'] == 'success' and set(languages) == set(LANGUAGES)
                and all(row['status'] == 'passed' for row in languages.values()))
    return {'schemaVersion': 'latent.sdk.dependency-workflows.v1', 'checkout': checkout, 'head': run['head_sha'],
            'run': run_id, 'workflowConclusion': run['conclusion'], 'languages': languages, 'complete': complete,
            'publisherAuthenticated': False, 'cleanHost': False}


def compare(samples):
    """Keep distinct checkouts and original outcomes visible in a focused comparison."""
    names = [name for name, _, _ in samples]
    require(len(names) == len(set(names)) and set(names) <= set(LANGUAGES), 'duplicate or unknown language')
    languages = {}
    for name, run_id, checkout in samples:
        run = collect(number(int(run_id), 1), checkout, selected=(name,))
        languages[name] = {key: run[key] for key in ('checkout', 'head', 'run', 'workflowConclusion')}
        languages[name].update(run['languages'][name])
    return {'schemaVersion': 'latent.sdk.dependency-samples.v1', 'repository': actions.REPOSITORY,
            'languages': languages, 'missing': sorted(set(LANGUAGES) - set(names)),
            'publisherAuthenticated': False, 'cleanHost': False,
            'samplesPassed': bool(samples) and all(row['status'] == 'passed' and row['workflowConclusion'] == 'success'
                                                   for row in languages.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--run', type=int)
    mode.add_argument('--sample', nargs=3, action='append', metavar=('LANGUAGE', 'RUN', 'CHECKOUT'),
                      help='Compare separate builds without claiming a common source or six-language pass')
    parser.add_argument('--checkout')
    parser.add_argument('--packaged-run', type=int,
                        help='Also collect a completed Windows and Linux candidate installation schedule')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if bool(args.checkout) != (args.run is not None):
        parser.error('--checkout is required only with --run')
    if args.packaged_run is not None and args.run is None:
        parser.error('--packaged-run requires --run and --checkout')
    result = compare(args.sample) if args.sample else collect(args.run, args.checkout)
    if args.packaged_run is not None:
        from tools import sdk_packaged_installation
        result['packagedInstallation'] = sdk_packaged_installation.collect(args.packaged_run, result)
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    for language, row in result['languages'].items():
        print(language, row['status'])
    if 'packagedInstallation' in result:
        for platform, row in result['packagedInstallation']['platforms'].items():
            print(platform, row['status'])
        if not result['packagedInstallation']['passed']:
            return 2
    return 0 if result.get('complete', result.get('samplesPassed')) else 2


if __name__ == '__main__':
    sys.exit(main())
