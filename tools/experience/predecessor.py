"""Replay beta.0 projects as inert data. No old compiler, launcher or local source checkout."""
from __future__ import annotations

import io
from pathlib import Path
import tempfile
import time
import urllib.request
import zipfile

from tools import compact_budget as budget
from tools.dev_workflow import beta0_templates, paths
from tools.dev_workflow.common import decode, digest, encode, require
from . import measure

WINDOW = 3 * 1024 * 1024


def fetch(role):
    """The central directory and all original templates fit in the suffix of each archive."""
    url = ('https://github.com/KirilsTurkins/latent-service-fabric/releases/download/0.1.0-beta.0/'
           f'dev-{role}-latent-dev-linux-x86_64-{role}-tools.zip')
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=30) as reply:
                size = int(reply.headers.get('Content-Length', 0))
            require(WINDOW < size < 1 << 30, 'unexpected beta fixture size')
            request = urllib.request.Request(url, headers={'Range': f'bytes={size-WINDOW}-{size-1}'})
            with urllib.request.urlopen(request, timeout=60) as reply:
                require(reply.status == 206 and reply.headers['Content-Range'] == f'bytes {size-WINDOW}-{size-1}/{size}',
                        'missing beta fixture range')
                raw = reply.read(WINDOW + 1)
            require(len(raw) == WINDOW, 'partial beta fixture')
            return raw
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def read_fixture(archive, language, template):
    prefix = f'templates/{language}/{template}/'

    def verified(name, sha, limit):
        member = archive.getinfo(prefix + paths.relative(name))
        require(0 <= member.header_offset < WINDOW and member.file_size <= limit, 'invalid beta fixture offset or size')
        with archive.open(member) as stream:
            raw = stream.read(limit + 1)
        require(len(raw) <= limit and digest(raw) == sha, f'{template}/{name}: beta fixture digest mismatch')
        return raw

    # Authenticate the root before reading any paths from it. Its snapshot
    # contains every size and checksum of the materialized beta.0 project.
    _, sha = beta0_templates.ROOTS[(language, template)]
    data = decode(verified('template.json', 'sha256:' + sha, 1024 * 1024), 1024 * 1024)
    require(beta0_templates.identify(data['project'], data['snapshot']) == template, 'wrong legacy snapshot')
    rows = data['snapshot']['files']
    require(len(rows) < 1024 and sum(row['size'] for row in rows) <= 8 * 1024 * 1024, 'beta fixture limit')
    source = {r['path']: verified(r['path'], r['sha256'], r['size']) for r in rows}
    ignore = b'.latent/\noutput/\n*.log\n'
    if language == 'typescript':
        ignore += b'/tsconfig.json\n/node_modules\n'
    source.update({'latent.project.json': encode(data['project']), 'snapshot.json': encode(data['snapshot']),
                   '.gitignore': ignore})
    expected = budget.BASELINE[language][budget.ORDER.index(template)]
    require((len(source), sum(map(len, source.values()))) == expected[:2], 'legacy footprint changed')
    return source


def unchanged(root, source):
    files = {path.relative_to(root).as_posix() for path in root.rglob('*') if path.is_file()}
    require(files == source.keys() and all(paths.read(root, name) == raw for name, raw in source.items()),
            'migration touched the original checkout')


def check(app, root, language, template, source):
    old = root / 'original'
    new = root / 'application'
    old.mkdir()
    for name, raw in source.items():
        dest = old / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
    if template == 'greeting':
        sdk = next(n for n in source if n.startswith('app/vendor/'))
        (old / sdk).write_bytes(source[sdk] + b'\n')
        app.call(old, 'migrate', '--to', str(new), '--apply', expect=2)
        require(not new.exists(), 'custom SDK silently replaced')
        unchanged(old, source | {sdk: source[sdk] + b'\n'})
        (old / sdk).write_bytes(source[sdk])
    change = ['migrate', '--to', str(new)]
    plan = app.call(old, *change)
    require(plan['preview'] and not new.exists(), 'migration preview wrote to the destination')
    converted = app.call(old, *change, '--apply')
    unchanged(old, source)
    count, size, cases = budget.BASELINE[language][budget.ORDER.index(template)]
    require(not converted['preview'] and converted['identity'] == plan['identity'] and
            converted['newTrustRequired'] and not converted['grantsCopied'] and not converted['stateChanged'] and
            (converted['previousFiles'], converted['previousBytes'], converted['requiredCases']) == (count, size, cases),
            'migration changed authority or dropped a case')
    history = measure.Project(new, cases=cases)
    actual = app.call(new, 'inspect')
    require(actual['identity'] == converted['identity'] and actual['service'] == converted['service'] and
            actual['contract'] == converted['contract'] and len(actual['cases']) == cases, 'different migrated project')
    history.capture('inspected')
    return history.report()


def run(app, folder, language):
    results = {}
    for tx in (False, True):
        raw = fetch(language + ('-transaction' if tx else ''))
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for name in budget.ORDER[:len(budget.BASELINE[language])]:
                if tx != (name in ('transactional-aggregate', 'order-draft')):
                    continue
                source = read_fixture(archive, language, name)
                with tempfile.TemporaryDirectory(dir=folder) as temp:
                    results[name] = check(app, Path(temp), language, name, source)
    return results
