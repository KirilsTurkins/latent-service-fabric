"""Apply the authenticated PR 2254 patch to its exact reviewed base."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import lzma
import os
from pathlib import Path, PurePosixPath
import subprocess
import urllib.request

EXPECTED = '3e744a98984b4cc477d9357085e73e0ef5b0ce4e98a4ee43526351be0b7c040e'


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def destination(root: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    assert not relative.is_absolute() and '..' not in relative.parts
    path = root / relative
    assert path.resolve().is_relative_to(root.resolve()) and not path.is_symlink()
    return path


def fetch(spec: str) -> bytes:
    assert spec.startswith('KirilsTurkins/lsf-') and len(spec.split('/')[2]) == 40
    with urllib.request.urlopen('https://raw.githubusercontent.com/' + spec, timeout=60) as response:
        raw = response.read(16 * 1024 * 1024 + 1)
    assert len(raw) <= 16 * 1024 * 1024
    return raw


def apply(root: Path, patch: dict, reader=fetch) -> dict:
    for name in patch['mechanical']:
        path = destination(root, name)
        text = path.read_bytes().decode()
        for before, after in patch['refs'].items():
            text = text.replace(before, after)
        path.write_bytes(text.encode())
    for row in patch['rows']:
        path = destination(root, row['path'])
        path.parent.mkdir(parents=True, exist_ok=True)
        if row.get('delete'):
            path.unlink()
            continue
        if 'fetch' in row:
            raw = reader(row['fetch'])
            assert digest(raw) == row['sha256'], row['path']
        elif 'json' in row:
            value = json.loads(path.read_bytes()) if path.exists() else {}
            original = copy.deepcopy(value)
            def resolve(item):
                if item == {'$original': True}:
                    return copy.deepcopy(original)
                if isinstance(item, dict):
                    return {key: resolve(child) for key, child in item.items()}
                if isinstance(item, list):
                    return [resolve(child) for child in item]
                return item
            for operation in row['json']:
                keys = operation[0]
                if not keys:
                    value = resolve(operation[1])
                    continue
                target = value
                for key in keys[:-1]:
                    target = target[key]
                if len(operation) == 1:
                    del target[keys[-1]]
                else:
                    target[keys[-1]] = resolve(operation[1])
            options = {'indent': 2} if row['pretty'] else {'separators': (',', ':')}
            raw = (json.dumps(value, ensure_ascii=False, **options) + '\n').encode()
        elif 'lines' in row:
            lines = (path.read_bytes() if path.exists() else b'').decode().splitlines(keepends=True)
            for first, last, text in reversed(row['lines']):
                assert 0 <= first <= last <= len(lines)
                lines[first:last] = [text]
            raw = ''.join(lines).encode()
        else:
            raise AssertionError(row['path'])
        path.write_bytes(raw)
    names = sorted(set(patch['mechanical']) | {row['path'] for row in patch['rows']})
    manifest = {name: digest(destination(root, name).read_bytes()) if destination(root, name).exists() else None for name in names}
    actual = digest(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode())
    assert actual == patch['expected'], (actual, patch['expected'])
    return manifest


def main() -> None:
    directory = Path(__file__).resolve().parent
    raw = lzma.decompress(base64.b64decode(''.join((directory / f'patch-{number}.b64').read_text() for number in range(7)), validate=True))
    assert digest(raw) == EXPECTED
    patch = json.loads(raw)
    root = Path.cwd()
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() == patch['base']
    assert not subprocess.check_output(['git', 'status', '--porcelain'], text=True).strip()
    manifest = apply(root, patch)
    output = Path(os.environ['RUNNER_TEMP']) / 'pr2254-main-result'
    output.mkdir(exist_ok=True)
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    subprocess.run(['git', 'diff', '--check'], check=True)
    subprocess.run(['git', 'add', '-A', '-f', '--', *manifest], check=True)
    subprocess.run(['git', 'diff', '--cached', '--check'], check=True)
    changed = set(subprocess.check_output(['git', 'diff', '--cached', '--name-only', '--no-renames'], text=True).splitlines())
    assert changed == set(manifest), (changed - set(manifest), set(manifest) - changed)
    print(f'Authenticated {len(manifest)} changed paths: {patch["expected"]}', flush=True)


if __name__ == '__main__':
    main()
