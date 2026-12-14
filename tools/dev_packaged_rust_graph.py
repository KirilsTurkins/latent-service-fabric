"""Small, fixed Cargo fixture shared by the disconnected and WSL conductors."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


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


def checksum(path):
    with path.open('rb') as stream:
        return 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()


def capture(project, root, run):
    graph = root / 'local-libraries'
    outside_graph(graph)
    candidate = root / 'offline-candidate.json'
    run('add', project, 'phrase', '--version', '0.1.0', '--path', graph / 'phrase', '--offline-sdk')
    run('lock', project, '--offline-sdk')
    run('resolve', project, '--candidate', candidate, '--offline-sdk')
    run('review-lock', project, '--candidate', candidate, '--expect', checksum(candidate))
    graph.rename(root / 'retained-local-libraries')


# Only these Cargo edits and digest-addressed blobs cross back to Windows.
# The installed SDK, helper, project descriptor and guest state stay put.
EDITS = ('app/Cargo.toml', 'app/Cargo.lock', 'app/cargo-resolved.lock.json',
         'latent.dependencies.json', 'latent.dependencies.lock.json')
# This module also runs standalone under python -I in the installed guest.
# Mirror the captured closure and ordinary source budgets independently.
MAX_OBJECTS = 32768
MAX_OBJECT_BYTES = 512 * 1024**2
MAX_EDIT_BYTES = 64 * 1024**2
MAX_FILE = 64 * 1024**2
MAX_FILES = MAX_OBJECTS + len(EDITS)
# Stored ZIP entries have two copies of a bounded ASCII path, local and
# central headers and a data descriptor. Budget framing separately.
MAX_TRANSFER = MAX_OBJECT_BYTES + MAX_EDIT_BYTES + MAX_FILES * 512 + 22


def check_sizes(entries):
    edits = objects = count = 0
    for name, size in entries:
        if not 0 <= size <= MAX_FILE:
            raise ValueError('cargo-file-size-limit')
        if name in EDITS:
            edits += size
            if edits > MAX_EDIT_BYTES:
                raise ValueError('cargo-edit-size-limit')
        else:
            count += 1
            objects += size
            if count > MAX_OBJECTS or objects > MAX_OBJECT_BYTES:
                raise ValueError('cargo-object-limit')


def send(project, output):
    # Windows pipes can report position zero after a successful write.
    # Let ZipFile count the emitted bytes on both platforms.
    class Pipe:
        def write(self, data):
            return output.write(data)

        def flush(self):
            output.flush()

    files = [project / name for name in EDITS]
    for path in (project / 'dependency-inputs/objects').glob('*/*'):
        if len(files) >= MAX_FILES:
            raise ValueError('cargo-object-limit')
        files.append(path)
    check_sizes((path.relative_to(project).as_posix(), path.stat().st_size) for path in files)
    with zipfile.ZipFile(Pipe(), 'w', compression=zipfile.ZIP_STORED) as archive:
        for path in files:
            if not path.is_file() or path.is_symlink():
                raise ValueError('regular-cargo-output-required')
            archive.write(path, path.relative_to(project).as_posix())


def request():
    import pwd
    source = sys.argv[1]
    if os.getuid() == 0 or not re.fullmatch(r'sha256:[a-f0-9]{64}', source):
        raise ValueError('workspace-user-and-build-required')
    workspace = Path(pwd.getpwuid(os.getuid()).pw_dir) / '.lsf-dev/test-packaged-rust-newcomer'
    tools = json.loads((workspace / 'tool-selection.json').read_bytes())
    if tools['publisherAuthenticated'] is not True or tools['directory'] != sys.argv[2]:
        raise ValueError('installed-authoring-tools-required')
    payload = Path(tools['directory'])
    snapshot = workspace / 'snapshots' / source[7:]
    record = json.loads((snapshot / 'snapshot.json').read_bytes())
    if record['identity'] != source:
        raise ValueError('original-greeting-build-required')
    with tempfile.TemporaryDirectory(dir=workspace) as temp:
        root = Path(temp)
        project = root / 'author'
        for entry in record['files']:
            name = entry['path']
            if '..' in Path(name).parts or not (name.startswith(('app/', 'tests/')) or name == 'latent.project.json'):
                raise ValueError('unexpected-greeting-input')
            original = snapshot / name
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(original.read_bytes())
            if checksum(target) != entry['sha256']:
                raise ValueError('greeting-snapshot-changed')

        descriptor = sys.stdin.buffer.read(262145)
        if not 0 < len(descriptor) <= 262144:
            raise ValueError('bounded-greeting-descriptor-required')
        (project / 'latent.project.json').write_bytes(descriptor)

        def run(*args):
            subprocess.run([payload / 'sdk/bin/python', '-I', '-B', payload / 'recipe/tools/rust_capsule.py', *args],
                           cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True, timeout=300)

        capture(project, root, run)
        send(project, sys.stdout.buffer)


if __name__ == '__main__':
    request()
