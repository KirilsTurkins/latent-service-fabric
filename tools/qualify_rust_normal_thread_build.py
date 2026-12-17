"""Build an outside project with the ordinary Rust SDK and execute its signed package."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import rust_owned_thread_fixture as fixture, rust_standard_sysroot_build as sysroot
from tools.build_observation import build_environment
from tools.phase2_operator_process import require
from tools.qualify_rust_standard_clocks import source_archive
from tools.qualify_rust_thread_runtime import build_worker_host
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, digest, fresh, read_file, read_json, write_json
from tools.rust_thread_runtime_node import EXIT_CASES, FLUSH_CASES, HEAP_CASES, STACK_CASES, run_normal


def library_reference(work: Path, output: Path, rustc: Path, captured: dict, project: str) -> dict:
    source = work / 'source-after-capture/src/lib.rs'
    require(digest(read_file(source)) == captured['source'], 'rust-thread-reference-original-source')
    if project == 'waits':
        require(digest(read_file(source.with_name('condition.rs'))) == captured['condition'],
                'rust-thread-reference-original-atomic-loops')
    commands = Commands(ROOT, fresh(output / 'reference-commands'), build_environment(work),
                        deadline_seconds=90, command_seconds=60)
    library = work / 'libapplication_dependency.rlib'
    binary = work / 'reference-workers'
    commands.run('ordinary-native-rlib', rustc, '--edition=2021', '--crate-type=rlib',
                 '--crate-name=application_dependency', source, '-o', library)
    commands.run('ordinary-native-threads', rustc, '--edition=2021',
                 ROOT / 'tools/fixtures' / ('rust-thread-' + project) / 'reference.rs', '--extern',
                 'application_dependency=' + str(library), '-o', binary)
    result = commands.run('native-worker-result', binary)
    expected = 88 if project == 'waits' else 126
    require(result == f'{expected}\n'.encode(), 'rust-thread-reference-result')
    record = {'source': captured['source'], 'result': expected, 'commands': commands.records}
    if project == 'waits':
        handoff = commands.run('native-worker-handoff', binary, 'handoff').decode().strip()
        require(handoff == 'root=71, worker=93, initial=0', 'rust-thread-local-handoff-reference')
        record['workerHandoff'] = handoff
        scoped = commands.run('native-scoped-borrowed-workers', binary, 'scoped').decode().strip()
        require(scoped == 'joined=17, samples=[7, 10, 24], TLS drops=1', 'rust-scoped-worker-reference-result')
        record['scopedWorkerResult'] = scoped
        progress = commands.run('native-guard-progress', binary, 'guard-progress').decode().strip()
        require(progress == 'mutex=32, rwlock=32', 'rust-guard-progress-reference-result')
        record['guardProgress'] = progress
        probes = {}
        for kind, expected_result in (('barrier', '16 generations, one leader each'),
                                      ('once-wait', 'published:published'),
                                      ('channel-timeout', 'timeout, received 42, disconnected')):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == expected_result, 'rust-worker-rendezvous-reference')
            probes[kind] = value
        for kind in ('try-lock', 'try-read', 'try-write'):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == f'{kind}: owner released after 128 or more busy probes', 'rust-contended-probe-reference')
            probes[kind] = value
        record['publicPolling'] = {}
        for kind in ('spin-hint', 'join-poll', 'scoped-join-poll', 'try-recv-empty', 'try-iter-empty', 'try-send-full',
                     'once-poll', 'once-lock-poll', 'lazy-lock-poll', 'atomic-handshake', 'exchange', 'weak-exchange',
                     'swap', 'read-before-retry', 'scalar-fold', 'ticket-lock', 'word-lock'):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == f'{kind}: independently scheduled', 'rust-public-polling-reference')
            record['publicPolling'][kind] = value
        record['contendedProbes'] = probes
        record['workerStacks'] = {}
        record['workerExit'] = {}
        record['bufferedOutput'] = {}
        for kind, expected_output in (('flush-ok', 'flushed=8'), ('flush-error', 'observed flush panic')):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == expected_output, 'rust-worker-buffered-reference')
            record['bufferedOutput'][kind] = value
        for kind in ('worker-panic', 'drop-panic', 'detached-panic', 'detached-ok'):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == ('joined=42' if kind == 'detached-ok' else 'observed worker panic'),
                    'rust-worker-exit-reference')
            record['workerExit'][kind] = value
        for kind, joined in (('single-stack', 1), ('shared-stack', 2)):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == f'joined 16MiB stacks={joined}', 'rust-worker-stack-reference')
            record['workerStacks'][kind] = value
        record['workerHeap'] = {}
        for kind, pages in (('single-heap', 4096), ('shared-heap', 8192)):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == f'touched 4KiB blocks={pages}', 'rust-worker-heap-reference')
            record['workerHeap'][kind] = value
        parked = {}
        for kind, size in (('park-empty', 0), ('park-held', 2 * 1024 * 1024)):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            pages = size // 4096
            checksum = (size - pages) * 0x5a + sum(index % 256 for index in range(pages))
            require(value == f'length={size}, capacity={size}, checksum={checksum}', 'rust-parked-capacity-reference')
            parked[kind] = value
        for kind in ('child-mutex', 'child-write', 'child-read'):
            value = commands.run('native-' + kind, binary, kind).decode().strip()
            require(value == f'{kind}: child-owned guard released', 'rust-child-held-guard-reference')
            probes[kind] = value
        sequential = commands.run('native-sequential-joined-threads', binary, 'sequential-starts').decode().strip()
        require(sequential == 'joined=16, refused=none', 'rust-native-sequential-success')
        record['sequentialStarts'] = sequential
        record['parkedCapacity'] = parked
    return record


def check_calls(node, scoped):
    calls = node['programme']
    if not scoped:
        require(node['status'] == 'passed' and len(calls) == 5, 'rust-normal-authoring-signed-cases')
        return
    require(node['status'] == 'passed' and len(calls) == 28 + len(HEAP_CASES) + len(STACK_CASES) + len(EXIT_CASES),
            'rust-normal-authoring-signed-cases')
    exits = [row for row in calls if row['argument'] in {case[0] for case in EXIT_CASES}]
    require([row['activation'] for row in exits] == [case[1] for case in EXIT_CASES]
            and all(row['cost']['lifecycleRoots']['retired'] == 1
                    and row['cost']['guardedStacks']['mappings'] == 2 for row in exits),
            'rust-worker-exit-cross-tenant-recovery')
    stacks = [row for row in calls if row['argument'] in ('single-stack', 'shared-stack')]
    require([row['activation'] for row in stacks] == [case[1] for case in STACK_CASES]
            and stacks[1]['exhaustedDimension'] == 'memory-bytes'
            and all(row['cost']['lifecycleRoots']['retired'] == 1 for row in stacks)
            and stacks[1]['cost']['guardedStacks']['mappings'] == stacks[0]['cost']['guardedStacks']['mappings'],
            'rust-worker-stack-refused-before-native-start')
    heap = [row for row in calls if row['argument'] in ('single-heap', 'shared-heap')]
    require([row['activation'] for row in heap] == [case[1] for case in HEAP_CASES]
            and heap[1]['exhaustedDimension'] == 'memory-bytes'
            and all(row['cost']['lifecycleRoots']['retired'] == 1 for row in heap)
            and heap[1]['cost']['guardedStacks']['mappings'] > heap[0]['cost']['guardedStacks']['mappings'],
            'rust-worker-heap-cross-tenant-recovery')
    require([row['tenant'] for row in calls[-6:]] ==
            ['examples', 'examples', 'foreign', 'foreign', 'foreign', 'examples'],
            'rust-thread-bidirectional-tenant-recovery')


def ordinary_build(work, output, application, tools, name, rust_bin):
    package = output / 'application-build'
    commands = Commands(ROOT, fresh(output / 'authoring-commands'), build_environment(work),
                        deadline_seconds=900, command_seconds=900)
    commands.run('ordinary-offline-build', sys.executable, '-B', ROOT / 'tools/rust_capsule.py', 'build', application,
                 '--offline', '--repository', 'https://example.org/' + name, '--output', package,
                 '--packager', tools['package'], '--contracts-tool', tools['capsule_contracts'],
                 '--standard-runtime', work / 'std', '--rust-bin', rust_bin)
    return package


def qualify_polling(work, output, application, tools, name, rust_bin, probes):
    entry = application / 'src/lib.rs'
    original = read_file(entry)
    try:
        entry.write_bytes(read_file(work / 'polling.rs'))
        package = ordinary_build(work, output, application, tools, name, rust_bin)
    finally:
        entry.write_bytes(original)
    repeat = ('atomic-handshake', 'exchange', 'weak-exchange', 'swap', 'read-before-retry', 'scalar-fold',
              'ticket-lock', 'word-lock')
    node = run_normal(package, tools, output / 'node-polling', pool_result='ordinary-default-pools:42',
                      contended_probes=probes, repeat_probes=repeat, drain_cases=FLUSH_CASES)
    calls = node['programme']
    drain = calls[-len(FLUSH_CASES):]
    require(node['status'] == 'passed' and len(probes) == 17
            and len(calls) == 5 + len(probes) + 2 * len(repeat) + len(drain)
            and [row['argument'] for row in calls[5:5 + len(probes)]] == list(probes)
            and [row['tenant'] for row in calls[5 + len(probes):-len(drain)]] == ['foreign', 'examples'] * len(repeat)
            and [row['tenant'] for row in drain] == ['examples', 'examples', 'foreign', 'foreign', 'examples']
            and all(row['physicalRetirementObserved'] for row in calls), 'rust-thread-poll-retirement')
    return {'signedCalls': len(calls), 'probes': list(probes), 'repeatProbes': list(repeat),
            'bufferedOutput': [row['activation'] for row in drain],
            'componentRecord': digest(read_file(package / 'rust-thread-component.json')),
            'buildRecord': digest(read_file(package / 'BUILD-COMPLETE.json')),
            'nodeRecord': digest(read_file(output / 'node-polling/qualified.json', 8 * 1024 * 1024))}


def qualify(output: Path, rust_bin: Path, cargo_target: Path, *, project_kind='outside'):
    output = fresh(output)
    stage = 'build-matching-host'
    try:
        native, tools = build_worker_host(cargo_target, output)
        with tempfile.TemporaryDirectory(prefix='lsf-ordinary-rust-thread-') as directory:
            work = Path(directory)
            stage = 'build-owned-sysroot'
            archive = work / 'rust-src-1.97.1.tar.xz'
            source_archive(archive)
            timers = project_kind == 'timers'
            prepared = sysroot.build(archive, work / 'std', rust_bin, threads=True, timers=timers)
            if timers:
                from tools import rust_idle_timer_qualification
                stage = 'outside-timer-libraries'
                return rust_idle_timer_qualification.qualify(work, output, rust_bin, tools, native, prepared)
            stage = 'capture-outside-project'
            native_reference = None
            if project_kind in ('alloc', 'waits'):
                name, expected = (('outside-timed-workers', 'outside-timed-workers:88') if project_kind == 'waits' else
                                  ('outside-allocated-samples', 'outside-allocated-sum:126'))
                application, capture = fixture.prepare_worker_library(work / 'application', rust_bin / 'cargo', project_kind)
                stage = 'native-library-reference'
                native_reference = library_reference(work, output, rust_bin / 'rustc', capture['outsideCrate'], project_kind)
            elif project_kind in ('original', 'outside'):
                name, body, expected = 'ordinary-thread-inputs', fixture.BODY, 'ordinary-default-pools:42'
                if project_kind == 'outside':
                    name, expected = 'neighbourhood-quantities', 'outside-quantities:84'
                    body = body.replace(b'send.send(41)', b'send.send(83)')
                    body = body.replace(b'ordinary-default-pools:', b'outside-quantities:')
                application, capture = fixture.prepare(work / 'application', rust_bin / 'cargo',
                                                       name=name, body=body)
            else:
                raise ValueError('rust-normal-authoring-project')
            project_path = application / 'capsule-project.json'
            project = read_json(project_path)
            project['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000)
            project_path.write_bytes((json.dumps(project, indent=2) + '\n').encode())
            stage = 'ordinary-offline-build'
            package = ordinary_build(work, output, application, tools, name, rust_bin)
            stage = 'signed-node'
            scoped = native_reference.get('scopedWorkerResult') if native_reference else None
            node = run_normal(package, tools, output / 'node', pool_result=expected, scoped_result=scoped,
                              guard_progress=native_reference.get('guardProgress') if native_reference else None,
                              contended_probes=native_reference.get('contendedProbes') if native_reference else None,
                              parked_capacity=native_reference.get('parkedCapacity') if native_reference else None)
            check_calls(node, scoped)
            record = {'formatVersion': 1, 'status': 'passed', 'host': native, 'sysroot': prepared['identity'],
                'project': name, 'expectedPoolResult': expected,
                'capturedRuntimeArtifact': capture['runtimeArtifact'], 'projectLimits': project['limits'],
                'build': read_json(package / 'BUILD-COMPLETE.json'),
                'component': read_json(package / 'rust-thread-component.json'),
                'signedCalls': node['programme'], 'cliCalls': node['cliCalls']}
            if native_reference is not None:
                record['outsideCrate'] = capture['outsideCrate']
                record['nativeTimedWaitReference' if project_kind == 'waits' else 'nativeAllocatorReference'] = native_reference
            if scoped:
                record['parkedWorkers'] = {
                    name: {'nodeRssBytes': value['active']['os']['metrics']['rssBytes'],
                           'nodeThreads': value['active']['os']['metrics']['threads'],
                           'rootPeaksWhileParked': value['tenantRootPeaks'],
                           'rootLimitsWhileParked': value['tenantRootLimits'],
                           'sessionMemory': value['sessionMemory'],
                           'reusableSessionSlots': value['reusableSessionSlots'],
                           'runtime': value['runtime'],
                           'guestPeakBytes': next(item['peakMemoryBytes'] for item in node['programme']
                                                  if item['argument'] == name)}
                    for name, value in node['parkedWorkers'].items()}
                record['cellPressure'] = node['parkedWorkers']['park-held']['pressure']
                stage = 'signed-polling-component'
                record['polling'] = qualify_polling(work, fresh(output / 'polling'), application, tools,
                                                    name, rust_bin, native_reference['publicPolling'])
            write_json(output / 'qualified.json', record)
            return record
    except BaseException:
        write_json(output / 'FAILED.json', {'status': 'failed', 'stage': stage})
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rust-bin', type=Path, required=True)
    parser.add_argument('--cargo-target', type=Path, required=True)
    parser.add_argument('--project', choices=('original', 'outside', 'alloc', 'waits', 'timers'), default='outside')
    args = parser.parse_args()
    print(qualify(args.output, args.rust_bin, args.cargo_target, project_kind=args.project)['status'])
