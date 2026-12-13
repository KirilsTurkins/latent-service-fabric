"""Author and relocate a local Rust graph using installed tools on Linux and WSL."""
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import time

if __package__:
    from . import dev_packaged_rust_graph as graph
    from .dev_packaged_guest import guest_argv
    from .dev_packaged_process import Command, MAX_COMMANDS, digest, require
else:
    import dev_packaged_rust_graph as graph
    from dev_packaged_guest import guest_argv
    from dev_packaged_process import Command, MAX_COMMANDS, digest, require


def author(api, tools, *arguments):
    require(len(api.report['commands']) < MAX_COMMANDS - 24 and time.monotonic() < api.deadline,
            'packaged-authoring-schedule-limit')
    child = Command([tools / 'sdk/bin/python', '-I', '-B', tools / 'recipe/tools/rust_capsule.py', *arguments],
                    api.root, api.env)
    try:
        require(child.finish(300) == 0, 'installed-rust-authoring-failed-' + arguments[0])
    finally:
        try:
            child.abort_controller()
        finally:
            api.report['commands'].append({**child.receipt(), 'purpose': 'offline-rust-' + arguments[0]})


def prepare(api, project, selected):
    require(selected['publisherAuthenticated'] is True, 'installed-rust-publisher-required')
    copied, record = author_and_transfer(api, project, Path(selected['directory']))
    stale = record['lock'][:-1] + ('1' if record['lock'][-1] == '0' else '0')
    destination = api.root / 'unreviewed-copy'
    refused = api.call('dependencies', '--project', copied, '--expect-lock', stale, '--copy-to', destination,
                       rejection={'dependency-lock-identity-mismatch'}, timeout=300)
    require(not destination.exists() and not destination.is_symlink(), 'stale-review-created-output')
    return {**record, 'wrongLock': refused['code'], 'publisherAuthenticated': True,
            'build': 'not-run-in-disconnected-container'}


def edit_greeting(project):
    source = project / 'app/src/lib.rs'
    raw = source.read_bytes()
    marker = b'format!("Hello, {name}!")'
    require(raw.count(marker) == 1, 'packaged-rust-greeting-source')
    source.write_bytes(raw.replace(marker, b'phrase::greeting(name)'))
    for ordinal in (0, 1):
        expected = project / f'tests/{ordinal}-expected.json'
        original_reply = expected.read_bytes()
        require(original_reply.startswith(b'[{"ok":"Hello, '), 'packaged-rust-greeting-case')
        expected.write_bytes(original_reply.replace(b'Hello, ', b'From local crates, ', 1))


def author_and_transfer(api, project, tools):
    edit_greeting(project)
    sdk = project / 'app/sdk-lock.json'
    original = digest(sdk)
    graph.capture(project, api.root, lambda *args: author(api, tools, *args))
    require(digest(sdk) == original, 'offline-authoring-changed-sdk-lock')
    return transfer(api, project, original)


def transfer(api, project, original):
    lock = digest(project / 'latent.dependencies.lock.json')
    copied = api.root / 'Offline greeting ü'
    receipt = api.call('dependencies', '--project', project, '--expect-lock', lock, '--copy-to', copied, timeout=300)
    project.rename(api.root / 'retained-author-project')
    offline = api.call('dependencies', '--project', copied, '--expect-lock', lock, timeout=300)
    require(offline['copied'] is False and receipt == {**offline, 'copied': True, 'trustRequired': True}
            and offline['artifactCount'] >= 2 and digest(copied / 'app/sdk-lock.json') == original,
            'packaged-rust-offline-copy-changed')
    return copied, {'lock': lock, 'snapshot': offline['snapshot'], 'recipe': offline['recipeIdentity'],
                    'objects': offline['capture']['objectsIdentity'], 'bytes': offline['capture']['objectBytes'],
                    'artifacts': offline['artifactCount'], 'platformLock': original}


def restore_edits(project, files):
    require(isinstance(files, dict) and len(files) <= 256 and set(graph.EDITS) < files.keys(), 'missing-cargo-edits')
    edits = {}
    for name, encoded in files.items():
        raw = base64.b64decode(encoded, validate=True)
        if name not in graph.EDITS:
            match = re.fullmatch(r'dependency-inputs/objects/([a-f0-9]{2})/([a-f0-9]{62})', name)
            require(match and hashlib.sha256(raw).hexdigest() == ''.join(match.groups()), 'unexpected-cargo-object')
        edits[name] = raw
    require(sum(map(len, edits.values())) <= 2 * 1024**2, 'packaged-cargo-edits-limit')
    for name, raw in edits.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)


def stage_wsl(api, item):
    # Take the installed template before the guide's watch edits. Author against
    # the corresponding guest snapshot so no Windows compiler or shared drive
    # is needed. The guest removes both path crates before the frontend copy.
    require(item['workspace'] == 'test-packaged-rust-newcomer' and item['tools']['publisherAuthenticated'] is True
            and item['profile']['admission'] == 'trusted-local', 'installed-wsl-rust-application-required')
    require(len(api.report['commands']) < MAX_COMMANDS - 24 and time.monotonic() < api.deadline,
            'packaged-authoring-schedule-limit')
    project = api.root / 'Outside author'
    source = Path(item['project'])
    project.mkdir()
    for name, expected in item['authoredSource'].items():
        if name == 'app/.env':
            continue
        target = project / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, target)
        require(digest(target) == expected, 'installed-template-changed')
    script = Path(graph.__file__).read_text(encoding='utf-8')
    argv = guest_argv(api, item, ['/usr/local/bin/python3.13', '-I', '-B', '-c', script,
                                 item['build']['source'], item['tools']['directory']])
    child = Command(argv, api.root, api.env, input_bytes=(project / 'latent.project.json').read_bytes())
    try:
        require(child.finish(1200) == 0, 'installed-wsl-cargo-authoring-failed')
        restore_edits(project, json.loads(child.raw()))
    finally:
        try:
            child.abort_controller()
        finally:
            api.report['commands'].append({**child.receipt(), 'purpose': 'author-outside-rust-project'})
    edit_greeting(project)
    return transfer(api, project, item['authoredSource']['app/sdk-lock.json'])


def run_wsl(api, item, project, record):
    if __package__:
        from .dev_packaged_newcomer import greeting
    else:
        from dev_packaged_newcomer import greeting
    name = item['workspace']
    report = item['outsideProject'] = {'passed': False, 'transfer': record}
    args = ('--workspace', name, '--project', project)
    api.call('build', *args, rejection={'workspace-recipe-trust-required'})
    trust = api.call('trust', *args)
    require(trust['trustedRecipe'] == record['recipe'] != item['build']['recipe'], 'outside-project-trust-drift')
    built = report['build'] = api.call('build', *args, timeout=1200)
    require(built['source'] == record['snapshot'] and built['recipe'] == record['recipe'],
            'outside-project-build-drift')
    api.start(name)
    selected = report['deployment'] = api.call('deploy', '--workspace', name, timeout=180)
    require(selected['componentDigest'] == built['artifacts']['component']
            and selected['componentDigest'] != item['build']['artifacts']['component'],
            'outside-project-deployment-drift')
    tests = report['tests'] = api.call('test', '--workspace', name, '--environment', 'node', timeout=330)
    require(tests['passed'] is True and len(tests['results']) == 3
            and all(case['status'] == 'passed' for case in tests['results'])
            and {case['category'] for case in tests['results']} == {'success', 'declared-error'},
            'outside-project-node-cases')
    greeting(api, {'workspace': name, 'project': str(project)}, 'From local crates, Ada!', selected)
    report['greeting'] = 'From local crates, Ada!'
    report['shutdown'] = api.down(name)
    report['passed'] = True
