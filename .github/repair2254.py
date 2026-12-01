"""Isolated, auditable dependency rebuild for the PR 2254 action forks."""
from __future__ import annotations
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile

ROOT = Path.cwd()
OUT = Path(os.environ['RUNNER_TEMP']) / 'repair2254'
OUT.mkdir(exist_ok=True)
BASE = os.environ['REPAIR_BASE']
DIAGNOSTIC = os.environ['GITHUB_SHA']
REPOSITORY = os.environ['GITHUB_REPOSITORY']


def run(*args):
    print('+', ' '.join(args), flush=True)
    subprocess.run(args, check=True)


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def identity(raw):
    return {'bytes': len(raw), 'sha256': sha(raw),
            'gitBlob': hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()}


def integrity(raw):
    return 'sha512-' + base64.b64encode(hashlib.sha512(raw).digest()).decode()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def unpack(path):
    files = {}
    with tarfile.open(path) as archive:
        for item in archive:
            if item.isdir():
                continue
            assert item.isfile() and item.name.startswith('package/') and '..' not in Path(item.name).parts
            files[item.name] = (archive.extractfile(item).read(), 0o755 if item.mode & 0o111 else 0o644)
    return files


def pack(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w', format=tarfile.USTAR_FORMAT) as archive:
        for name, (raw, mode) in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(raw), mode
            info.mtime = info.uid = info.gid = 0
            archive.addfile(info, io.BytesIO(raw))
    return stream.getvalue()


def glob_ignore_repair():
    folder = ROOT / '.lsf-source'
    old = 'glob-13.0.6-lsf-abort-bounds-v1'
    new = 'glob-13.0.6-lsf-abort-ignore-bounds-v2'
    repair_path = folder / (old + '.repair.json')
    repair = json.loads(repair_path.read_text())
    original = unpack(folder / 'glob-13.0.6.original.tgz')
    repair['profile'] = new
    for mode in ('commonjs', 'esm'):
        path = f'dist/{mode}/ignore.js'
        before = original['package/' + path][0]
        edits = [
            {'before': 'platform = defaultPlatform, })', 'after': 'platform = defaultPlatform, braceExpandMax = 10_000, })', 'count': 1},
            {'before': 'this.mmopts = {\n            dot: true,', 'after': 'this.mmopts = {\n            braceExpandMax,\n            dot: true,', 'count': 1},
        ]
        after = before.decode()
        for edit in edits:
            assert after.count(edit['before']) == edit['count']
            after = after.replace(edit['before'], edit['after'])
        repair['files'].append({'path': path, 'beforeSha256': sha(before), 'afterSha256': sha(after.encode()), 'edits': edits})
        row = next(row for row in repair['files'] if row['path'] == f'dist/{mode}/index.min.js')
        constructor = 'platform:h=kr})' if mode == 'commonjs' else 'platform:o=_i})'
        row['edits'].extend([
            {'before': constructor, 'after': constructor.replace('})', ',braceExpandMax:lsfIgnoreMax=1e4})'), 'count': 1},
            {'before': 'this.mmopts={dot:!0,', 'after': 'this.mmopts={braceExpandMax:lsfIgnoreMax,dot:!0,', 'count': 1},
        ])
        text = original['package/' + row['path']][0].decode()
        for edit in row['edits']:
            assert text.count(edit['before']) == edit['count']
            text = text.replace(edit['before'], edit['after'])
        row['afterSha256'] = sha(text.encode())
    fixed = original.copy()
    for row in repair['files']:
        raw, mode = original['package/' + row['path']]
        assert sha(raw) == row['beforeSha256']
        text = raw.decode()
        for edit in row['edits']:
            assert text.count(edit['before']) == edit['count']
            text = text.replace(edit['before'], edit['after'])
        assert sha(text.encode()) == row['afterSha256']
        fixed['package/' + row['path']] = text.encode(), mode
    for path in [ROOT / 'package.json', *folder.rglob('*')]:
        if path.is_file() and path.suffix in {'.json', '.mjs', '.cjs', '.js', '.md'}:
            path.write_text(path.read_text().replace(old, new))
    write_json(folder / (new + '.repair.json'), repair)
    (folder / (new + '.tar')).write_bytes(pack(fixed))
    repair_path.unlink()
    (folder / (old + '.tar')).unlink()
    manifest_path = folder / 'attest-source-files.json'
    manifest = json.loads(manifest_path.read_text())
    pkg = next(row for row in manifest['packages'] if row['name'] == 'glob' and row['version'] == '13.0.6')
    pkg['archiveSha256'] = sha((folder / pkg['archive']).read_bytes())
    pkg['archiveIntegrity'] = integrity((folder / pkg['archive']).read_bytes())
    pkg['repairSha256'] = sha((folder / pkg['repair']).read_bytes())
    pkg['files'] = {name.removeprefix('package/'): sha(raw) for name, (raw, _) in fixed.items()}
    write_json(manifest_path, manifest)
    test_path = folder / 'attest-sources.test.mjs'
    with test_path.open('a') as f:
        f.write('''\n// GHSA-qxr8-q827-836c: exercise ordinary and bundled entrypoints.\ntest('glob ignore patterns honor default and explicit expansion limits', async () => {\n  const pkg = inventory.packages.find(row => row.name === 'glob' && row.version === '13.0.6')\n  for (const target of pkg.targets) for (const format of ['commonjs', 'esm']) for (const file of ['index.js', 'index.min.js']) {\n    const {Ignore} = await load(target, format, file)\n    const capped = new Ignore(['{a,b,c,d,e}'.repeat(6)], {platform: 'linux'})\n    assert.ok(capped.relative.length > 0 && capped.relative.length <= 10_000)\n    const custom = new Ignore(['{a,b,c,d,e}'.repeat(3)], {platform: 'linux', braceExpandMax: 10})\n    assert.ok(custom.relative.length > 0 && custom.relative.length <= 10)\n    const amplified = new Ignore([Array(7).fill('**/../a/b').join('/')], {platform: 'linux', braceExpandMax: 64})\n    assert.ok(amplified.relative.length > 0 && amplified.relative.length <= 64)\n    const ordinary = new Ignore(['*.txt'], {platform: 'linux'})\n    assert.equal(ordinary.ignored({relative: () => 'file.txt', fullpath: () => '/file.txt'}), true)\n    assert.equal(ordinary.ignored({relative: () => 'file.js', fullpath: () => '/file.js'}), false)\n  }\n})\n''')


old_files = {path: path.read_bytes() for path in [ROOT/'package.json', ROOT/'package-lock.json', *(ROOT/'.lsf-source').glob('*.json')] if path.exists()}
if REPOSITORY.endswith('/lsf-attest'):
    glob_ignore_repair()
owner_path = ROOT / 'package.json'
owner = json.loads(owner_path.read_text())
overrides = owner.setdefault('overrides', {})
overrides['cross-spawn@7'] = '7.1.0'
for key in list(overrides):
    if key in {'glob', 'glob@10', 'glob@13', 'glob@14'} and overrides[key] == '14.0.2':
        overrides[key] = '14.0.6'
write_json(owner_path, owner)
run('npm', 'install', '--package-lock-only', '--ignore-scripts', '--no-audit', '--no-fund')
lock = json.loads((ROOT/'package-lock.json').read_text())
cross = [row for path, row in lock['packages'].items() if path.endswith('node_modules/cross-spawn')]
assert cross and all(row['version'] == '7.1.0' for row in cross)
assert not any(row.get('version') in {'14.0.2', '14.0.3', '14.0.4', '14.0.5'} for path, row in lock['packages'].items() if path.endswith('node_modules/glob'))
# Refresh exact control preimages, never remove their validation.
replacements = {sha(raw): sha(path.read_bytes()) for path, raw in old_files.items() if path.exists() and path.read_bytes() != raw}
for path in (ROOT/'.lsf-source').rglob('*'):
    if path.is_file() and path.suffix in {'.mjs', '.cjs', '.js', '.json', '.md'}:
        text = path.read_text()
        for before, after in replacements.items():
            text = text.replace(before, after)
        path.write_text(text)
run('git', 'config', 'user.name', 'LSF dependency repair')
run('git', 'config', 'user.email', '41898282+github-actions[bot]@users.noreply.github.com')
run('git', 'read-tree', BASE)
run('git', 'add', 'package.json', 'package-lock.json')
if (ROOT/'.lsf-source').exists():
    run('git', 'add', '-A', '.lsf-source')
source_tree = git('write-tree')
source_commit = git('commit-tree', source_tree, '-p', BASE, '-m', 'Repair cross-spawn and glob advisory dependencies')
run('git', 'checkout', '--detach', source_commit)
os.environ['GITHUB_SHA'] = source_commit
run('npm', 'ci', '--ignore-scripts', '--no-audit', '--no-fund')
name = REPOSITORY.split('/')[-1]
# Execute the actual action's maintained source guards, tests and build commands.
if name == 'lsf-deploy-pages':
    run('node', '.lsf-source/apply-verified-sources.cjs')
if 'test:security-source' in owner.get('scripts', {}):
    run('npm', 'run', 'test:security-source')
if name == 'lsf-checkout':
    run('node', '.lsf-source/verify-installed-deepmerge.mjs')
if 'test' in owner.get('scripts', {}):
    run('npm', 'test', '--', '--runInBand')
commands = {'lsf-attest': ['package'], 'lsf-deploy-pages': ['prepare'],
            'lsf-bytecodealliance-actions': ['build', 'package'],
            'lsf-upload-artifact': ['build', 'release'],
            'lsf-download-artifact': ['build', 'release']}.get(name, ['build'])
for command in commands:
    run('npm', 'run', command)
run('node', '-e', "const assert=require('node:assert/strict');const spawn=require('cross-spawn');assert.equal(require('cross-spawn/package.json').version,'7.1.0');const a=['a b','a&b','%PATH%','a\\\"b'];const r=spawn.sync(process.execPath,['-e','process.stdout.write(JSON.stringify(process.argv.slice(1)))',...a],{encoding:'utf8'});assert.equal(r.status,0);assert.deepEqual(JSON.parse(r.stdout),a)")
run('git', 'add', '-f', 'dist')
changes = git('diff', '--name-only', source_commit).splitlines()
assert all(path.startswith('dist/') for path in changes), changes
published_tree = git('write-tree')
published = git('commit-tree', published_tree, '-p', source_commit, '-m', 'Rebuild action with repaired advisory dependencies')
files = {}
for path in git('ls-files').splitlines():
    p = Path(path)
    if path.startswith(('dist/', '.lsf-source/')) or path in {'package.json', 'package-lock.json', 'action.yml', 'restore/action.yml', 'save/action.yml', 'wasm-tools/setup/action.yml'}:
        files[path] = identity(p.read_bytes())
result = {'schema': 3, 'repository': REPOSITORY, 'base': BASE, 'diagnosticHead': DIAGNOSTIC,
          'sourceCommit': source_commit, 'sourceTree': source_tree, 'publishedRevision': published,
          'publishedTree': published_tree, 'run': int(os.environ['GITHUB_RUN_ID']),
          'toolchain': {'node': subprocess.check_output(['node','-p','process.versions.node'], text=True).strip(),
                        'npm': subprocess.check_output(['npm','--version'], text=True).strip()},
          'validation': {'sourceControlsPassed': True, 'unitTestsPassed': True, 'buildPassed': True, 'crossSpawnSmokePassed': True},
          'commands': commands, 'files': files,
          'scope': 'Exact action dependency/source rebuild; no signed SDK or release qualification.'}
write_json(OUT/'result.json', result)
(OUT/'published-sha').write_text(published + '\n')
print(json.dumps(result), flush=True)
