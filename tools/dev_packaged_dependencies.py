"""Author and relocate a local Rust graph on the disconnected Linux installation."""
from pathlib import Path
import time

if __package__:
    from .dev_packaged_process import Command, MAX_COMMANDS, digest, require
else:
    from dev_packaged_process import Command, MAX_COMMANDS, digest, require


def outside_graph(root):
    root.mkdir(mode=0o700)
    for name, dependencies, source in (
            ('words', '', 'pub const PREFIX: &str = include_str!("word.txt");'),
            ('phrase', '[dependencies]\nwords={path="../words",version="=0.1.0"}\n',
             'pub fn greeting(name: &str) -> String { format!("{}, {name}!", words::PREFIX) }')):
        directory = root / name
        (directory / 'src').mkdir(mode=0o700, parents=True)
        (directory / 'Cargo.toml').write_text(
            f'[package]\nname="{name}"\nversion="0.1.0"\nedition="2021"\n' + dependencies, encoding='utf-8')
        (directory / 'src/lib.rs').write_text(source, encoding='utf-8')
    (root / 'words/src/word.txt').write_bytes(b'From local crates')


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


def author_and_transfer(api, project, tools):
    graph = api.root / 'local-libraries'
    outside_graph(graph)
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
    sdk = project / 'app/sdk-lock.json'
    original = digest(sdk)
    author(api, tools, 'add', project, 'phrase', '--version', '0.1.0', '--path', graph / 'phrase', '--offline-sdk')
    author(api, tools, 'lock', project, '--offline-sdk')
    candidate = api.root / 'offline-candidate.json'
    author(api, tools, 'resolve', project, '--candidate', candidate, '--offline-sdk')
    author(api, tools, 'review-lock', project, '--candidate', candidate, '--expect', digest(candidate))
    require(digest(sdk) == original, 'offline-authoring-changed-sdk-lock')
    graph.rename(api.root / 'retained-local-libraries')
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
