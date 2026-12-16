"""Normal source capture and stock controls for a mutex-synchronized CPU workload."""
from pathlib import Path
import secrets
import subprocess
import tempfile

from tools import c_dependency_authoring as authoring
from tools.build_snapshot import digest
from tools.phase2_operator_process import require

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tools/fixtures/c-mutex-mailbox'
POLL_CASES = ('poll-pthread', 'poll-c11', 'poll-read-lock', 'poll-write-lock', 'poll-semaphore',
              'poll-spin', 'block-spin')
INTEGER_ATOMIC_CASES = ('atomic-integer-widths', 'atomic-flag-handoff', 'atomic-wide-cas', 'atomic-bit-handoff')
CHECKPOINT_CASES = ('compiled-cpu-rendezvous', 'compiled-callback-rendezvous')
PERIODIC_CASES = {'periodic-library-ticks': 18, 'periodic-library-stop': 1, 'periodic-library-rearm': 18}
ATOMIC_CASES = ('atomic-solo', 'atomic-publish', 'atomic-cas', *INTEGER_ATOMIC_CASES)
CASES = ('scheduling-solo', 'scheduling-pthread', 'scheduling-c11', *POLL_CASES, *ATOMIC_CASES)


def expected(mode):
    seeds = dict(zip(CASES, (11, 7, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71), strict=True))
    if mode in PERIODIC_CASES:
        return PERIODIC_CASES[mode]
    if mode in CHECKPOINT_CASES:
        value = 73 if mode == CHECKPOINT_CASES[0] else 79
        for _ in range(262144):
            value ^= (value << 13) & 0xffffffff
            value ^= value >> 17
            value ^= (value << 5) & 0xffffffff
        return value % 65521
    value = seeds[mode]
    for step in range(32):
        value = (3 * value + step + 1) % 65521
    return value


def install(project):
    with tempfile.TemporaryDirectory(prefix='outside-mutex-library-', dir=project.parent) as tmp:
        outside = Path(tmp)
        identifiers = {name: 'outside/' + secrets.token_hex(8) + '/1' for name in ('mailbox', 'session')}
        artifacts = []
        for name in identifiers:
            source = outside / name
            source.mkdir()
            sources = [name + '.c', 'polling.c', 'atomics.c', 'integer-handoff.c', 'compiled-progress.c', 'periodic.c'] if name == 'mailbox' else [name + '.c']
            for filename in [name + '.h', *sources]:
                (source / filename).write_bytes((FIXTURE / filename).read_bytes())
            metadata = {'cSources': sources, 'includeDirectories': ['.'], 'license': 'Elastic-2.0'}
            if name == 'session':
                metadata['defines'] = {'QUALIFY_MAILBOX_EXCHANGE': '1'}
            artifacts.append({'id': identifiers[name], 'role': 'application', 'format': 'directory',
                'mount': 'dependencies/' + name, 'source': {'path': str(source)}, 'metadata': metadata,
                'dependencies': [identifiers['mailbox']] if name == 'session' else []})
        authoring.edit(project, 'add', artifacts, [])
        candidate = outside / 'candidate.json'
        authoring.resolve(project, candidate)
        reviewed = authoring.review(project, candidate, digest(candidate.read_bytes()))
        require(reviewed['status'] == 'reviewed', 'c-mutex-mailbox-normal-reviewed-source')
    require(not outside.exists(), 'c-mutex-mailbox-original-sources-withdrawn')


def reference(output):
    binary = output / 'stock-mutex-mailbox'
    subprocess.run(['cc', '-std=c11', '-O2', '-pthread', '-Wall', '-Wextra', '-Werror',
                    *[str(FIXTURE / name) for name in ('reference.c', 'session.c', 'mailbox.c', 'polling.c', 'atomics.c', 'integer-handoff.c', 'compiled-progress.c', 'periodic.c')],
                    '-o', str(binary)], check=True, timeout=30)
    actual = subprocess.check_output([binary], text=True, timeout=12).splitlines()
    cases = (*CASES, *CHECKPOINT_CASES, *PERIODIC_CASES)
    require(actual == [str(expected(mode)) for mode in cases], 'c-mutex-mailbox-stock-result')
    return dict(zip(cases, map(int, actual), strict=True))
