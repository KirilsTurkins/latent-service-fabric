"""Source checks and response validation for signed Java worker and scheduled library calls."""
from __future__ import annotations

import json
import re
import time

from tools import ci_rust_artifacts as artifacts, ci_suite_inventory as registry
from tools.build_snapshot import MAX_SOURCE_LISTING_BYTES, SOURCE_ALLOWLIST, SnapshotLimits
from tools.java_guest import retained_fiber_inputs as inputs
from tools.rust_capsule_project import ROOT, read_file

CASE = 'runtime::signed_java_threads_spin_join_and_thread_local_use_real_activation_fibers'
WORKER_CASE = 'runtime::signed_java_published_libraries_use_unchanged_default_workers'
JAVA = 'sdk/java-guest/fibers/conformance/'
EXTRA_SOURCES = tuple(JAVA + name + 'Capsule.java' for name in (
    '', 'completable/', 'fiber-io/', 'worker-libraries/', 'timers/')) + tuple(
    'sdk/go-guest/runtime/' + name + '/main.go' for name in (
        'synchronization-conformance', 'managed-idle-conformance', 'published-conformance',
        'initializers-conformance', 'timers-conformance', 'checkpoints-conformance', 'conformance')) + (
    'sdk/rust-standard-runtime/owned-child-fixture/core.wat',
    'sdk/rust-standard-runtime/owned-child-fixture/world.wit')
ZERO_FIELDS = ('liveStores', 'activeReservations', 'brokerCalls', 'brokerSessions',
               'brokerHandles', 'brokerResults', 'brokerBufferBytes')


def need(value, reason):
    if not value:
        raise ValueError('java-retained-runtime-' + reason)


def source_domains(commands, selection, names=None):
    """Complete native capture; fixed supplementary evidence has its own cap."""
    domains = {
        'workers': set(EXTRA_SOURCES) | {'.github/workflows/java-published-workers.yml'},
        'scheduled': set(EXTRA_SOURCES) | {'.github/workflows/java-published-workers.yml',
            '.github/workflows/java-scheduled-library.yml',
            '.github/workflows/java-scheduled-development.yml',
            'sdk/java-guest/fibers/conformance/scheduled-library/Capsule.java'},
    }
    need(selection in domains, 'source-domain')
    if names is None:
        commands.command_seconds = 25
        raw = commands.run('source-paths', 'git', 'ls-files', '-z', '--', *SOURCE_ALLOWLIST,
                           max_output_bytes=MAX_SOURCE_LISTING_BYTES)
        need(len(raw) <= MAX_SOURCE_LISTING_BYTES and raw.endswith(b'\0'), 'source-path-bound')
        paths = raw[:-1].decode('utf-8').split('\0')
        need(len(paths) == len(set(paths)), 'source-path-duplicates')
        names = set(paths)
    else:
        names = set(names)
    limits = SnapshotLimits()
    need(100 <= len(names) <= limits.max_entries and all(
        any(name == root or name.startswith(root + '/') for root in SOURCE_ALLOWLIST)
        for name in names), 'native-source-count-or-root')
    supplemental = domains[selection]
    need(len(supplemental) == (18 if selection == 'scheduled' else 15)
        and not names.intersection(supplemental), 'fixed-supplement')
    def capture(selected, maximum, label):
        result, total = {}, 0
        for name in sorted(selected):
            need(time.monotonic() < commands.deadline, 'source-deadline')
            data = read_file(ROOT / name, limits.max_file_bytes)
            total += len(data)
            need(total <= maximum, label)
            result[name] = inputs.identity(data)
        need(time.monotonic() < commands.deadline, 'source-deadline')
        return result
    return {'native': capture(names, limits.max_total_bytes, 'native-source-total'),
        'supplementary': capture(supplemental, 16 * 1024**2, 'supplement-total')}


def require_source(commands, revision, stage):
    if re.fullmatch(r'[0-9a-fA-F]{40}|[0-9a-fA-F]{64}', revision) is None:
        raise artifacts.ArtifactError('missing-source-commit')
    commands.command_seconds = 25
    raw = commands.run(stage, 'git', '-c', 'core.fsmonitor=false', '-c', 'gc.auto=0',
        'rev-parse', '--verify', 'HEAD')
    if raw.strip() != revision.lower().encode():
        raise artifacts.ArtifactError('inventory-source-checkout-mismatch')


def observations(raw, *, worker=False, filtered=51):
    need(type(worker) is bool, 'closed-observation-selection')
    case = WORKER_CASE if worker else CASE
    fixture = 'java-worker-libraries' if worker else 'java-fibers'
    profile = b'teavm-activation-fibers-io-v1' if worker else b'teavm-activation-fibers-v1'
    need(len(raw) <= artifacts.MAX_OUTPUT_BYTES, 'output-bound')
    need(re.findall(rb'^test ([a-zA-Z0-9_:]+) \.\.\. ok$', raw, re.M) == [case.encode()], 'exact-case')
    summaries = re.findall(rb'^test result: ok\. (\d+) passed; (\d+) failed; '
        rb'(\d+) ignored; (\d+) measured; (\d+) filtered out;', raw, re.M)
    need(summaries == [(b'1', b'0', b'0', b'0', str(filtered).encode())], 'one-executed-no-skip')
    setup = re.findall(rb'^' + profile + rb' signed-preparation-setup-micros=(\d+) '
        rb'stores-created=0 guest-activations=0$', raw, re.M)
    need(len(setup) == 1, 'normal-preparation')
    rows = [json.loads(line, object_pairs_hook=registry.unique_object)
            for line in re.findall(rb'^LSF_JAVA_RETAINED=(\{[^\r\n]*\})$', raw, re.M)]
    need(len(rows) == 12, 'twelve-calls')
    created = 0
    for index, row in enumerate(rows):
        iteration, mode = divmod(index, 4)
        expected_id = f'{fixture}-{iteration}-{mode}'
        need(type(row) is dict and set(row) == {*ZERO_FIELDS, 'activationId', 'iteration', 'mode',
            'value', 'cpuFuel', 'reportedPeakMemoryBytes', 'storesBefore', 'storesCreated'}, 'row-fields')
        need(row['activationId'] == expected_id and row['iteration'] == iteration
            and row['mode'] == mode and row['value'] == 42, 'actual-id-mode-value')
        need(all(type(value) is int and 0 <= value <= 2**64 - 1
            for key, value in row.items() if key != 'activationId'), 'numeric-fields')
        need(0 < row['cpuFuel'] <= 10_000_000_000
            and 0 < row['reportedPeakMemoryBytes'] <= 64 * 1024**2, 'original-budget')
        need(row['storesBefore'] == created and row['storesCreated'] > created, 'fresh-stores')
        need(all(row[field] == 0 for field in ZERO_FIELDS), 'actual-idle-counters')
        created = row['storesCreated']
    return {'case': case, 'passed': 1, 'failed': 0, 'ignored': 0, 'filteredOut': filtered,
            'setupMicroseconds': int(setup[0]), 'calls': rows, 'stdout': inputs.identity(raw)}
