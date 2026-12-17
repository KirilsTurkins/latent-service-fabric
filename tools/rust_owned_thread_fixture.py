"""Ordinary default ThreadPools in a normal captured Rust application.

This is source for a compiler diagnostic first. No source/native reference
control is credited as actual guest progress or runtime qualification.
"""
import argparse
import json
from pathlib import Path
import secrets
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import cargo_native_authoring as author, rust_application_dependencies as native
from tools import rust_dependency_authoring as review, rust_standard_logging_inputs as standard
from tools import rust_standard_thread_capture as port, rust_standard_thread_profile as profile
from tools.application_dependencies import LOCK
from tools.application_dependency_store import Store
from tools.dev_workflow.common import require
from tools.rust_capsule_project import ROOT, create, digest, inventory, read_file, snapshot, write_json

RECIPE = ('tools/rust_owned_thread_fixture.py', 'tools/rust_capsule_project.py',
          'tools/cargo_native_authoring.py', 'tools/rust_dependency_authoring.py',
          'tools/rust_application_dependencies.py', *port.RECIPE)
PUBLIC = 'examples:greeting/api@1.0.0#greet'
POST = 'cabi_post_' + PUBLIC
BODY = b'''    if name == "pools" {
        let first = futures_executor::ThreadPool::new().map_err(|e| e.to_string())?;
        let second = futures_executor::ThreadPool::new().map_err(|e| e.to_string())?;
        let (send, receive) = std::sync::mpsc::channel::<u32>();
        let (result_send, result_receive) = std::sync::mpsc::channel::<u32>();
        first.spawn_ok(async move {
            let value = receive.recv().unwrap();
            result_send.send(value + 1).unwrap();
        });
        second.spawn_ok(async move { send.send(41).unwrap(); });
        let answer = result_receive.recv().map_err(|e| e.to_string())?;
        drop(first);
        drop(second);
        return Ok(format!("ordinary-default-pools:{answer}"));
    }
'''


def prepare(destination: Path, cargo: Path, *, name="ordinary-thread-inputs", body=BODY,
            outside_crate=None):
    app = create(destination, 'greeting', name=name, runtime_profile=standard.THREAD)
    before = snapshot(app)
    marker = b'    let name = name.trim();'
    require(before['src/lib.rs'].count(marker) == 1, 'rust-thread-input-template-shape')
    (app / 'src/lib.rs').write_bytes(before['src/lib.rs'].replace(marker, body + marker, 1))
    author.author(app, 'add', identity=profile.EXECUTOR, version=profile.EXECUTOR_VERSION,
                  target='cfg(target_arch = "wasm32")', features=['thread-pool'], cargo=cargo)
    require(all(read_file(app / name) == value for name, value in before.items()
                if name not in {'src/lib.rs', 'Cargo.toml', 'Cargo.lock'}),
            'rust-thread-input-original-sdk-limits-and-world')
    if outside_crate is not None:
        package, version, path = outside_crate
        author.author(app, 'add', identity=package, version=version, local=path, cargo=cargo)
    candidate = app.parent / 'cargo-candidate.json'
    lock = native.resolve(app, candidate, cargo=cargo)
    selected = [row for row in lock['artifacts']
                if row['metadata'].get('package') == profile.EXECUTOR]
    require(len(selected) == 1
            and selected[0]['metadata'].get('version') == profile.EXECUTOR_VERSION
            and selected[0]['metadata'].get('vendorChecksum', {}).get('package')
                == profile.EXECUTOR_ARCHIVE_SHA256,
            'rust-thread-input-authentic-runtime-package')
    raw = read_file(candidate, 8 * 1024 * 1024)
    review.review(app, candidate, digest(raw))
    require(read_file(app / LOCK, 8 * 1024 * 1024) == raw
            and review.status(app)['status'] == 'verified', 'rust-thread-input-reviewed-capture')
    outside = {}
    if outside_crate is not None:
        rows = [row for row in lock['artifacts'] if row['metadata'].get('package') == package
                and row['metadata'].get('version') == version and row['role'] == 'application']
        require(len(rows) == 1, 'rust-thread-reviewed-application-dependency')
        store = Store(app / 'dependency-inputs/objects')
        original = json.loads(store.get(**rows[0]['original']))
        sources = snapshot(path)
        require(len(original) == len(sources) and all(
            item['path'] in sources and store.get(item['digest'], item['size']) == sources[item['path']]
            for item in original), 'rust-thread-reviewed-source-bytes')
        outside = {'outsideCrate': {'package': package, 'version': version, 'artifact': rows[0]['id'],
                   'original': rows[0]['original'], 'source': digest(sources['src/lib.rs'])}}
    return app, {**outside, 'sourceDigest': digest(inventory(snapshot(app))),
                 'runtimeArtifact': selected[0]['id'], 'candidateDigest': digest(raw),
                 'publicExport': PUBLIC, 'postReturnExport': POST,
                 'actualGuestExecuted': False, 'ordinaryThreadPoolQualified': False}


def prepare_worker_library(destination: Path, cargo: Path, project: str):
    # A new Cargo identity on every run exercises the ordinary path capture
    # and makes a checked-in package-specific admission rule insufficient.
    require(project in ('waits', 'alloc'), 'rust-thread-outside-library-project')
    prefix = 'timed-workers-' if project == 'waits' else 'weighted-samples-'
    package, version = prefix + secrets.token_hex(8), '1.0.0'
    source = destination.parent / 'source-before-capture'
    (source / 'src').mkdir(parents=True)
    (source / 'Cargo.toml').write_bytes((
        f'[package]\nname = "{package}"\nversion = "{version}"\nedition = "2021"\n'
        'license = "Apache-2.0"\n').encode())
    fixture = ROOT / 'tools/fixtures' / ('rust-thread-' + project)
    (source / 'src/lib.rs').write_bytes(read_file(fixture / 'lib.rs'))
    if project == 'waits':
        (source / 'src/condition.rs').write_bytes(read_file(fixture / 'condition.rs'))
    library = package.replace('-', '_').encode()
    if project == 'waits':
        name = 'outside-timed-workers'
        body = read_file(fixture / 'guest.rs.inc').replace(b'application_dependency', library)
    else:
        name = 'outside-allocated-samples'
        body = BODY.replace(b'value + 1', library + b'::weighted_sum(value)')
        body = body.replace(b'ordinary-default-pools:', b'outside-allocated-sum:')
    app, capture = prepare(destination, cargo, name=name, body=body,
                           outside_crate=(package, version, source))
    if project == 'waits':
        # Both entry points use the same reviewed dependency and sysroot.
        artifact = capture['outsideCrate']
        transforms = json.loads(read_file(app / LOCK, 8 * 1024 * 1024))['transformations']
        loops = [row['selection']['runtimeAtomicLoops'] for row in transforms
                 if row['artifact'] == artifact['artifact'] and 'runtimeAtomicLoops' in row['selection']]
        require(len(loops) == 1 and len(loops[0]['sites']['src/condition.rs']) == 11,
                'rust-thread-atomic-checkpoint-capture')
        artifact['atomicLoops'] = loops[0]
        artifact['condition'] = digest(read_file(source / 'src/condition.rs'))
        # Link them separately to keep each within the callback verifier's limit.
        original = read_file(app / 'src/lib.rs')
        require(original.count(body) == 1, 'rust-thread-worker-entry-shape')
        polling = read_file(fixture / 'polling.rs.inc').replace(b'application_dependency', library)
        (destination.parent / 'polling.rs').write_bytes(original.replace(body, polling + BODY))
    # The offline compiler receives the reviewed copy. Keep the original in
    # this private temporary directory until the caller finishes.
    source.rename(source.with_name('source-after-capture'))
    require(not source.exists(), 'rust-thread-original-path-still-present')
    return app, capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--application', type=Path, required=True)
    parser.add_argument('--cargo', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    _application, receipt = prepare(args.application, args.cargo)
    write_json(args.report, receipt)
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
