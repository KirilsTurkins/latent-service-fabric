"""Build narrowly scoped dependency fixes on isolated action-fork branches."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import urllib.request

ROOT = Path.cwd()
OUT = Path(os.environ.get('RUNNER_TEMP', '/tmp')) / 'pr2254-action-result'
REPOSITORIES = {
    'lsf-checkout', 'lsf-bytecodealliance-actions', 'lsf-buf-setup-action',
    'lsf-cache', 'lsf-setup-node', 'lsf-setup-python', 'lsf-setup-java',
    'lsf-setup-go', 'lsf-setup-dotnet', 'lsf-upload-artifact',
    'lsf-download-artifact', 'lsf-deploy-pages', 'lsf-attest',
}
OLD_GLOB = 'glob-13.0.6-lsf-abort-bounds-v1'
NEW_GLOB = 'glob-13.0.6-lsf-abort-ignore-bounds-v2'


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def integrity(raw: bytes) -> str:
    return 'sha512-' + base64.b64encode(hashlib.sha512(raw).digest()).decode()


def dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def run(*command: str, timeout: int = 600) -> str:
    print('+ ' + ' '.join(command), flush=True)
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout)
    with (OUT / 'validation.log').open('a') as log:
        log.write('+ ' + ' '.join(command) + '\n' + result.stdout)
    print(result.stdout, flush=True)
    result.check_returncode()
    return result.stdout


def metadata(name: str, version: str) -> dict:
    with urllib.request.urlopen(f'https://registry.npmjs.org/{name}/{version}', timeout=30) as response:
        value = json.load(response)
    assert value['name'] == name and value['version'] == version
    assert value['dist']['tarball'] == f'https://registry.npmjs.org/{name}/-/{name}-{version}.tgz'
    with urllib.request.urlopen(value['dist']['tarball'], timeout=30) as response:
        raw = response.read(16 * 1024 * 1024 + 1)
    assert len(raw) <= 16 * 1024 * 1024 and integrity(raw) == value['dist']['integrity']
    return value


def patch_glob13() -> None:
    """Retain the earlier abort/bounds repairs and add the missing ignore cap."""
    directory = ROOT / '.lsf-source'
    original = directory / 'glob-13.0.6.original.tgz'
    if not original.exists():
        return
    repair_path = directory / (OLD_GLOB + '.repair.json')
    repair = json.loads(repair_path.read_bytes())
    assert repair['profile'] == OLD_GLOB
    with tarfile.open(original, 'r:gz') as archive:
        files = {item.name: (archive.extractfile(item).read(), 0o755 if item.mode & 0o111 else 0o644)
                 for item in archive if item.isfile()}
    assert integrity(original.read_bytes()) == repair['upstreamIntegrity']
    for row in repair['files']:
        if row['path'].endswith('/index.min.js'):
            row['edits'].append({'before': 'this.mmopts={dot:!0,',
                                 'after': 'this.mmopts={braceExpandMax:1e4,dot:!0,', 'count': 1})
    for module in ('commonjs', 'esm'):
        path = f'dist/{module}/ignore.js'
        repair['files'].append({'path': path, 'beforeSha256': sha(files['package/' + path][0]),
                               'afterSha256': '', 'edits': [{'before': 'this.mmopts = {\n            dot: true,',
                               'after': 'this.mmopts = {\n            braceExpandMax: 10_000,\n            dot: true,', 'count': 1}]})
    for row in repair['files']:
        key = 'package/' + row['path']
        raw, mode = files[key]
        assert sha(raw) == row['beforeSha256']
        text = raw.decode()
        for edit in row['edits']:
            assert text.count(edit['before']) == edit['count'], (row['path'], edit['before'])
            text = text.replace(edit['before'], edit['after'])
        fixed = text.encode()
        row['afterSha256'] = sha(fixed)
        files[key] = fixed, mode
    repair['profile'] = NEW_GLOB
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w', format=tarfile.USTAR_FORMAT) as archive:
        for name, (raw, mode) in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(raw), mode
            info.mtime = info.uid = info.gid = 0
            archive.addfile(info, io.BytesIO(raw))
    fixed_archive = output.getvalue()
    (directory / (NEW_GLOB + '.tar')).write_bytes(fixed_archive)
    dump(directory / (NEW_GLOB + '.repair.json'), repair)
    (directory / (OLD_GLOB + '.tar')).unlink()
    repair_path.unlink()
    for path in [ROOT / 'package.json', ROOT / 'package-lock.json', *directory.glob('*.json'), *directory.glob('*.md')]:
        text = path.read_text()
        if OLD_GLOB in text:
            path.write_text(text.replace(OLD_GLOB, NEW_GLOB))
    manifest_path = directory / 'attest-source-files.json'
    manifest = json.loads(manifest_path.read_bytes())
    selected = next(row for row in manifest['packages'] if row['name'] == 'glob' and row['version'] == '13.0.6')
    selected['archiveSha256'] = sha(fixed_archive)
    selected['archiveIntegrity'] = integrity(fixed_archive)
    selected['repairSha256'] = sha((directory / selected['repair']).read_bytes())
    selected['files'] = {name.removeprefix('package/'): sha(raw) for name, (raw, _) in files.items()}
    dump(manifest_path, manifest)
    lock_path = ROOT / 'package-lock.json'
    lock = json.loads(lock_path.read_bytes())
    for path, row in lock['packages'].items():
        if path.endswith('node_modules/glob') and row.get('version') == '13.0.6':
            assert row['resolved'] == 'file:.lsf-source/' + NEW_GLOB + '.tar'
            row['integrity'] = integrity(fixed_archive)
    dump(lock_path, lock)
    test_path = directory / 'attest-sources.test.mjs'
    with test_path.open('a') as test:
        test.write('''\n// GHSA-qxr8-q827-836c: cover every shipped matcher, not only the default export.
test('glob 13 ignore patterns use the same finite expansion ceiling', async () => {
  const pkg = inventory.packages.find(row => row.name === 'glob' && row.version === '13.0.6')
  for (const target of pkg.targets) for (const format of ['commonjs', 'esm']) for (const file of ['index.js', 'index.min.js']) {
    const glob = await load(target, format, file)
    const ignored = new glob.Ignore(['**/*.log'], {})
    assert.equal(ignored.mmopts.braceExpandMax, 10000, `${target} ${format} ${file}`)
    assert.equal(new glob.Ignore(['{0..10000}'], {}).relative.length, 10000)
    assert.equal(ignored.ignored({fullpath: () => '/tmp/ok.log', relative: () => 'ok.log'}), true)
    assert.equal(ignored.ignored({fullpath: () => '/tmp/ok.txt', relative: () => 'ok.txt'}), false)
  }
})
''')


def patch_dependencies() -> None:
    sources = ROOT / '.lsf-source'
    old_hashes = {path: sha(path.read_bytes()) for path in [ROOT / 'package.json', ROOT / 'package-lock.json']}
    if sources.is_dir():
        old_hashes.update({path: sha(path.read_bytes()) for path in sources.glob('*.json')})
    patch_glob13()
    owner_path, lock_path = ROOT / 'package.json', ROOT / 'package-lock.json'
    owner, lock = json.loads(owner_path.read_bytes()), json.loads(lock_path.read_bytes())
    has_glob14 = any(path.endswith('node_modules/glob') and row.get('version') == '14.0.2'
                     for path, row in lock['packages'].items())
    versions = {'cross-spawn': ('7.0.6', '7.1.0')}
    if has_glob14:
        versions.update({'glob': ('14.0.2', '14.0.6'), 'minimatch': ('11.0.4', '11.0.5')})
    pins = {name: metadata(name, new) for name, (_, new) in versions.items()}
    def overrides(value: dict) -> None:
        for name, selection in value.items():
            if isinstance(selection, dict):
                overrides(selection)
            elif isinstance(selection, str):
                package = name.split('@')[0]
                if package in versions and selection == versions[package][0]:
                    value[name] = versions[package][1]
    overrides(owner.get('overrides', {}))
    for field in ('dependencies', 'devDependencies', 'optionalDependencies'):
        for name, selection in owner.get(field, {}).items():
            if name in versions and selection == versions[name][0]:
                owner[field][name] = versions[name][1]
                lock['packages'][''][field][name] = versions[name][1]
    changed = []
    for path, row in lock['packages'].items():
        name = row.get('name') or path.rsplit('node_modules/', 1)[-1]
        if name not in versions or row.get('version') != versions[name][0]:
            continue
        selected = pins[name]
        if name == 'cross-spawn':
            assert row.get('dependencies', {}) == selected.get('dependencies', {})
        row.update(version=selected['version'], resolved=selected['dist']['tarball'], integrity=selected['dist']['integrity'])
        for field in ('dependencies', 'engines', 'license'):
            if field in selected:
                row[field] = selected[field]
        changed.append((path, versions[name][0], selected['version']))
    assert any(path.endswith('node_modules/cross-spawn') for path, _, _ in changed)
    dump(owner_path, owner)
    dump(lock_path, lock)
    replacements = {old: sha(path.read_bytes()) for path, old in old_hashes.items() if path.exists()}
    if sources.is_dir():
        for path in sources.iterdir():
            if path.suffix not in {'.js', '.cjs', '.mjs'}:
                continue
            text = path.read_text()
            for old, new in replacements.items():
                text = text.replace(old, new)
            path.write_text(text)
    dump(OUT / 'dependency-changes.json', changed)
    dump(OUT / 'registry-pins.json', {name: {key: pin[key] for key in ('name', 'version', 'dependencies', 'dist')}
                                      for name, pin in pins.items()})


CONTROL = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = process.cwd();
const lock = JSON.parse(fs.readFileSync('package-lock.json'));
let copies = 0;
for (const [location, row] of Object.entries(lock.packages)) {
  if (location.endsWith('node_modules/cross-spawn')) {
    assert.equal(row.version, '7.1.0');
    assert.equal(JSON.parse(fs.readFileSync(path.join(location, 'package.json'))).version, '7.1.0');
    const spawn = require(path.join(root, location));
    const result = spawn.sync(process.execPath, ['-e', 'process.stdout.write(process.argv[1])', 'literal & ! % " value'], {encoding: 'utf8'});
    assert.equal(result.status, 0);
    assert.equal(result.stdout, 'literal & ! % " value');
    copies++;
  }
  if (location.endsWith('node_modules/glob') && row.version.startsWith('14.')) {
    assert.equal(row.version, '14.0.6');
    const glob = require(path.join(root, location, 'dist/commonjs/index.js'));
    assert.equal(new glob.Ignore([], {}).mmopts.braceExpandMax, 10000);
    const payload = Array.from({length: 14}, (_, i) => `**/../x${i}/y${i}`).join('/');
    assert.throws(() => new glob.Ignore([payload], {}), RangeError);
  }
}
assert.ok(copies > 0);
console.log(JSON.stringify({kind: 'december-dependency-regression', crossSpawnCopies: copies, status: 'passed'}));
'''


def build() -> None:
    repository = os.environ['GITHUB_REPOSITORY']
    assert repository.startswith('KirilsTurkins/') and repository.split('/')[1] in REPOSITORIES
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'validation.log').write_text('')
    base = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    patch_dependencies()
    run('node', '--version')
    run('npm', '--version')
    run('npm', 'ci', '--ignore-scripts', '--no-audit', '--no-fund')
    name = repository.split('/')[1]
    scripts = json.loads((ROOT / 'package.json').read_bytes())['scripts']
    commands = {'lsf-deploy-pages': ['prepare'], 'lsf-attest': ['package'],
                'lsf-bytecodealliance-actions': ['build', 'package'],
                'lsf-upload-artifact': ['build', 'release'], 'lsf-download-artifact': ['build', 'release']}
    for guard in sorted((ROOT / '.lsf-source').glob('verify*.mjs')):
        run('node', str(guard))
    for command in commands.get(name, ['build']):
        run('npm', 'run', command)
    if 'test:security-source' in scripts:
        run('npm', 'run', 'test:security-source')
    if 'test' in scripts:
        run('npm', 'test', '--', '--runInBand', timeout=900)
    elif 'types-check' in scripts:
        run('npm', 'run', 'types-check')
    regression = ROOT / '.lsf-source/december-dependency-regressions.cjs'
    regression.parent.mkdir(exist_ok=True)
    regression.write_text(CONTROL)
    run('node', str(regression))
    for command in ('format-check', 'format:check'):
        if command in scripts:
            run('npm', 'run', command)
    if 'lint:check' in scripts:
        run('npm', 'run', 'lint:check')
    elif 'lint' in scripts:
        run('npm', 'run', 'lint')
    dump(OUT / 'build-result.json', {'repository': repository, 'base': base,
         'diagnosticHead': os.environ['GITHUB_SHA'], 'run': int(os.environ['GITHUB_RUN_ID']),
         'status': 'passed', 'recipeSha256': sha(Path(__file__).read_bytes()),
         'node': subprocess.check_output(['node', '-p', 'process.versions.node'], text=True).strip()})


def publish() -> None:
    result_path = OUT / 'build-result.json'
    result = json.loads(result_path.read_bytes())
    assert result['status'] == 'passed' and result['repository'] == os.environ['GITHUB_REPOSITORY']
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() == result['base']
    for path in subprocess.check_output(['git', 'diff', '--name-only'], text=True).splitlines():
        assert path in {'package.json', 'package-lock.json', 'README.md'} or path.startswith(('.lsf-source/', 'dist/')), path
    run('git', 'config', 'user.name', 'github-actions[bot]')
    run('git', 'config', 'user.email', '41898282+github-actions[bot]@users.noreply.github.com')
    for path in ('package.json', 'package-lock.json', '.lsf-source', 'dist'):
        if (ROOT / path).exists():
            run('git', 'add', '-A', '-f', '--', path)
    run('git', 'diff', '--cached', '--check')
    run('git', 'commit', '-m', 'Fix cross-spawn command escaping and glob ignore expansion bounds')
    result['publishedRevision'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    result['publishedTree'] = subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], text=True).strip()
    run('gh', 'auth', 'setup-git')
    run('git', 'push', 'origin', 'HEAD:refs/heads/work/pr-2254-security-fixed')
    dump(result_path, result)
    run('git', 'archive', '--format=tar.gz', '--output=' + str(OUT / 'source.tar.gz'), 'HEAD')
    diff = subprocess.check_output(['git', 'diff', '--stat', result['base'], 'HEAD'], text=True)
    (OUT / 'diff-stat.txt').write_text(diff)
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    {'build': build, 'publish': publish}[sys.argv[1]]()
