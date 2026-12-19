"""Measure an isolated starter checkout, independently of the generator."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).absolute().parents[1]))

from tools.dev_workflow import compact_model as model, paths
from tools.dev_workflow.common import DevError, encode, require

# Git-visible files, uncompressed bytes, required node cases. Published
# 0.1.0-beta.0, selection f87e92303dc9, measured before staging (issue 2512).
ORDER = ('greeting', 'shipping', 'word-count', 'order-draft', 'transactional-aggregate', 'task-delay')
BASELINE = {
    'c': ((88, 273799, 3), (88, 272882, 3), (88, 277282, 3), (92, 302115, 3), (91, 301388, 3)),
    'dotnet': ((201, 1120652, 5), (201, 1120527, 5), (201, 1124873, 5),
               (205, 1142138, 3), (204, 1139026, 3), (204, 1125963, 3)),
    'go': ((148, 319526, 5), (146, 317196, 5), (146, 321305, 5), (150, 337745, 3), (149, 335120, 3)),
    'java': ((454, 2721577, 5), (454, 2721451, 5), (454, 2725939, 5), (457, 2743000, 3), (457, 2740277, 3)),
    'rust': ((81, 188555, 3), (81, 188574, 3), (81, 192616, 3), (85, 211265, 3), (84, 207076, 3)),
    'typescript': ((95, 298106, 3), (95, 297970, 3), (95, 302331, 3), (99, 320314, 3), (98, 317298, 3)),
}
MAGIC = (b'PK\x03\x04', b'\x1f\x8b', b'\x00asm', b'\x7fELF', b'!<arch>', b'\xfd7zXZ',
         b'7z\xbc\xaf', b'\x28\xb5\x2f\xfd', b'version https://git-lfs.github.com/spec/')
FORBIDDEN = {'sdk', 'vendor', '.latent', 'node_modules', 'generated', 'target', 'dist', 'build', 'bin',
             'obj', 'deps', '.gitmodules', '.ssh', '.env', 'bindings', 'credentials', 'secrets'}


def measure(files: dict[str, bytes], *, node_cases=None) -> dict:
    require({model.MANIFEST, model.LOCK, model.CASES} <= files.keys(), 'missing project, lock or application tests')
    spec = model.Spec.load(files[model.MANIFEST])
    model.Pins.load(files[model.LOCK], spec)
    require(len(files[model.LOCK]) <= model.MAX_STARTER_LOCK, 'starter lock too large')
    require(any(name.startswith(spec.source + '/') for name in files), 'missing application sources')
    tests = model.parse(files[model.CASES], model.CASES).get('case')
    require(isinstance(tests, list) and tests, 'missing application tests')
    standard = spec.profile == 'standard'
    size = sum(map(len, files.values()))
    require(len(files) <= (8 if standard else 12), 'starter exceeds file budget')
    require(size <= (64 if standard else 96) * 1024, 'starter exceeds byte budget')
    aliases = set()
    for name, raw in files.items():
        key = paths.alias(paths.relative(name))
        parts = key.split('/')
        require(key not in aliases and not set(parts).intersection(FORBIDDEN) and not paths.excluded(name),
                f'{name}: forbidden project content or alias')
        aliases.add(key)
        require(not key.endswith(('.wit', '.wasm', '.jsonl', '.jar', '.zip', '.pem', '.key', '.tar', '.pyz'))
                and (not key.endswith('.json') or key in ('package.json', 'package-lock.json', 'tsconfig.json'))
                and (len(parts) == 1 or parts[-1] not in (model.MANIFEST, model.LOCK)),
                f'{name}: unexpected generated or sensitive file')
        require(not raw.startswith(MAGIC) and b'\x00' not in raw and b'PRIVATE KEY-----' not in raw
                and not re.search(rb'[A-Za-z0-9+/_-]{1024,}', raw), f'{name}: archive, pointer, secret or embedded blob')
        raw.decode('utf-8')
    template = 'blank' if spec.methods else spec.template
    pins = sum(len(re.findall(rb'(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])', raw)) for raw in files.values())
    result = {'language': spec.language, 'template': template, 'files': len(files), 'bytes': size,
              'machinePins': pins, 'archives': 0, 'lsfFiles': 2,
              'lockBytes': len(files[model.LOCK]), 'authoredCases': len(tests), 'nodeCases': node_cases,
              'json': sum(k.endswith('.json') for k in files), 'wit': 0, 'sdkCopies': 0}
    if template in ORDER:
        count, previous, cases = BASELINE[spec.language][ORDER.index(template)]
        automatic = 2 if cases == 5 else 0
        require(len(tests) >= cases - automatic and (node_cases is None or node_cases >= cases),
                'starter dropped required test coverage')
        require(not standard or len(files) * 10 <= count, 'less than 90 percent file reduction')
        require(size * 10 <= previous * 3, 'less than 70 percent byte reduction')
        result.update(betaFiles=count, betaBytes=previous)
    return result


def checkout(root: Path, *, node_cases=None) -> dict:
    """Only for a test-owned repository. Do not initialize, stage or modify it."""
    def git(*args):
        return subprocess.check_output(['git', '-c', 'core.fsmonitor=false', *args], cwd=root)

    require((root / '.git').is_dir() and not git('rev-parse', '--show-prefix').strip(), 'need a fresh Git root')
    listed = set(git('ls-files', '-z', '--cached', '--others', '--exclude-standard').decode().split('\0')) - {''}
    files = {}
    pending = [root]
    while pending:
        current = pending.pop()
        with paths.directory(current):
            for path in current.iterdir():
                if path == root / '.git':
                    continue
                name = paths.relative(path.relative_to(root).as_posix())
                require(path.name != '.git' and not path.is_symlink() and not path.is_junction(),
                        f'{name}: nested repository or filesystem redirect')
                if path.is_dir():
                    require(path.name.casefold() not in FORBIDDEN, f'{name}: generated or private tree')
                    pending.append(path)
                else:
                    require(name in listed, f'{name}: hidden file')
                    files[name] = paths.read(root, name, 96 * 1024)
    require(files.keys() == listed, 'missing file or submodule')
    result = measure(files, node_cases=node_cases)
    objects = []
    for row in git('ls-files', '-s', '-z').split(b'\0'):
        if row:
            mode, obj, stage = row.partition(b'\t')[0].split()
            require(mode in (b'100644', b'100755') and stage == b'0', 'submodule, link or conflict')
            objects.append(obj)
    staged = 0
    if objects:
        sizes = subprocess.check_output(['git', '-c', 'core.fsmonitor=false', 'cat-file', '--batch-check=%(objectsize)'],
                                        input=b'\n'.join(objects) + b'\n', cwd=root).splitlines()
        require(len(sizes) == len(objects), 'missing staged blob')
        staged = sum(map(int, sizes))
    packs = (root / '.git/objects/pack').glob('*.pack')
    return dict(result, stagedFiles=len(objects), stagedBytes=staged, packedHistoryBytes=sum(p.stat().st_size for p in packs))


def main(argv=None):
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument('checkout', type=Path)
    try:
        result = checkout(command.parse_args(argv).checkout.absolute())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.stdout.buffer.write(encode({'passed': False, 'error': error.code if isinstance(error, DevError)
                                       else 'invalid isolated starter checkout'}))
        return 1
    sys.stdout.buffer.write(encode({'passed': True, **result}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
