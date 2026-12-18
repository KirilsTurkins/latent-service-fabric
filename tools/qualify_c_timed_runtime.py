"""One normal captured C build and its signed finite threading programme."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import c_capsule_build as compiler
from tools import c_thread_runtime_fixture as fixture, c_timed_runtime_node as node
from tools import c_timed_runtime_fixture as timed
from tools import qualify_c_thread_runtime as original
from tools.java_replay_materials import git_source_identity
from tools.c_guest.threading import IMPORTS, PROFILE, RECIPE as THREAD_RECIPE
from tools.c_guest import threading_compatibility as compatibility
from tools.c_guest.threading_compatibility import RECIPE as COMPATIBILITY_RECIPE
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity, source_identity
from tools.qualify_sdk_scratch import package_identity
from tools.rust_capsule_project import ROOT, checked_path, fresh, inventory, read_file, read_json, snapshot, write_json

MATERIALS = ('tools/qualify_c_timed_runtime.py', 'tools/c_timed_runtime_fixture.py',
    'tools/c_timed_runtime_node.py', 'tools/host_codec_retirement_native_products.py',
    'tools/c_timed_current_products.py', 'tools/qualify_host_codec_native.py',
    'tools/host_codec_wasmtime.py', 'tools/result_owner_bytes.py',
    'tools/phase3_resource_identity.py', 'tools/java_replay_materials.py',
    'tools/tests/test_c_timed_current_products.py',
    'tools/guest_runtime_profiles.py', '.github/workflows/c-timed-runtime.yml',
    'tools/c_mutex_mailbox_fixture.py', *('tools/fixtures/c-mutex-mailbox/' + name for name in
        ('mailbox.c', 'mailbox.h', 'polling.c', 'atomics.c', 'integer-handoff.c', 'compiled-progress.c',
         'session.c', 'session.h', 'reference.c')),
    fixture.FIXTURE + 'timing.h', 'tools/c_timed_source_controls.py',
    'tools/tests/fixtures/c-timed-broadcast-source.c',
    'tools/tests/fixtures/c-timed-broadcast-source.cjs',
    'tools/tests/fixtures/c-timed-deadline-source.c',
    'tools/tests/fixtures/c-timed-deadline-source.cjs',
    'tools/tests/fixtures/c-timed-deadline-source.posix.c')


def materials():
    result = original.materials()
    result.update({name: file_identity(ROOT / name, 4 * 1024**2) for name in MATERIALS})
    require(len(result) <= 256 and sum(row['bytes'] for row in result.values()) <= 16 * 1024**2,
        'c-timed-helper-bounds')
    return result


def build_evidence(artifact, source):
    marker = read_json(artifact / 'BUILD-COMPLETE.json')
    observed = read_json(artifact / 'build-observation.json')
    component = file_identity(artifact / 'component.wasm', 8 * 1024**2)
    require(read_file(artifact / 'source-inputs.json') == source
            and marker['packageAssembled'] is True
            and marker['sourceDigest'] == file_identity(artifact / 'source-inputs.json')['sha256']
            and marker['observationDigest'] == file_identity(artifact / 'build-observation.json')['sha256']
            and marker['componentDigest'] == observed['componentDigest'] == component['sha256']
            and observed['componentSize'] == component['bytes'], 'c-thread-normal-build-identity')
    require(observed['parameters'] == {'compiler': 'zig-cc', 'fixture': 'application',
            'target': 'wasm32-wasi', 'optimization': 'O2'}
            and any(row['stage'] == 'zig' and row['exitCode'] == 0 for row in marker['commands'])
            and all(row['exitCode'] == 0 for row in marker['commands']),
            'c-thread-original-compiler-success')
    derivation = read_json(artifact / 'c-threading-derivation.json')
    require(set(derivation) == {'formatVersion', 'profile', 'originalCoreDigest',
            'derivedCoreDigest', 'publicExport', 'rootRecordBytes',
            'canonicalComponentAuthenticated', 'standardRuntimeQualified'}
            and type(derivation['formatVersion']) is int and derivation['formatVersion'] == 1
            and derivation['profile'] == PROFILE and derivation['publicExport'] == fixture.API + '#greet'
            and type(derivation['rootRecordBytes']) is int and derivation['rootRecordBytes'] == 144
            and derivation['canonicalComponentAuthenticated'] is False
            and derivation['standardRuntimeQualified'] is False
            and all(type(derivation[name]) is str
                    and re.fullmatch(r'sha256:[0-9a-f]{64}', derivation[name])
                    for name in ('originalCoreDigest', 'derivedCoreDigest')),
            'c-thread-compiler-mechanism-not-runtime-qualification')
    for name in ('compiler-inputs.json', 'c-threading-derivation.json',
                 'c-threading-compatibility.json', 'recipe-inputs.json'):
        identity = file_identity(artifact / name, 16 * 1024**2)
        material = {'compiler-inputs.json': 'c-compiler-sysroot-and-isolation',
                    'c-threading-derivation.json': 'c-threading-derivation',
                    'c-threading-compatibility.json': 'c-threading-compatibility',
                    'recipe-inputs.json': 'build-recipe'}[name]
        require([row for row in observed['materials'] if row['name'] == material] == [
            {'name': material, 'digest': identity['sha256'], 'size': identity['bytes']}],
            'c-thread-observed-compiler-material')
    capsule = read_json(artifact / 'capsule.json')
    require(capsule['execution']['threading'] == 'cooperative'
            and len(capsule['imports']) == 5
            and {row['contract'] for row in capsule['imports']} == set(timed.IMPORTS)
            and all(row['optional'] is False for row in capsule['imports'])
            and capsule['exports'] == [fixture.API], 'c-thread-selected-normal-component-contract')
    from tools.c_guest import threading
    for path, sha256 in threading.CLOCK_LIBC.items():
        name = threading.clock_libc_material_name(path)
        rows = [row for row in observed['materials'] if row['name'] == name]
        require(len(rows) == 1 and rows[0]['digest'] == 'sha256:' + sha256
                and type(rows[0]['size']) is int and 0 < rows[0]['size'] <= 32768,
                'c-timed-all-original-clock-material-pins')
    for path, sha256 in threading.POLL_LIBC.items():
        name = threading.poll_libc_material_name(path)
        rows = [row for row in observed['materials'] if row['name'] == name]
        require(len(rows) == 1 and rows[0]['digest'] == 'sha256:' + sha256
                and type(rows[0]['size']) is int and 0 < rows[0]['size'] <= threading.POLL_LIBC_MAX_BYTES,
                'c-timed-all-selected-poll-material-pins')
    return {'component': component, 'marker': marker, 'derivation': derivation,
            'compatibilityAssets': original.supplement_evidence(artifact, component, derivation),
            'package': package_identity(artifact, marker)}


def verify_mailbox_and_clock_sleeps(outcomes, stock_mailbox):
    modes = [row['mode'] for row in outcomes]
    require(modes == [*timed.mailbox.CASES, *timed.CLOCK_SLEEPS], 'c-mailbox-and-clock-case-order')
    mailbox_count = len(timed.mailbox.CASES)
    require(all(row['witness']['checksum'] == stock_mailbox[row['mode']] for row in outcomes[:mailbox_count]),
            'c-mutex-mailbox-signed-and-stock-match')
    for row in outcomes[mailbox_count:]:
        witness = row['witness']
        require(witness['clock'] == 'CLOCK_MONOTONIC'
                and witness['absolute'] is (row['mode'] == 'timed-clock-absolute')
                and witness['siblingRanBeforeReturn'] is True
                and witness['timers'] == 1 and witness['parkedTasks'] == 2,
                'c-clock-sleep-signed-wait-and-sibling')


def _qualify(prepared, output, *, current=False):
    require(type(current) is bool, 'c-timed-explicit-current-product-selection')
    require(sys.platform == 'linux' and sys.version_info >= (3, 13) and os.geteuid() != 0,
            'c-thread-unprivileged-linux-python313')
    if current:
        from tools import c_timed_current_products as products
        native_evidence = products.native_evidence
    else:
        from tools import host_codec_retirement_native_products as products
        native_evidence = lambda path: original.native_evidence(products, path)
    output = output.absolute()
    require(output != ROOT and output not in ROOT.parents and ROOT not in output.parents,
            'c-thread-output-outside-checkout')
    output = fresh(output)
    stage = 'authenticate-current-source-native-products' if current else 'authenticate-current-frozen-native-products'
    record = {'schemaVersion': 'latent.c.thread-runtime.qualification.v1',
              'status': 'incomplete', 'profile': PROFILE, 'full744Qualified': False,
              'clockRuntimeProfile': timed.standard_facilities.PROFILE,
              'nativeProductsRebuilt': current, 'otherLanguageComponentsRebuilt': False}
    if current:
        record['nativeProductsCurrentSourceVerified'] = False
    started = time.monotonic()
    try:
        before, source_proof, native = native_evidence(prepared)
        if current:
            record['nativeProductsCurrentSourceVerified'] = True
        record.update(producer={'source': before['compiledSource'], 'receipt': before},
                      consumerNativeSource=source_proof['consumerNativeSource'],
                      nativeSourceCompatibility=source_proof, materials=materials())
        stage = 'normal-selected-c-application'
        record['stockMutexMailbox'] = timed.mailbox.reference(output)
        record['stockClockSleeps'] = timed.stock_clock_sleeps(output)
        application = timed.prepare(output / 'application')
        source = inventory(snapshot(application))
        stage = 'one-normal-captured-selected-c-build'
        artifact = compiler.build(application, output / 'build', native['capsule_contracts'],
                                  native['package'], 'https://github.com/KirilsTurkins/latent-service-fabric')
        record['build'] = build_evidence(artifact, source)
        stage = 'signed-c-thread-lifecycle-timers-and-completed-joins'
        record['node'] = node.run(artifact, native, output / 'node')
        require(record['node']['status'] == 'passed'
                and record['node']['programme']['status'] == 'passed'
                and record['node']['programme']['originalSeventeenOutcomePrefix'] == 17
                and record['node']['programme']['originalTwentyOutcomePrefix'] == 20
                and record['node']['programme']['originalThirtySixOutcomePrefix'] == 36
                and len(record['node']['programme']['outcomes']) == 37 + len(timed.READY_JOINS) + len(timed.SEMAPHORES) + len(timed.RWLOCKS)
                    + len(timed.mailbox.CASES) + len(timed.CLOCK_SLEEPS),
                'c-timed-all-original-twenty-and-sixteen-timed-outcomes')
        require(record['node']['programme']['outcomes'][36]['mode'] == timed.SELECT_MODE
                and record['node']['programme']['descriptorFreeSelectTimerCaseQualified'] is True,
                'c-timed-exact-descriptor-free-select-outcome')
        tail = record['node']['programme']['outcomes'][37:]
        joined_end = len(timed.READY_JOINS)
        semaphore_end = joined_end + len(timed.SEMAPHORES)
        rwlock_end = semaphore_end + len(timed.RWLOCKS)
        completed, semaphores, rwlocks = tail[:joined_end], tail[joined_end:semaphore_end], tail[semaphore_end:rwlock_end]
        verify_mailbox_and_clock_sleeps(tail[rwlock_end:], record['stockMutexMailbox'])
        require([row['mode'] for row in rwlocks] == list(timed.RWLOCKS)
                and all(row['witness']['lockDestroyedAfterJoin'] for row in rwlocks)
                and rwlocks[0]['witness']['overlappingReaders'] == 2, 'c-timed-rwlock-live-shared-and-exclusive')
        require([row['mode'] for row in semaphores] == list(timed.SEMAPHORES)
                and [row['witness']['semaphoreOutcome'] for row in semaphores] == ['posted', 'expired']
                and all(row['witness']['timers'] == 1 and row['witness']['permitCountAfterJoin'] == 0
                        for row in semaphores), 'c-timed-semaphore-real-ownership-and-outcomes')
        require([row['mode'] for row in completed] == list(timed.READY_JOINS)
                and all(row['witness']['joinedWaits'] == fixture.LIMITS['waits']
                        and row['witness']['releasedWaits'] == 0 for row in completed),
                'c-completed-joins-preserve-all-wait-owners')
        if current:
            stage = 'compiled-source-checkpoints'
            cpu_project = timed.prepare(output / 'checkpoint-application', source_checkpoints=True)
            cpu_artifact = compiler.build(cpu_project, output / 'checkpoint-build', native['capsule_contracts'],
                                          native['package'], 'https://github.com/KirilsTurkins/latent-service-fabric')
            cpu = node.run(cpu_artifact, native, output / 'checkpoint-node', source_checkpoints=True)
            require(all(row['witness']['checksum'] == record['stockMutexMailbox'][row['mode']]
                        for row in cpu['programme']['outcomes']), 'c-captured-source-checkpoint-progress')
            record['sourceCheckpoints'] = cpu['programme']
        stage = 'unchanged-source-tools-products-and-original-build'
        require(time.monotonic() - started <= 1100
                and source_identity(ROOT) == source_proof['consumerNativeSource']
                and native_evidence(prepared) == (before, source_proof, native)
                and materials() == record['materials']
                and inventory(snapshot(application)) == source
                and build_evidence(artifact, source) == record['build'], 'c-thread-final-source-product-and-build-fence')
        record.update(status='passed', observedCases=len(record['node']['programme']['outcomes']))
        write_json(output / 'qualification.json', record)
        return record
    except BaseException as error:
        record.update(status='failed', stage=stage, errorCategory=type(error).__name__, qualification=False)
        try:
            write_json(output / 'FAILED.json', record)
        except BaseException:
            pass
        raise


def qualify(prepared, output):
    """Keep the historical authenticated frozen-product route unchanged."""
    return _qualify(prepared, output)


def qualify_current(prepared, output, revision):
    """Produce and consume the current-source products in one owner process."""
    require(sys.platform == 'linux' and sys.version_info >= (3, 13) and os.geteuid() != 0,
            'c-thread-unprivileged-linux-python313')
    from tools import c_timed_current_products as current
    from tools import qualify_host_codec_native as producer
    prepared, output = checked_path(prepared), checked_path(output)
    for path in (prepared, output):
        require(path != ROOT and path not in ROOT.parents and ROOT not in path.parents,
                'c-thread-output-outside-checkout')
        require(not path.exists(), 'c-thread-output-must-be-fresh')
    require(prepared != output and prepared not in output.parents and output not in prepared.parents,
            'c-thread-independent-output-directories')
    head, _ = current.current_source()
    require(revision == head, 'c-thread-current-expected-revision')
    inputs, owner_inputs = producer.materials(ROOT), materials()
    require(all(name not in inputs or inputs[name] == identity for name, identity in owner_inputs.items()),
            'c-thread-current-material-overlap')
    current.committed_materials(head, inputs | owner_inputs)
    current.verify_coverage(head, inputs)
    producer.qualify(prepared, head)
    return _qualify(prepared, output, current=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--prepared', type=Path)
    group.add_argument('--produce-current', type=Path)
    parser.add_argument('--source-commit')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.produce_current is not None:
        if args.source_commit is None:
            parser.error('--produce-current requires --source-commit')
        result = qualify_current(args.produce_current, args.output, args.source_commit)
    else:
        if args.source_commit is not None:
            parser.error('--source-commit requires --produce-current')
        result = qualify(args.prepared, args.output)
    print(json.dumps({'status': result['status']}))
