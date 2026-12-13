"""Build two outside timer libraries once each and run their signed packages on fresh nodes."""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import sys
import tomllib

from tools import rust_owned_thread_fixture as fixture, rust_standard_thread_profile as threads
from tools import rust_standard_timer_profile as timer
from tools.build_observation import build_environment
from tools.phase2_operator_process import require
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, digest, fresh, read_file, read_json, write_json
from tools.rust_thread_runtime_node import CASES, LIMITS, run_normal

# Two default pools plus the shared timer service use three independent registrations.
# The additional native slots pay for the service, worker state and retained wakers.
TIMER_LIMITS = {**LIMITS, 'executors': 3, 'nativeOwners': 12}
# Cut one dimension per node. The same signed component must still run a
# synchronous call for both tenants without increasing that limit.
CAPACITY_LIMITS = {'tasks': 3, 'executors': LIMITS['executors'], 'queuedWork': 2,
                   'waits': 2, 'timers': 0, 'results': 1, 'nativeOwners': LIMITS['nativeOwners']}
TIMER_CASES = CASES + (('pools', 'foreign-timer-pools', 0, 'ordinary-default-pools:42'),)
CAPACITY_CASES = (('pools', 'timer-capacity-refusal', 4, 'unreachable-code'),
                  ('  Ada  ', 'foreign-after-capacity-refusal', 0, 'Hello, Ada!'),
                  ('  Ada  ', 'fresh-after-capacity-refusal', 0, 'Hello, Ada!'))
# The second ThreadPool constructor returns io::ErrorKind::WouldBlock
# when its result reservation fails. The application propagates that error.
RESULT_CASES = (('pools', 'result-capacity-refusal', 3, 'operation would block'), *CAPACITY_CASES[1:])


def timer_costs(node, programme, refused_dimension=None, refusal_limit=None):
    """Compare the same compiled client under both publications in a single cell."""
    calls = node['programme']
    require(node['status'] == 'passed' and len(calls) == len(programme)
            and node['tenantRecovery']['withoutNativeStart']['code'] == 'permission-denied',
            'rust-timer-signed-call-count-and-native-authority')
    for row, (argument, key, code, _) in zip(calls, programme):
        require(row['activation'] == key and row['tenant'] == ('foreign' if key.startswith('foreign-') else 'examples')
                and row['cost']['reusableStores'] == 1, 'rust-timer-store-retirement')
        peaks = row['cost']['peakSums']
        refused = row['cost']['refusedRoots']
        lifecycle = row['cost']['lifecycleRoots']
        if refused_dimension and argument == 'pools':
            kind = {'nativeOwners': 'native_owners', 'queuedWork': 'queued_work'}.get(
                refused_dimension, refused_dimension)
            require(refused_dimension in CAPACITY_LIMITS and peaks[kind] <= refusal_limit
                    and refused[kind] == sum(refused.values()) == 1
                    and lifecycle['cancelling'] == int(code == 4)
                    and (code == 4 or lifecycle['draining'] == lifecycle['retired'] == 1),
                    'rust-timer-refused-before-allocation-' + str(refused_dimension))
        else:
            require(not any(refused.values()) and lifecycle['draining'] == lifecycle['retired'] == 1
                    and lifecycle['cancelling'] == 0, 'rust-timer-clean-activation-retirement')
        if argument == 'pools' and code == 0:
            require(peaks['executors'] == 3 and peaks['timers'] > 0, 'rust-timer-service-missing')
        elif argument != 'pools':
            require(peaks['executors'] == peaks['timers'] == 0 and peaks['native_owners'] == 1,
                    'rust-timer-plain-call-retained-service')
    stores = node['afterDeletes']['inventory']['topology']['entries']
    journal, = [e['attributes'] for e in stores if e['kind'] == 'store' and e['name'] == 'audit-journal']
    return {'calls': calls, 'cliCalls': node['cliCalls'], 'tenantRecovery': node['tenantRecovery'],
            'auditAfterDeletes': {key: int(journal[key]) for key in
                                  ('maximumRecords', 'audit_retained_records', 'audit_dropped_observations')}}


def stock_reference(work: Path, source: Path, crate: str, cargo: Path, output: Path, expected: int) -> dict:
    reference = fresh(work / 'reference')
    (reference / 'src').mkdir()
    manifest = reference / 'Cargo.toml'
    manifest.write_text(
        '[package]\nname="outside-timer-reference"\nversion="1.0.0"\nedition="2021"\n'
        '[dependencies]\n'
        f'application_dependency={{package="{crate}",path="../{source.name}"}}\n'
        f'futures-executor="={threads.EXECUTOR_VERSION}"\n')
    (reference / 'src/main.rs').write_text(
        'fn main() { println!("{}", futures_executor::block_on(application_dependency::deliver(41))); }\n')
    commands = Commands(reference, fresh(output / 'reference-commands'), build_environment(work),
                        deadline_seconds=240, command_seconds=120)
    commands.run('stock-lock', cargo, 'generate-lockfile')
    lock = read_file(reference / 'Cargo.lock')
    packages = {row['name']: (row['version'], row.get('checksum'))
                for row in tomllib.loads(lock.decode())['package']}
    require(packages.get(threads.EXECUTOR) == (threads.EXECUTOR_VERSION, threads.EXECUTOR_ARCHIVE_SHA256)
            and packages.get(timer.PACKAGE) == (timer.VERSION, timer.ARCHIVE_SHA256),
            'rust-timer-stock-published-archives')
    commands.run('stock-fetch', cargo, 'fetch', '--locked')
    result = commands.run('stock-run', cargo, 'run', '--quiet', '--offline', '--locked')
    require(result == f'{expected}\n'.encode() and read_file(reference / 'Cargo.lock') == lock,
            'rust-timer-stock-value-and-lock')
    return {'value': expected, 'lockDigest': digest(lock),
            'releasedTimer': packages[timer.PACKAGE], 'releasedExecutor': packages[threads.EXECUTOR],
            'commands': commands.records}


def qualify(work: Path, output: Path, rust_bin: Path, tools: dict, native: dict, prepared: dict):
    records = []
    for case, expected in (('reuse', 117), ('overlap', 48)):
        directory = fresh(work / case)
        result = fresh(output / case)
        name = 'outside-timer-' + case
        crate = 'timer-client-' + secrets.token_hex(8)
        source = directory / 'outside'
        (source / 'src').mkdir(parents=True)
        (source / 'Cargo.toml').write_text(
            f'[package]\nname="{crate}"\nversion="1.0.0"\nedition="2021"\nlicense="MIT"\n'
            f'[dependencies]\nfutures-timer="={timer.VERSION}"\n')
        library = read_file(ROOT / 'tools/fixtures/rust-thread-timers' / (case + '.rs'))
        (source / 'src/lib.rs').write_bytes(library)
        reference = stock_reference(directory, source, crate, rust_bin / 'cargo', result, expected)
        body = fixture.BODY.replace(b'value + 1', crate.replace('-', '_').encode() + b'::deliver(value).await')
        body = body.replace(b'ordinary-default-pools:', (name + ':').encode())
        project, capture = fixture.prepare(directory / 'application', rust_bin / 'cargo', name=name, body=body,
                                          outside_crate=(crate, '1.0.0', source))
        source.rename(directory / 'source-after-capture')
        require(not source.exists() and digest(library) == capture['outsideCrate']['source'],
                'rust-timer-captured-original-source')
        project_file = project / 'capsule-project.json'
        configuration = read_json(project_file)
        configuration['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000)
        project_file.write_text(json.dumps(configuration, indent=2) + '\n', encoding='utf-8')
        package = result / 'application-build'
        commands = Commands(ROOT, fresh(result / 'authoring-commands'), build_environment(directory),
                            deadline_seconds=900, command_seconds=900)
        commands.run('ordinary-offline-build', sys.executable, '-B', ROOT / 'tools/rust_capsule.py', 'build',
                     project, '--offline', '--repository', 'https://example.org/' + name,
                     '--output', package, '--packager', tools['package'], '--contracts-tool', tools['capsule_contracts'],
                     '--standard-runtime', work / 'std')
        original = read_json(package / 'rust-timer-object-origin.json')
        inspected = read_json(package / 'rust-timer-native-source.json')
        require(original['status'] == 'original-objects-matched' and original['originalCore'] == inspected['originalCore']
                and original['originalBodyImage'] == inspected['catalogueBodyDigest']
                and original['incomingPrivateUses'] == original['incomingMatched'] > 0
                and all(original['callbackRegistrationOffsets'][role] == inspected[role]['originalOffset']
                        for role in ('progress', 'release')), 'rust-timer-original-compiler-and-host-agree')
        # A registered Delay can retain its Native waker across reset until
        # dispatch returns. Pay for that owner only in the rearm programme.
        installed = dict(TIMER_LIMITS)
        cuts = dict(CAPACITY_LIMITS)
        if case == 'reuse':
            cuts['nativeOwners'] = installed['nativeOwners']
            installed['nativeOwners'] += 1
        node_results = []
        for number in (1, 2):
            node = run_normal(package, tools, result / f'node-{number}', pool_result=f'{name}:{expected}',
                              runtime_limits=installed, programme=TIMER_CASES)
            node_results.append(timer_costs(node, TIMER_CASES))
        refusals = {}
        for dimension, limit in cuts.items():
            limits = {**installed, dimension: limit}
            programme = RESULT_CASES if dimension == 'results' else CAPACITY_CASES
            refused = run_normal(package, tools, result / ('capacity-' + dimension), pool_result=f'{name}:{expected}',
                                 runtime_limits=limits, programme=programme)
            require(refused['actualDefaultThreadPoolProgress'] is False,
                    'rust-timer-original-capacity-refusal-and-fresh-activation')
            observed = timer_costs(refused, programme, dimension, limit)
            refusals[dimension] = {'limits': limits, **observed}
        records.append({'case': case, 'capture': capture, 'reference': reference,
                        'installedLimits': installed, 'capacityRefusals': refusals,
                        'original': original, 'nativeOriginal': inspected,
                        'component': read_json(package / 'rust-thread-component.json'), 'nodes': node_results})
    require(records[0]['original']['originalCore'] != records[1]['original']['originalCore']
            and records[0]['component']['componentDigest'] != records[1]['component']['componentDigest']
            and records[0]['original']['originalBodyImage'] == records[1]['original']['originalBodyImage'],
            'rust-timer-independent-applications-same-runtime')
    report = {'formatVersion': 1, 'status': 'passed', 'host': native, 'sysroot': prepared['identity'],
              'applications': records}
    write_json(output / 'qualified.json', report)
    return report
