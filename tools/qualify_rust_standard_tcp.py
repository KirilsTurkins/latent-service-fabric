"""Build the ordinary Rust TCP profile from the pinned sysroot and a captured outside library."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import secrets
import sys
import tempfile

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import cargo_native_authoring, rust_application_dependencies, rust_capsule_build
from tools import rust_dependency_authoring, rust_standard_logging_inputs, rust_standard_sysroot_build
from tools.application_dependency_store import Store
from tools.dev_workflow.common import require
from tools.rust_capsule_project import ROOT, create, digest, fresh, read_file, read_json, write_json

FIXTURE = ROOT / 'tools/fixtures/rust-standard-tcp'


def build_project(work, output, native, rust_bin, std, *, nonblocking=False, named=False):
    package = 'outside-tcp-' + secrets.token_hex(8)
    outside = work / 'network-library'
    (outside / 'src').mkdir(parents=True)
    (outside / 'Cargo.toml').write_text(f'[package]\nname = "{package}"\nversion = "1.0.0"\nedition = "2021"\n')
    source = read_file(FIXTURE / ('named.rs' if named else 'lib.rs'))
    (outside / 'src/lib.rs').write_bytes(source)
    profile = rust_standard_logging_inputs.TCP_NONBLOCKING if nonblocking else rust_standard_logging_inputs.TCP
    if named:
        profile = rust_standard_logging_inputs.TCP_NAMED
    app = create(work / 'project', 'greeting', name='rust-tcp-client', runtime_profile=profile)
    entry = app / 'src/lib.rs'
    raw = entry.read_text()
    marker = '    let name = name.trim();'
    require(raw.count(marker) == 1, 'rust-standard-tcp-guest-template')
    body = '''    if let Some((mode, port)) = name.split_once(':') {
        let port = port.parse::<u16>().map_err(|error| error.to_string())?;
        return LIBRARY::exchange(port, mode).map_err(|error| format!("{:?}", error.kind()));
    }
'''
    entry.write_text(raw.replace(marker, body.replace('LIBRARY', package.replace('-', '_')) + marker))
    config = read_json(app / 'capsule-project.json')
    config['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000,
                            cpuFuel=1_000_000_000, outboundRequests=2)
    (app / 'capsule-project.json').write_text(json.dumps(config, indent=2) + '\n')
    cargo_native_authoring.author(app, 'add', identity=package, version='1.0.0', local=outside, cargo=rust_bin / 'cargo')
    candidate = work / 'cargo-candidate.json'
    lock = rust_application_dependencies.resolve(app, candidate, cargo=rust_bin / 'cargo')
    selection = [r for r in lock['artifacts'] if r['metadata'].get('package') == package and r['role'] == 'application']
    require(len(selection) == 1, 'rust-standard-tcp-outside-library-capture')
    candidate_digest = digest(read_file(candidate, 8 * 1024 * 1024))
    rust_dependency_authoring.review(app, candidate, candidate_digest)
    store = Store(app / 'dependency-inputs/objects', create=False)
    files = json.loads(store.get(**selection[0]['original']))
    captured = next(row for row in files if row['path'] == 'src/lib.rs')
    require(store.get(captured['digest'], captured['size']) == source, 'rust-standard-tcp-captured-original-source')
    outside.rename(work / 'captured-library')
    artifact = rust_capsule_build.build(app, output / 'authoring', native / 'capsule_contracts', native / 'package',
        'https://github.com/KirilsTurkins/latent-service-fabric', offline=True, rust_bin=rust_bin, standard_runtime=std)
    require(not outside.exists() and store.get(captured['digest'], captured['size']) == source,
            'rust-standard-tcp-offline-library-source')
    return artifact, {'package': package, 'artifact': selection[0]['id'], 'source': digest(source),
                      'candidate': candidate_digest, 'original': selection[0]['original']}


def qualify(output, native, rust_bin, std, identity, *, nonblocking=False, named=False):
    from tools.rust_standard_tcp_node import reference, run
    with tempfile.TemporaryDirectory(prefix='lsf-rust-tcp-app-') as tmp:
        work = Path(tmp)
        artifact, library = build_project(work, output, native, rust_bin, std, nonblocking=nonblocking, named=named)
        comparison = reference(work, rust_bin, library, nonblocking=nonblocking, named=named)
        result = run(artifact, native, output, nonblocking=nonblocking, named=named)
    write_json(output / 'qualified.json', {**result, 'library': library, 'nativeReference': comparison,
                                           'sysroot': identity})
    print(f"Passed {len(result['cases'])} signed Rust TCP cases.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--include-named', action='store_true', help='Qualify explicit IPv4 hostname authority')
    parser.add_argument('--include-nonblocking', action='store_true',
                        help='Also exercise the explicitly granted companion with the same standard library')
    parser.add_argument('--source-archive', type=Path, help='Use a local copy of the pinned Rust source archive')
    for name in ('rust-bin', 'native', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    output = fresh(args.output)
    archive = args.source_archive
    if archive is None:
        from tools.qualify_rust_standard_clocks import source_archive
        archive = output / 'rust-src-1.97.1.tar.xz'
        source_archive(archive)
    prepared = rust_standard_sysroot_build.build(archive, output / 'std', args.rust_bin, tcp=True)
    qualify(output, args.native, args.rust_bin, output / 'std', prepared['identity'])
    if args.include_nonblocking:
        extra = fresh(output / 'nonblocking')
        qualify(extra, args.native, args.rust_bin, output / 'std', prepared['identity'], nonblocking=True)
    if args.include_named:
        qualify(fresh(output / 'named'), args.native, args.rust_bin, output / 'std', prepared['identity'],
                nonblocking=True, named=True)


if __name__ == '__main__':
    main()
