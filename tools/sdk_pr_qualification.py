"""Collect the existing dependency, HTTP and socket reports for one SDK pull request."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import sdk_dependency_qualification as dependencies
from tools import sdk_http_qualification as http
from tools import sdk_network_catalogue as catalogue
from tools import sdk_network_qualification as sockets
from tools import sdk_rust_runtime
from tools import sdk_linux_streams
from tools import sdk_stream_provider
from tools import sdk_packaged_installation as packaged
from tools.sdk_network_cases import require


def discover(head):
    require(re.fullmatch('[a-f0-9]{40}', head), 'expected a PR head commit')
    route = f'runs?head_sha={head}&event=pull_request&per_page=100'
    response = json.loads(sockets.api(route, 4 * 1024**2))
    owners = {'developer-tools', sdk_rust_runtime.OWNER, sdk_linux_streams.OWNER,
              *sdk_stream_provider.OWNERS, *http.OWNERS, *sockets.OWNERS}
    selected = {}
    for run in sockets.collection(response, 'workflow_runs'):
        owner = Path(run['path']).stem
        if owner not in owners:
            continue
        require(run['path'] == f'.github/workflows/{owner}.yml' and run['event'] == 'pull_request'
                and run['repository']['full_name'] == sockets.REPOSITORY and run['head_sha'] == head
                and type(run['id']) is int and run['id'] > 0, 'unexpected PR workflow')
        require(owner not in selected, f'ambiguous PR workflow {owner}')
        selected[owner] = run['id']
    return selected


def matrix(head, checkout, reports):
    require(('sockets' not in reports or reports['sockets']['commit'] == head) and all(
        reports[key]['head'] == head and reports[key]['checkout'] == checkout
        for key in ('dependencies', 'http') if key in reports), 'mixed SDK source revisions')
    require(all(set(report['languages']) <= set(dependencies.LANGUAGES) for report in reports.values()),
            'unknown SDK language')
    languages = {language: {name: reports[name]['languages'].get(language, {'status': 'not-run'})['status']
                            if name in reports else 'not-run'
                            for name in ('dependencies', 'http', 'sockets')}
                 for language in dependencies.LANGUAGES}
    passed = all(value == 'passed' for row in languages.values() for value in row.values())
    return {'schemaVersion': 'latent.sdk.pull-request.v1', 'repository': sockets.REPOSITORY,
            'head': head, 'checkout': checkout, 'languages': languages,
            'sourceSuitesPassed': passed and all(report['complete'] is True for report in reports.values()),
            'packagedInstallation': 'not-assessed', 'productionProvider': 'not-assessed'}


def runtime_matrix(reports):
    """Keep HTTP success separate from the signed scheduling campaigns it carries."""
    jobs = reports.get('http', {}).get('languages', {})
    statuses = {}
    for language in dependencies.LANGUAGES:
        if language == 'rust':
            statuses[language] = reports.get('rust-runtime', {}).get('status', 'not-run')
            continue
        job = jobs.get(language, {})
        if job.get('status') != 'passed':
            statuses[language] = job.get('status', 'not-run')
            continue
        if language == 'typescript':
            present = job.get('observations', {}).get('fetch', {}).get('scheduler')
        elif language == 'dotnet':
            present = job.get('dotnetRuntime', {}).keys() == http.runtime.DOTNET.keys()
        else:
            present = job.get(language + 'Runtime')
        statuses[language] = 'passed' if present else 'not-run'
    return statuses


def collect(head, checkout):
    require(re.fullmatch('[a-f0-9]{40}', checkout), 'expected a PR integration checkout')
    runs = discover(head)

    def selected(owners):
        return [runs[name] for name in owners if name in runs]

    reports = {}
    if 'developer-tools' in runs:
        reports['dependencies'] = dependencies.collect(runs['developer-tools'], checkout)
    if ids := selected(http.OWNERS):
        reports['http'] = http.collect(head, checkout, ids)
    if ids := selected(sockets.OWNERS):
        reports['sockets'] = sockets.collect(head, ids, catalogue=True)
    summary = matrix(head, checkout, reports)
    if sdk_rust_runtime.OWNER in runs:
        runtime = sdk_rust_runtime.collect(runs[sdk_rust_runtime.OWNER], head, checkout)
        reports['rust-runtime'] = runtime
        summary['rustThreadRuntime'] = runtime['status']
    if sdk_linux_streams.OWNER in runs:
        linux = sdk_linux_streams.collect(runs[sdk_linux_streams.OWNER], head, checkout)
        reports['linux-streams'] = linux
        summary['linuxStreamOwnership'] = linux['status']
    summary['sharedStreamTests'] = {}
    for owner in sdk_stream_provider.OWNERS:
        if owner in runs:
            reports[owner] = sdk_stream_provider.collect(owner, runs[owner], head, checkout)
        summary['sharedStreamTests'][owner] = reports.get(owner, {}).get('status', 'not-run')
    summary['signedRuntime'] = runtime_matrix(reports)
    return summary, reports


def ownership_table(dependencies_report, *, first=False):
    """Compare the same invocation position with and without the outside dependency."""
    interval = 'first' if first else 'warm'
    rows = []
    for language in dependencies.LANGUAGES:
        row = dependencies_report.get('languages', {}).get(language, {})
        if row.get('status') != 'passed' or 'runtimeProfile' not in row:
            continue
        for stage in ('initial', 'removed'):
            call = row['builds'][stage]['runtime']
            if interval + 'Consumption' not in call or first and 'firstOwnership' not in call:
                continue
            charge = call[interval + 'Consumption']
            measured = call.get(interval + 'Ownership')
            if measured is None:
                owners = ' | '.join(['n/a'] * 8)
            else:
                counts = measured['peakSums']
                names = ('tasks', 'executors', 'queued_work', 'waits', 'timers', 'results', 'native_owners')
                owners = ' | '.join([*(str(counts[name]) for name in names),
                                     f"{measured['guardedStacks']['mappedBytes']:,}"])
            native = (measured or {}).get('nativeMemory')
            peaks = ('n/a | n/a' if native is None else
                     f"{native['reservedPeakSumBytes']:,} | {native['confirmedPeakSumBytes']:,}")
            rows.append(f"| {language} | `{row['runtimeProfile']}` | {stage} | {charge['cpuFuel']:,} | "
                        f"{charge['peakMemoryBytes']:,} | {call[interval + 'RssBytes']:,} | {owners} | {peaks} |")
    if not rows:
        return []
    title = 'First calls after deployment' if first else 'Warm calls'
    return [f'## {title} with and without the dependency', '',
            'Each pair compares two builds. The removed build runs the plain application on the selected runtime.',
            'The work and component both change, so their difference does not isolate scheduler overhead.',
            'Peak bytes come from the activation ledger. RSS covers the node after the selected tests.',
            'The seven counts are per-call peaks. Stack bytes are guarded mappings created and released',
            'during the call. The last two columns show native reservation and confirmation peaks',
            'at final budget release. They overlap the ledger totals. Missing observations appear as n/a.', '',
            '| Guest | Runtime | Change | Fuel | Peak bytes | RSS bytes | Tasks | Executors | Queued | Waits | Timers | Results | Native | Stack bytes | Reserved bytes | Confirmed bytes |',
            '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
            *rows, '']


def same_component_table(report):
    rows = []
    for language in dependencies.LANGUAGES:
        result = report.get('languages', {}).get(language, {})
        if result.get('status') != 'passed':
            continue
        for stage, build in result.get('builds', {}).items():
            runtime = build['runtime']
            if 'plainControl' not in runtime:
                continue
            plain = runtime['plainControl']
            for name, usage, owners, elapsed in (
                    ('warm', runtime['warmConsumption'], runtime.get('warmOwnership'), runtime['warmClientMicros']),
                    ('plain', plain['consumption'], plain.get('ownership'), plain['clientMicros'])):
                counts = 'n/a | n/a | n/a | n/a'
                if owners:
                    peaks = owners['peakSums']
                    counts = (f"{peaks['tasks']} | {peaks['timers']} | {peaks['native_owners']} | "
                              f"{owners['guardedStacks']['mappedBytes']:,}")
                rows.append(f"| {language} | {stage} | `{build['component'][7:19]}` | {name} | "
                            f"{elapsed/1000:.2f} | {usage['cpuFuel']:,} | {usage['peakMemoryBytes']:,} | {counts} |")
    if not rows:
        return []
    return ['## Same-component controls', '',
            'The warm call runs the selected workload. A fresh activation then returns a short string',
            'without calling the library. Both use the same signed component, grants and node.',
            'The runtime may still start internal workers. Each timing includes one CLI invocation.',
            'The two calls do different work, so their difference includes application costs.', '',
            '| Guest | Build | Component | Call | ms | Fuel | Peak bytes | Tasks | Timers | Native owners | Stack bytes |',
            '| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |', *rows, '']


def resident_table(report):
    rows = []
    for language in dependencies.LANGUAGES:
        result = report.get('languages', {}).get(language, {})
        if result.get('status') != 'passed':
            continue
        for stage, build in result.get('builds', {}).items():
            pages = build['runtime'].get('residentPages')
            if not pages:
                continue
            for name in ('first', 'warm', 'plain'):
                cells = ' | '.join(f"{pages[name][key + 'Bytes'] // 1024:,}" for key in
                                    ('resident', 'proportional', 'private', 'shared', 'anonymous', 'swap'))
                rows.append(f"| {language} | {stage} | {name} | {cells} |")
    if not rows:
        return []
    return ['## Linux node memory after each call', '',
            'Each row samples the live node through smaps_rollup in KiB. Private and shared pages',
            'sum to RSS. PSS apportions shared pages. Anonymous pages overlap those counts.',
            'The same node runs all three calls in order. These samples include the engine and caches',
            'and cannot attribute individual allocations to a guest or establish a peak.', '',
            '| Guest | Build | Call | RSS | PSS | Private | Shared | Anonymous | Swap |',
            '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |', *rows, '']


def retirement_table(report):
    rows = []
    for language in dependencies.LANGUAGES:
        result = report.get('languages', {}).get(language, {})
        if result.get('status') != 'passed':
            continue
        for stage, build in result.get('builds', {}).items():
            costs = build['runtime']
            tenant = costs.get('tenantAfterWarm')
            first = costs.get('firstOwnership', {}).get('releaseObservation')
            plain = costs.get('plainControl', {}).get('ownership', {}).get('releaseObservation')
            if not any((first, plain, tenant)):
                continue
            cells = [f"{value['samples']} | {value['elapsedMicros']/1000:.2f}" if value else 'n/a | n/a'
                     for value in (first, plain)]
            idle = f"{tenant['observations']} | {tenant['outstandingLedgers']}" if tenant else 'n/a | n/a'
            rows.append(f"| {language} | {stage} | {cells[0]} | {cells[1]} | {idle} |")
    if not rows:
        return []
    return ['## Observing final budget release', '',
            'The first and plain calls use read-only node queries after the invocation returns.',
            'Each interval includes the queries and any wait for deferred release. The tenant check',
            'runs separately after the initial warm call. An absent measurement appears as n/a.', '',
            '| Guest | Build | First queries | First ms | Plain queries | Plain ms | Tenant queries | Outstanding ledgers |',
            '| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |', *rows, '']


def source_tables(reports):
    """Render only completed measurements. Pending jobs stay in the status matrix."""
    builds, clients, resolutions, peers = [], [], [], []
    for language in dependencies.LANGUAGES:
        dep = reports.get('dependencies', {})
        row = dep.get('languages', {}).get(language, {})
        if row.get('status') == 'passed':
            url = f"https://github.com/{sockets.REPOSITORY}/actions/runs/{dep['run']}/job/{row['job']}"
            for stage in dependencies.STAGES:
                record = row['builds'][stage]
                if 'resolution' in record:
                    sample = record['resolution']
                    steps = ('nativeLockMicros', 'resolveMicros', 'reviewMicros', 'offlineMicros')
                    cells = ' | '.join(f"{sample[k]/1000:.2f}" if k in sample else 'n/a' for k in steps)
                    resolutions.append(f"| [{language}]({url}) | {stage} | `{sample['lock'][7:19]}` | "
                                       f"{sample['lockBytes']:,} | {cells} |")
                times = record['runtime']
                peak = times.get('warmConsumption', {}).get('peakMemoryBytes')
                builds.append(f"| [{language}]({url}) | {stage} | `{record['component'][7:19]}` | "
                              f"{record['fresh']['componentBytes']:,} | {record['fresh']['elapsedMicros']/1000:.1f} | "
                              f"{record['reused']['elapsedMicros']/1000:.1f} | {times['deployMicros']/1000:.1f} | "
                              f"{times['firstClientMicros']/1000:.2f} | {times['warmClientMicros']/1000:.2f} | "
                              f"{format(peak, ',') if peak is not None else 'unreported'} |")
        http_job = reports.get('http', {}).get('languages', {}).get(language, {})
        if http_job.get('status') == 'passed':
            for name, result in http_job['observations'].items():
                image = result['component']
                if 'cases' in result:
                    coverage = f"{len(result['cases'])} cases"
                elif 'runtimeCosts' in result:
                    coverage = f"{len(result['runtimeCosts'])} worker calls"
                else:
                    coverage = "worker progress and drain"
                clients.append(f"| [{language}]({http_job['jobUrl']}) | `{name}` | `{image['sha256'][7:19]}` | "
                               f"{image['bytes']:,} | {coverage} |")
                for scope, totals in result.get('peers', {}).items():
                    peers.append(f"| {language} | `{name}` | {scope} | {totals['requests']} | "
                                 f"{totals['completedWrites']} | {totals['committedMutations']} | "
                                 f"{totals['redirects']} | {totals['redirectTargets']} |")
    lines = []
    if resolutions:
        lines += ['## Dependency resolution and review', '',
                  'Times in milliseconds include CLI startup. A native lock step applies to Cargo, Go and npm.',
                  'The offline check reads the installed lock after review. Sizes refer to the lock file alone.', '',
                  '| Guest | Change | Lock | Bytes | Native lock | Resolve | Review | Offline check |',
                  '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |', *resolutions, '']
    if builds:
        lines += ['## Dependency changes on signed nodes', '',
                  'Each guest adds, updates and removes an outside dependency. Times are milliseconds.',
                  'Build and cache times include the authoring command. The first call can include preparation.',
                  'The warm peak comes from the activation ledger. Full identities and node RSS are in',
                  '[the dependency report](dependencies.json).', '',
                  '| Guest | Change | Component | Bytes | Build | Cache hit | Deploy | First call | Warm call | Warm peak bytes |',
                  '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |', *builds, '']
    lines.extend(ownership_table(reports.get('dependencies', {}), first=True))
    lines.extend(ownership_table(reports.get('dependencies', {})))
    lines.extend(same_component_table(reports.get('dependencies', {})))
    lines.extend(resident_table(reports.get('dependencies', {})))
    lines.extend(retirement_table(reports.get('dependencies', {})))
    if clients:
        lines += ['## Signed HTTP programmes', '',
                  'A single call can make several requests. [The HTTP report](http.json) gives case names,',
                  'component identities and the recorded worker outcomes.', '',
                  '| Guest | Programme | Component | Bytes | Coverage |', '| --- | --- | --- | ---: | --- |',
                  *clients, '']
    c_job = reports.get('http', {}).get('languages', {}).get('c', {})
    if 'cRuntime' in c_job:
        controls = c_job['cRuntime']
        lines += ['## Signed C workers', '',
                  f"[The C job]({c_job['jobUrl']}) ran {len(controls['calls'])} calls using the same five "
                  'native products as libfetch and libucl.',
                  'The programme covers pthreads, C11, mixed synchronization, grant refusals,',
                  'terminal traps, cancellation and deadlines. Each call retired its physical owners',
                  'and left zero active provider counters. [Call outcomes](http.json)', '']
    dotnet = reports.get('http', {}).get('languages', {}).get('dotnet', {}).get('dotnetRuntime')
    if dotnet is not None:
        lines += ['## Signed .NET tasks', '',
                  'The task jobs check the denied runtime grant, inspect cells after every task call',
                  'and observe a clean node stop. The [call table](http.json) keeps expected root faults distinct.', '']
        for owner in http.runtime.DOTNET:
            if owner not in dotnet:
                lines.append(f'- {owner} did not run.')
                continue
            result = dotnet[owner]
            calls = result['calls']
            faults = sum(row['outcome'] == 'platform-failure' for row in calls)
            label = 'failure' if faults == 1 else 'failures'
            lines.append(f"- [{owner}]({result['jobUrl']}) ran {len(calls)} task calls with "
                         f"{faults} expected root {label} and zero active or quarantined cells after each call.")
        lines.append('')
    java = reports.get('http', {}).get('languages', {}).get('java', {})
    if 'javaRuntime' in java:
        lines += ['## Signed Java workers', '',
                  f"[The Java job]({java['jobUrl']}) ran four modes three times per component.",
                  'The peaks below are activation budget observations. The [per-call results](http.json)',
                  'include fuel, elapsed time and the selected TeaVM profile.', '',
                  '| Programme | Component | Signed calls | Highest budgeted bytes |',
                  '| --- | --- | ---: | ---: |']
        for name, run in java['javaRuntime'].items():
            peak = max(row['peakMemoryBytes'] for row in run['calls'])
            lines.append(f"| {name} | `{run['component'][7:19]}` | {len(run['calls'])} | {peak:,} |")
        lines.append('')
    go = reports.get('http', {}).get('languages', {}).get('go', {})
    if 'goRuntime' in go:
        runs = go['goRuntime']
        lines += ['## Signed Go scheduler', '',
                  f"[The Go job]({go['jobUrl']}) ran the v5 programmes and a v1 control without checkpoints.",
                  'Admission and queue tests share one cell across two tenants.',
                  f"The queue reached {runs['queued']['maximumQueued']} entries. The timer limit was two.",
                  'The [original outcomes](http.json) distinguish calls from observations of one call.', '',
                  '| Programme | Signed calls | Observations |', '| --- | ---: | ---: |']
        for name, programme in runs.items():
            lines.append(f"| {name} | {programme['invocations']} | {len(programme['observations'])} |")
        lines.append('')
    scheduler = reports.get('http', {}).get('languages', {}).get('typescript', {}).get(
        'observations', {}).get('fetch', {}).get('scheduler')
    if scheduler:
        limits = scheduler['limits']
        admitted = limits['admitted']
        memory = limits['memory']
        lines += ['## Signed TypeScript scheduler', '',
                  f"The Fetch node and engine ran {scheduler['lifecycle']['calls']} lifecycle calls "
                  f"and {limits['calls']} limit calls. Each refusal was followed by a fresh invocation.",
                  '', '| Tasks admitted | Queue entries | Native owners | Timers | Memory boundary peak |',
                  '| ---: | ---: | ---: | ---: | ---: |',
                  f"| {admitted['task']} | {admitted['queue']} | {admitted['native']} | "
                  f"{admitted['timer']} | {int(memory['negativePeak']):,} bytes |", '']
    if peers:
        lines += ['## HTTP requests observed by the peer', '',
                  'A peer can commit a POST and close before answering. The client then sees an uncertain outcome.',
                  'Response writes count completed writes at the peer. They do not prove the client read the reply.',
                  'A redirect target counts only when the peer saw a separate request for it.', '',
                  '| Guest | Programme | Fixture | Requests | Response writes | Commits | Redirects | Target requests |',
                  '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |', *peers, '']
    if reports.get('sockets', {}).get('complete') is True:
        lines += ['See [the signed socket clients](socket-clients.md) for grants, peer waits and retirement.', '']
    return lines


def installation_complete(installed):
    # Older two-host schedules tested only the original template in WSL.
    # Keep their workflow result, but don't credit a missing outside build.
    hosts = installed['platforms']
    return (installed['passed'] and hosts['windows'].get('outsideRustProject', {}).get('status') == 'passed'
            and 'devcontainer' in hosts['linux'] and 'recovery' in hosts['windows'])


def add_candidate(summary, reports, checkout, developer_run, installed_run=None):
    """Keep candidate measurements separate even when a PR uses the same revision."""
    candidate = dependencies.collect(developer_run, checkout)
    require(candidate['head'] == checkout and candidate['checkout'] == checkout,
            'expected a direct candidate checkout')
    reports['candidate'] = candidate
    summary['candidateBuild'] = {'checkout': checkout, 'run': developer_run,
                                 'complete': candidate['complete']}
    if installed_run is not None:
        installed = packaged.collect(installed_run, candidate)
        reports['installed'] = installed
        summary['packagedInstallation'] = 'passed' if installation_complete(installed) else 'incomplete'


def candidate_table(reports):
    if 'candidate' not in reports:
        return []
    candidate = reports['candidate']
    installed = reports.get('installed')
    runs = f'https://github.com/{sockets.REPOSITORY}/actions/runs'
    lines = ['## Developer tools candidate', '',
             f"Source `{candidate['checkout']}` from [run {candidate['run']}]({runs}/{candidate['run']}).",
             'The [outside-project builds](candidate.json) used the candidate tool payload.',
             'The installed tests below use separate applications on clean hosts when selected.',
             'Counts cover the selected candidate only.', '',
             '| Guest | Dependency builds | Captured objects (bytes) | WSL node tests | Windows portable tests |',
             '| --- | ---: | ---: | ---: | ---: |']
    platforms = installed['platforms'] if installed else {}
    windows = platforms.get('windows', {})
    for language in dependencies.LANGUAGES:
        sample = candidate['languages'][language]
        app = windows.get('applications', {}).get(language, {})
        builds = len(sample['builds']) if sample['status'] == 'passed' else sample['status']
        size = sample.get('transfer', {}).get('bytes', 'unavailable')
        missing = windows.get('status', 'not-run')
        lines.append(f"| {language} | {builds} | {size} | {app.get('nodeCases', missing)} | "
                     f"{app.get('portableCases', missing)} |")
    if not installed:
        return [*lines, '', 'No installed schedule was selected.', '']
    lines += ['', f"[Installed schedule {installed['run']}]({runs}/{installed['run']}) "
              f"used conductor `{installed['conductor']}`. [Platform results](installed.json)", '']
    for name, result in platforms.items():
        label = f"[{name}]({runs}/{installed['run']}/job/{result['job']})" if 'job' in result else name
        lines.append(f"- {label} — {result['status']}")
    if 'runtime' in installed.get('candidateRuns', {}):
        runtime = installed['candidateRuns']['runtime']
        lines.append(f"- [Native runtime candidate {runtime}]({runs}/{runtime})")
    outside = windows.get('outsideRustProject', {})
    if outside.get('status') == 'passed':
        lines += ['', f"The installed WSL Rust tools built a relocated application with {outside['artifacts']} "
                  f"captured artifacts. All {outside['nodeCases']} node tests passed. The deployed component "
                  "returned the greeting from the transitive crate."]
    else:
        lines += ['', 'No installed WSL outside-project result was recorded.']
    if 'recovery' in windows:
        cases = windows['recovery']['cases']
        lines += ['', 'Windows preserved the concurrent deployment. Both unresolved operations stayed '
                  'uncertain through shutdown without replay.', '',
                  '| Recovery workspace | Node tests | Original operation |',
                  '| --- | ---: | --- |']
        for name, case in cases.items():
            lines.append(f"| {name} | {case['nodeCases']} | `{case['code']}` |")
    linux = platforms['linux']
    if linux['status'] == 'passed':
        backends = linux['rustBackends']
        transfer = linux['offlineRustTransfer']
        lines += ['', f"Rust ran {backends['linux']['nodeCases']} direct Linux and "
                  f"{backends['ssh']['nodeCases']} SSH cases. The disconnected resolver transferred "
                  f"{transfer['artifacts']} artifacts from a separate local graph.",
                  'The container did not compile that graph.']
        if 'devcontainer' in linux:
            lines += ['', f"The devcontainer ran {linux['devcontainer']['nodeCases']} Rust node cases, "
                      'restarted the remote node and reaped it after the retained invocation.']
    return [*lines, '']


def save(directory, summary, reports):
    directory.mkdir()
    for name, result in reports.items():
        data = (json.dumps(result, indent=2) + '\n').encode()
        (directory / (name + '.json')).write_bytes(data)
    if reports.get('sockets', {}).get('complete') is True:
        (directory / 'socket-clients.md').write_text(catalogue.markdown(reports['sockets']), encoding='utf-8')
    lines = ['# SDK source workflow results', '', f"Pull request head `{summary['head']}`",
             '', f"Integration checkout `{summary['checkout']}`", '',
             '| Guest | Dependencies | Typed HTTP | Sockets |', '| --- | --- | --- | --- |']
    for language, row in summary['languages'].items():
        cells = [f'[{value}]({key}.json)' if key in reports else value for key, value in row.items()]
        lines.append('| ' + ' | '.join([language, *cells]) + ' |')
    lines.extend(['', 'Socket jobs use the head. Dependency and HTTP jobs use the integration checkout.',
                  f"Installed candidate coverage is `{summary['packagedInstallation']}`. "
                  'Production provider readiness is assessed separately.', ''])
    if 'signedRuntime' in summary:
        lines += ['## Signed runtime campaigns', '',
                  'Rust uses the PR head. The other jobs use the integration checkout.',
                  'A missing campaign stays separate from a successful HTTP call.', '',
                  '| Guest | Runtime |', '| --- | --- |']
        for language, status in summary['signedRuntime'].items():
            path = 'rust-runtime' if language == 'rust' else 'http'
            cell = f'[{status}]({path}.json)' if path in reports else status
            lines.append(f'| {language} | {cell} |')
        lines.append('')
    lines.extend(candidate_table(reports))
    lines.extend(source_tables(reports))
    if 'rust-runtime' in reports:
        lines.extend(sdk_rust_runtime.markdown(reports['rust-runtime']))
    if 'linux-streams' in reports:
        lines.extend(sdk_linux_streams.markdown(reports['linux-streams']))
    lines.extend(sdk_stream_provider.markdown(reports))
    (directory / 'README.md').write_text('\n'.join(lines), encoding='utf-8')
    (directory / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')


def selected_passed(summary, reports, *, require_runtime=False):
    if 'candidate' in reports and not reports['candidate']['complete']:
        return False
    if 'installed' in reports and not installation_complete(reports['installed']):
        return False
    if require_runtime and summary.get('signedRuntime') != dict.fromkeys(dependencies.LANGUAGES, 'passed'):
        return False
    supplemental = ('rust-runtime', 'linux-streams', *sdk_stream_provider.OWNERS)
    return summary['sourceSuitesPassed'] and all(
        reports[key]['status'] == 'passed' for key in supplemental if key in reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--head', required=True)
    parser.add_argument('--checkout', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--require-runtime', action='store_true',
                        help='Also require signed runtime campaigns for all six languages')
    parser.add_argument('--candidate', nargs=2, metavar=('COMMIT', 'DEVELOPER_RUN'),
                        help='Include the six dependency projects from a direct candidate build')
    parser.add_argument('--installed-run', type=int,
                        help='Compare the selected candidate to its approved packaged installation run')
    args = parser.parse_args()
    if args.installed_run is not None and not args.candidate:
        parser.error('--installed-run requires --candidate COMMIT DEVELOPER_RUN')
    require(not args.output.exists(), 'select a fresh report directory')
    summary, reports = collect(args.head, args.checkout)
    if args.candidate:
        add_candidate(summary, reports, args.candidate[0], int(args.candidate[1]), args.installed_run)
        print('candidate', summary['candidateBuild']['complete'], 'installed', summary['packagedInstallation'])
    save(args.output, summary, reports)
    for language, row in summary['languages'].items():
        print(language, *row.values())
    for owner, status in summary['sharedStreamTests'].items():
        print(owner, status)
    for language, status in summary['signedRuntime'].items():
        print(language, 'runtime', status)
    return 0 if selected_passed(summary, reports, require_runtime=args.require_runtime) else 2


if __name__ == '__main__':
    sys.exit(main())
