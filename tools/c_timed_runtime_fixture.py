"""One normal captured C project with explicit standard-clock selection."""
import json
from pathlib import Path
import subprocess

from tools import c_thread_runtime_fixture as original
from tools.c_guest import standard_facilities
from tools.c_guest.threading import IMPORTS as THREAD_IMPORTS
from tools.rust_capsule_project import read_file, snapshot
from tools import c_capsule_project, c_mutex_mailbox_fixture as mailbox

ROOT = original.ROOT
FIXTURE = original.FIXTURE
IMPORTS = (*THREAD_IMPORTS, *standard_facilities.IMPORTS)
MODES = tuple('timed-' + name + suffix for name in (
    'sleep', 'mutex-timeout', 'mutex-notify', 'condition-notify', 'condition-timeout', 'condition-broadcast')
    for suffix in ('', '-c11'))
SELECT_MODE = 'timed-select'
CLOCK_SLEEPS = ('timed-clock-relative', 'timed-clock-absolute')
READY_JOINS = ('timed-join-ready-pthread', 'timed-join-ready-c11')
SEMAPHORES = ('timed-semaphore-post', 'timed-semaphore-timeout')
RWLOCKS = ('timed-rwlock-shared-handoff', 'timed-rwlock-writer-handoff',
           'timed-rwlock-read-timeout', 'timed-rwlock-write-timeout', 'timed-rwlock-expiry-before-writer')


def stock_clock_sleeps(output: Path):
    source = ROOT / 'tools/tests/fixtures/c-timed-deadline-source.posix.c'
    binary = output / 'stock-clock-sleeps'
    subprocess.run(['cc', '-std=c17', '-Wall', '-Wextra', '-Werror', source, '-o', binary],
                   check=True, timeout=30)
    observed = subprocess.check_output([binary], text=True, timeout=5).split()
    if observed != ['monotonic-absolute', 'monotonic-relative', 'realtime-relative']:
        raise ValueError('c-clock-sleep-posix-reference')
    return observed


def prepare(directory: Path, *, source_checkpoints=False) -> Path:
    project = original.prepare(directory)
    (project / 'src/timing.h').write_bytes(read_file(ROOT / (FIXTURE + 'timing.h')))
    config = json.loads(read_file(project / 'capsule-project.json'))
    config['runtimeProfile'] = standard_facilities.PROFILE
    if source_checkpoints:
        from tools.c_guest.threading import SOURCE_CHECKPOINT_PROFILE
        config['threadingProfile'] = SOURCE_CHECKPOINT_PROFILE
    (project / 'capsule-project.json').write_text(json.dumps(config, sort_keys=True, indent=2) + '\n')
    mailbox.install(project)
    c_capsule_project.validate(snapshot(project))
    return project


def observation(value, mode):
    if mode in (*mailbox.CASES, *mailbox.CHECKPOINT_CASES, *mailbox.PERIODIC_CASES):
        checksum = mailbox.expected(mode)
        if value != str(checksum):
            raise ValueError('c-mutex-mailbox-checksum')
        if mode in mailbox.PERIODIC_CASES:
            return {'callbacks': 1 if mode == 'periodic-library-stop' else 3, 'checksum': checksum,
                    'clock': 'CLOCK_MONOTONIC', 'joinedWorker': True}
        if mode in mailbox.CHECKPOINT_CASES:
            return {'phases': 4, 'checksum': checksum, 'workers': 1, 'computeChunkIterations': 262144}
        if mode in mailbox.INTEGER_ATOMIC_CASES:
            return {'rounds': 32, 'checksum': checksum, 'workers': int(mode != 'atomic-integer-widths'),
                    'sharedObject': {'atomic-integer-widths': 'C11 integer and Boolean operations',
                                     'atomic-flag-handoff': 'C11 atomic_flag',
                                     'atomic-wide-cas': 'C11 atomic_ullong',
                                     'atomic-bit-handoff': 'C11 atomic_uchar'}[mode]}
        if mode in mailbox.ATOMIC_CASES:
            return {'rounds': 32, 'checksum': checksum, 'sharedObject': 'C11 atomic int and unsigned int',
                    'workers': 0 if mode == 'atomic-solo' else 1}
        if mode in mailbox.POLL_CASES:
            return {'rounds': 32, 'checksum': checksum, 'logicalWorkers': 1, 'initialProbe': 'busy'}
        return {'rounds': 16, 'checksum': checksum, 'logicalWorkers': int(mode != 'scheduling-solo')}
    if type(mode) is not str or mode not in (*MODES, SELECT_MODE, *CLOCK_SLEEPS, *READY_JOINS, *SEMAPHORES, *RWLOCKS) or type(value) is not str or len(value) > 160:
        raise ValueError('c-timed-observation-mode')
    if mode in READY_JOINS:
        limit = original.LIMITS['waits']
        if value != f'{mode}:{limit}:{limit}:0:1':
            raise ValueError('c-completed-join-original-owners')
        return {'pendingWaits': limit, 'joinedWaits': limit, 'releasedWaits': 0, 'tlsDestructors': 1,
            'sourceAssertions': 'pending join refused with intact result; completed join returned 42; duplicate join refused with intact result and errno'}
    prefix = 'timed:' + mode + ':'
    if not value.startswith(prefix):
        raise ValueError('c-timed-observation-mode')
    parts = value[len(prefix):].split(':')
    if len(parts) != 4 or any(not p.isascii() or not p.isdigit() or len(p) > 20
            or str(int(p)) != p for p in parts):
        raise ValueError('c-timed-observation-shape')
    timers, waits, parked, memory = map(int, parts)
    minimum = 2 if 'broadcast' in mode else 1
    if mode == SELECT_MODE and timers != 1:
        raise ValueError('c-timed-select-exact-timer')
    if not (minimum <= timers <= original.LIMITS['timers'] and 2 <= waits <= original.LIMITS['waits']
            and 2 <= parked <= 3 and 0 < memory <= 32 * 1024 * 1024):
        raise ValueError('c-timed-real-owner-witness')
    if mode in CLOCK_SLEEPS:
        if timers != 1 or parked != 2:
            raise ValueError('c-clock-sleep-original-owners')
        return {'clock': 'CLOCK_MONOTONIC', 'absolute': mode == CLOCK_SLEEPS[1],
                'timers': timers, 'waits': waits, 'parkedTasks': parked, 'nativeMemoryBytes': memory,
                'siblingRanBeforeReturn': True}
    if mode in RWLOCKS:
        concurrent = mode == 'timed-rwlock-shared-handoff'
        two_waiters = concurrent or mode == 'timed-rwlock-expiry-before-writer'
        if timers != (2 if two_waiters else 1) or parked != (3 if two_waiters else 2):
            raise ValueError('c-timed-rwlock-original-owners')
        return {'timers': timers, 'waits': waits, 'parkedTasks': parked, 'nativeMemoryBytes': memory,
                'overlappingReaders': 2 if concurrent else 0, 'lockDestroyedAfterJoin': True}
    if mode in SEMAPHORES:
        if timers != 1:
            raise ValueError('c-timed-semaphore-exact-timer')
        return {'timers': timers, 'waits': waits, 'parkedTasks': parked, 'nativeMemoryBytes': memory,
                'semaphoreOutcome': 'posted' if mode == SEMAPHORES[0] else 'expired',
                'permitCountAfterJoin': 0, 'waitForPollPendingClaimed': False}
    assertions = ('descriptor-free select: exactly one live timer and original Waits while the selecting child is in phase 1; sibling sets phase 2 before select returns; monotonic deadline passed'
        if mode == SELECT_MODE else
        'two ordinary children with TLS/errno/destructors; real timer and sibling progress; original mutex ownership/reacquisition; lazy zero/invalid sleep')
    return {'timers': timers, 'waits': waits, 'parkedTasks': parked, 'nativeMemoryBytes': memory,
        'sourceAssertions': assertions, 'waitForPollPendingClaimed': False}
