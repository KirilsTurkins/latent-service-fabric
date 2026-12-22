"""Independent observations of disposable, probe-owned clones and tool stores."""
from __future__ import annotations

from collections import Counter
import os
import platform
import re
import statistics
import subprocess
import time

from tools import compact_budget
from tools.dev_workflow import paths
from tools.dev_workflow.common import digest, require


def controlled():
    # Ignore system hooks, credential helpers, templates and the caller's repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='file',
               GIT_TERMINAL_PROMPT='0', GIT_AUTHOR_DATE='2001-01-01T00:00:00+00:00',
               GIT_COMMITTER_DATE='2001-01-01T00:00:00+00:00')
    return env


def git(root, *args):
    return subprocess.check_output(['git', '-c', 'core.autocrlf=false', '-c', 'gc.auto=0',
        '-c', 'user.name=LSF probe', '-c', 'user.email=probe@example.invalid', *args],
        cwd=root, env=controlled(), stderr=subprocess.PIPE, timeout=60)


def blobs(root):
    """Compare Git-visible paths against a separate, ignore-blind filesystem walk."""
    names = set(git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').decode().split('\0')) - {''}
    actual = {}
    pending = [root]
    while pending:
        parent = pending.pop()
        with paths.directory(parent):
            for file in parent.iterdir():
                if file == root / '.git':
                    continue
                name = paths.relative(file.relative_to(root).as_posix())
                require(not file.is_symlink() and not file.is_junction() and file.name != '.git', f'{name}: redirect')
                if file.is_dir():
                    require(file.name.casefold() not in compact_budget.FORBIDDEN, f'{name}: generated directory')
                    pending.append(file)
                else:
                    require(name in names, f'{name}: unexpected ignored file')
                    raw = paths.read(root, name)
                    require(b'PRIVATE KEY-----' not in raw and not raw.startswith(compact_budget.MAGIC),
                            f'{name}: secret or archive')
                    actual[name] = (len(raw), digest(raw))
    difference = names ^ actual.keys()
    if difference:
        raise ValueError(f'{min(difference)}: Git and filesystem disagree')
    return actual


def sizes(entries):
    return sum(size for size, _ in entries.values())


class Project:
    """Only creates history for a new generated fixture. Never accepts an existing repository."""

    def __init__(self, path, *, cases=None, starter=True, author=()):
        self.root = path.absolute()
        paths.absolute(self.root)
        require(not os.path.lexists(self.root / '.git'), 'an unversioned test fixture is required')
        require(not any((p / '.git').exists() for p in self.root.parents), 'test fixture must be outside the checkout')
        git(self.root, 'init', '-q', '--template=', '--initial-branch=main')
        self.cases, self.starter = cases, starter
        self.author = set(author)
        self.samples, self.history = {}, []
        self.original = blobs(self.root)
        require(self.author <= self.original.keys(), 'missing author-owned asset')
        self.commit('creation', set(self.original))

    def capture(self, stage, *, changed=(), clean=True):
        current = blobs(self.root)
        diff = {name for name in self.original.keys() | current.keys() if self.original.get(name) != current.get(name)}
        if diff != set(changed):
            raise ValueError(f'{stage}: unexpected change set {sorted(diff ^ set(changed))[:3]}')
        if clean:
            require(not git(self.root, 'status', '--porcelain=v1', '-z', '--untracked-files=all'),
                    f'{stage}: source control is dirty')
        if self.starter:
            row = compact_budget.checkout(self.root, node_cases=self.cases)
        else:
            row = {'files': len(current), 'bytes': sizes(current),
                   'json': sum(k.endswith('.json') for k in current), 'wit': sum(k.endswith('.wit') for k in current)}
        require((row['files'], row['bytes']) == (len(current), sizes(current)), f'{stage}: checkout mismatch')
        owned = sum(current[k][0] for k in self.author if k in current)
        row.update(authoredBytes=owned, otherBytes=row['bytes'] - owned)
        self.samples[stage] = row
        return row

    def commit(self, stage, paths_changed):
        actual = blobs(self.root)
        require(not self.history or paths_changed, f'{stage}: empty source change')
        self.capture(stage, changed=paths_changed if self.history else (), clean=False)
        git(self.root, 'add', '--all')
        delta = git(self.root, 'diff', '--cached', '--no-renames', '--name-only', '-z').decode().split('\0')
        require(set(delta) - {''} == set(paths_changed), f'{stage}: Git diff included an unrelated input')
        git(self.root, 'commit', '-q', '-m', stage)
        git(self.root, 'repack', '-a', '-d')
        self.original = actual
        record = self.capture(stage)
        if self.starter:
            require((record['stagedFiles'], record['stagedBytes']) == (record['files'], record['bytes']),
                    f'{stage}: staged and physical inputs differ')
        packed = sum(p.stat().st_size for p in (self.root / '.git/objects/pack').glob('*.pack'))
        require(packed > 0, 'history was not packed')
        self.history.append({'stage': stage, 'files': sorted(paths_changed), 'packedBytes': packed,
                             'growth': packed - (self.history[-1]['packedBytes'] if self.history else 0)})
        return record

    def clone(self, target):
        require(not os.path.lexists(target) and not target.is_relative_to(self.root), 'new clone path required')
        git(self.root, 'clone', '-q', '--no-local', '--no-hardlinks', str(self.root), str(target))
        require(blobs(target) == self.original, 'project changed across checkout')
        if self.starter:
            self.samples['clone'] = compact_budget.checkout(target, node_cases=self.cases)
        return target

    def report(self):
        return {'samples': self.samples, 'history': self.history}


def storage(state):
    """Report apparent bytes and allocated blocks once per distinct file."""
    seen, groups = set(), Counter()
    physical = 0
    if state.exists():
        pending = [state]
        while pending:
            directory = pending.pop()
            for item in directory.iterdir():
                if item.is_symlink() or item.is_junction():
                    continue
                if item.is_dir():
                    pending.append(item)
                    continue
                if not item.is_file():
                    continue
                info = item.stat()
                key = (info.st_dev, info.st_ino)
                if key in seen:
                    continue
                seen.add(key)
                first = item.relative_to(state).parts[0]
                role = ('distributions' if first.startswith('distribution-') else
                        'shared' if first == 'bundles' else 'host' if first.startswith('host-') else
                        'applications' if first.startswith('app-') else 'libraries' if first.startswith('graph-') else
                        'partial' if first.startswith(('.stage-', '.part-', 'pending-assets')) else 'other')
                groups[role] += info.st_size
                if hasattr(info, 'st_blocks'):
                    physical += info.st_blocks * 512
    return {'uniqueFiles': len(seen), 'bytes': sum(groups.values()), 'categories': dict(groups),
            'allocatedBytes': physical if os.name == 'posix' else None}


def guest_storage(root, bundle):
    """Count only the Linux helper's protected copies of this immutable SDK."""
    require(re.fullmatch('sha256:[0-9a-f]{64}', bundle), 'invalid shared SDK identifier')
    selected = bundle[7:]
    copies = []
    for path in root.glob('test-*/tools/' + selected + '/payload'):
        require(path.resolve() == path and path.is_dir(), 'unexpected SDK storage entry')
        copies.append(storage(path))
    require(len(copies) == 1, 'expected one verified SDK per Linux backend, got ' + str(len(copies)))
    require(not any((root / 'r').glob('test-*/tools/*/payload')), 'a local revision retained another SDK')
    return {'copies': 1, **copies[0]}


def unchanged_shared(first, second, *, downloaded):
    for group in ('shared', 'distributions'):
        require(first['categories'].get(group, 0) > 0 and
                first['categories'][group] == second['categories'].get(group), 'duplicate or missing ' + group)
    require(downloaded == 0, 'compatible project downloaded an additional product')


def events(raw):
    """Read bounded numeric counters without retaining process output or prompts."""
    totals = Counter()
    phases = Counter()
    for name, duration, amount, reused in re.findall(rb'lsf\.timing ([a-z-]+) (\d+) (\d+) (\d+)', raw):
        phases[name.decode()] += int(duration)
        totals['downloadBytes'] += int(amount)
        totals['reusedBytes'] += int(reused)
    scratch = [int(size) for size in re.findall(rb'lsf\.snapshot (\d+)', raw)]
    result = {'stagesMillis': dict(phases), 'downloadBytes': totals['downloadBytes'], 'reusedBytes': totals['reusedBytes'],
              'temporarySnapshots': len(scratch), 'largestSnapshotBytes': max(scratch, default=0)}
    work = {}
    for name, items, size in re.findall(
            rb'(?m)^lsf\.work (framed-requests|standalone-requests|session-starts|snapshot-files|verified-files) '
            rb'([0-9]{1,12}) ([0-9]{1,16})\r?$', raw):
        row = work.setdefault(name.decode(), {'count': 0, 'bytes': 0})
        row['count'] += int(items)
        row['bytes'] += int(size)
    if work:
        result['controllerWork'] = work
    return result


def host():
    return {'system': platform.system(), 'kernel': platform.release(), 'machine': platform.machine(),
            'cpuCount': os.process_cpu_count(), 'python': platform.python_version(),
            'git': subprocess.check_output(['git', '--version'], env=controlled(), timeout=10).decode().strip()}


def elapsed(started):
    return round((time.monotonic() - started) * 1000)


def distribution(samples):
    require(len(samples) >= 3 and all(type(v) is int and v > 0 for v in samples),
            'three or more real elapsed samples required')
    median = statistics.median(samples)
    deviation = statistics.median(abs(value - median) for value in samples)
    # Use a relative threshold with a noise floor for very fast cached calls.
    return {'count': len(samples), 'medianMillis': median, 'madMillis': deviation,
            'limitMillis': round(median + max(6 * deviation, median / 2, 250))}


def evaluate(baseline, new):
    require(baseline['host'] == new['host'] and baseline['workload'] == new['workload'],
            'different host or workload, measure a separate baseline')
    previous, current = distribution(baseline['samples']), distribution(new['samples'])
    require(current['medianMillis'] <= previous['limitMillis'], 'repeatable timing regression')
    return current
