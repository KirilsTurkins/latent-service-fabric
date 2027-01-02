"""Source capture and digest checks for the signed Java scheduled library."""
from __future__ import annotations

import hashlib
import re
import time

from tools import ci_rust_artifacts as artifacts
from tools.build_snapshot import MAX_SOURCE_LISTING_BYTES, SOURCE_ALLOWLIST, SnapshotLimits
from tools.rust_capsule_project import ROOT, read_file

REPOSITORY = 'KirilsTurkins/latent-service-fabric'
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


def identity(raw):
    return {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


def source_domains(commands, names=None):
    """Complete native capture; fixed supplementary evidence has its own cap."""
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
    supplemental = set(EXTRA_SOURCES) | {
        '.github/workflows/java-scheduled-library.yml',
        '.github/workflows/java-scheduled-development.yml',
        'sdk/java-guest/fibers/conformance/scheduled-library/Capsule.java'}
    need(len(supplemental) == 17
        and not names.intersection(supplemental), 'fixed-supplement')
    def capture(selected, maximum, label):
        result, total = {}, 0
        for name in sorted(selected):
            need(time.monotonic() < commands.deadline, 'source-deadline')
            data = read_file(ROOT / name, limits.max_file_bytes)
            total += len(data)
            need(total <= maximum, label)
            result[name] = identity(data)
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
