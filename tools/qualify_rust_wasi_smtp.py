"""Capture and run released lettre on the normal Rust SDK and an installed node."""
import argparse
from pathlib import Path
import json
import secrets
import sys
import tempfile

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import cargo_native_authoring, rust_application_dependencies, rust_capsule_build, rust_dependency_authoring
from tools.application_dependency_store import Store
from tools.dotnet_guest import composer
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT, canonical, create, digest, fresh, read_file, read_json, write_json
from tools.rust_wasi_socket import PROFILE, prepare
from tools.rust_wasi_smtp_node import run
from tools.rust_wasi_smtp_peer import stock

FIXTURE = ROOT / 'tools/fixtures/rust-lettre'
REGISTRY = {'lettre': ('0.11.25', '15000d8223b52e56d577590183331413c0ef732ebdd9c9b6aebce15824aba899'),
            'socket2': ('0.6.5', 'c3d1e2c7f27f8d4cb10542a02c49005dbd6e93095799d6f3be745fae9f8fedd4')}
# These are the six executable registry inputs in the checked qualification lock.
EXECUTABLES = {
    'displaydoc': 'c6232dd377dcc64799954cbd3a9bb882e9cdc1308ccd87b1c098f1fb2eaf82a8',
    'icu_normalizer_data': '20f0088bfb7441f7a37fa0c9e20cb1e9cba1cac6b9ce8cd2a6dc44294f8e8cbc',
    'icu_properties_data': 'b98f29af82d02b163fe50161388350e743bb3107cc8e8c2f7314cb505faddfcf',
    'yoke-derive': 'ec8ebde2db3681e8c9980cc27822030e68752690ddfa9473e739aeb4dbde6d71',
    'zerofrom-derive': 'f75b4683f6c7f45248d4d64056a24298c6281e0993356d7d1b4a1a962ef10d4a',
    'zerovec-derive': 'c3743ddbf47738d929cd1ae2e199d40d0162979dfe31aef8ae646d2bf00bf97a',
}


def application(work: Path, cargo: Path):
    name = 'external-mail-' + secrets.token_hex(7)
    outside = work / 'outside-developer-library'
    (outside / 'src').mkdir(parents=True)
    (outside / 'src/lib.rs').write_bytes(read_file(FIXTURE / 'lib.rs'))
    (outside / 'Cargo.toml').write_text('[package]\nname="' + name + '"\nversion="1.0.0"\nedition="2021"\n'
        '[dependencies]\nlettre = {version="=' + REGISTRY['lettre'][0] + '", default-features=false, features=["smtp-transport"]}\n',
        encoding='utf-8')
    app = create(work / 'application', 'greeting', name='rust-wasi-smtp', runtime_profile=PROFILE)
    entry = app / 'src/lib.rs'
    raw = entry.read_text(encoding='utf-8')
    marker = '    let name = name.trim();'
    require(raw.count(marker) == 1, 'rust-smtp-authoring-template')
    source = ('    if let Some(port) = name.strip_prefix("smtp:") {\n'
              '        let port = port.parse::<u16>().map_err(|error| error.to_string())?;\n'
              '        return ' + name.replace('-', '_') + '::submit(port).map(|code| code.to_string());\n    }\n')
    entry.write_text(raw.replace(marker, source + marker), encoding='utf-8')
    config = read_json(app / 'capsule-project.json')
    config['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000, cpuFuel=1_000_000_000,
                            outboundRequests=2)
    (app / 'capsule-project.json').write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    cargo_native_authoring.author(app, 'add', identity=name, version='1.0.0', local=outside, cargo=cargo)
    locked = read_file(FIXTURE / 'Cargo.lock.in')
    require(locked.count(b'LSF_OUTSIDE_CRATE') == 2, 'rust-smtp-locked-outside-coordinate')
    (app / 'Cargo.lock').write_bytes(locked.replace(b'LSF_OUTSIDE_CRATE', name.encode()))
    candidate = work / 'reviewed-dependency-graph.json'
    graph = rust_application_dependencies.resolve(app, candidate, cargo=cargo)
    rows = {r['metadata'].get('package'): r for r in graph['artifacts'] if r['metadata'].get('package') in REGISTRY}
    require({key: (r['metadata']['version'], r['metadata']['vendorChecksum']['package']) for key, r in rows.items()}
            == REGISTRY and graph['selection']['runtimeProfile'] == PROFILE and graph['selection']['target'] == 'wasm32-wasip2',
            'rust-smtp-unchanged-released-inputs')
    candidate_digest = digest(read_file(candidate, 8 * 1024 * 1024))
    rust_dependency_authoring.review(app, candidate, candidate_digest)
    entry = next(r for r in graph['artifacts'] if r['metadata'].get('package') == name and r['role'] == 'application')
    objects = Store(app / 'dependency-inputs/objects', create=False)
    original = next(row for row in json.loads(objects.get(**entry['original'])) if row['path'] == 'src/lib.rs')
    require(objects.get(original['digest'], original['size']) == read_file(FIXTURE / 'lib.rs'), 'rust-smtp-outside-source')
    selection = {'package': name, 'originalSource': original['digest'], 'artifact': entry['id'],
                 'candidateDigest': candidate_digest, 'artifactCount': len(graph['artifacts']), 'registry': REGISTRY}
    return app, outside, graph, selection


def build(app, graph, output, native, rust_bin, runtime):
    inputs = [r for r in graph['artifacts'] if r['role'] == 'build-tool']
    require(len(inputs) == len(EXECUTABLES) and
            {r['metadata']['package']: r['metadata']['vendorChecksum']['package'] for r in inputs} == EXECUTABLES,
            'rust-smtp-fixture-executable-inputs')
    args = (native / 'capsule_contracts', native / 'package', 'https://github.com/KirilsTurkins/latent-service-fabric')
    options = {'rust_bin': rust_bin, 'standard_runtime': runtime, 'offline': True}
    denied = output / 'before-executable-review'
    try:
        rust_capsule_build.build(app, denied, *args, **options)
    except ValueError:
        if not (denied / 'executable-input-approval-request.json').is_file():
            raise
    request = read_json(denied / 'executable-input-approval-request.json', 8 * 1024 * 1024)
    spec = request['specification']
    require(read_json(denied / 'BUILD-FAILED.json')['stage'] == 'executable-input-approval'
            and not (denied / 'BUILD-COMPLETE.json').exists() and spec['executableInputs'] == inputs
            and spec['network'] == 'denied' and spec['ambientHome'] == 'absent' and spec['credentials'] == 'not-inherited'
            and digest(canonical(spec)) == request['identity'], 'rust-smtp-original-isolated-executable-review')
    return rust_capsule_build.build(app, output / 'authoring', *args, **options, executable_approval=request['identity'])


def qualify(output, native, rust_bin, wasm, supplied_composer):
    output = fresh(output)
    records = []
    with tempfile.TemporaryDirectory(prefix='rust-wasi-smtp-toolkit-') as tmp:
        tools = Path(tmp)
        wac = supplied_composer
        if wac is None:
            wac = tools / 'wac'
            wac.write_bytes(composer.download())
        cache = tools / 'cargo-home'
        cache.mkdir()
        runtime = tools / 'runtime'
        prepared = prepare(runtime, cargo=rust_bin / 'cargo', rustc=rust_bin / 'rustc', wasm=wasm,
                           wac=wac, cargo_home=cache, fetch=True)
        for index in range(2):
            destination = output / ('first' if index == 0 else 'renamed')
            destination.mkdir()
            with tempfile.TemporaryDirectory(prefix='independent-rust-smtp-') as temporary:
                work = Path(temporary)
                app, outside, graph, selection = application(work, rust_bin / 'cargo')
                control = stock(work / 'stock', app, outside, selection['package'], rust_bin / 'cargo',
                                cache=tools / 'stock-cargo', target=tools / 'stock-target')
                outside.rename(work / 'retained-library')
                artifact = build(app, graph, destination, native, rust_bin, runtime)
                require(not outside.exists(), 'rust-smtp-captured-outside-directory')
                proper = read_json(artifact / 'build-observation.json')
                require(proper['buildType'] == 'https://latent.dev/build/rust-wasi-socket-capsule/v1'
                        and proper['parameters']['target'] == 'wasm32-wasip2', 'rust-smtp-bound-provenance')
                signed = run(artifact, native, destination / 'signed', control)
                record = {'library': selection, 'stock': control, 'signed': signed,
                          'buildObservation': file_identity(artifact / 'build-observation.json'),
                          'composition': file_identity(artifact / 'rust-wasi-socket-composition.json')}
                write_json(destination / 'result.json', record)
                records.append(record)
    require(records[0]['library']['package'] != records[1]['library']['package']
            and records[0]['library']['originalSource'] == records[1]['library']['originalSource'],
            'rust-smtp-independent-package-identities')
    result = {'schemaVersion': 'latent.rust.wasi-smtp-qualification.v1', 'status': 'passed',
              'prepared': prepared, 'builds': records}
    write_json(output / 'receipt.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'native', 'rust-bin', 'wasm-tools'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--composer', type=Path)
    args = parser.parse_args()
    result = qualify(args.output, args.native, args.rust_bin, args.wasm_tools, args.composer)
    print(json.dumps({'status': result['status'], 'builds': len(result['builds'])}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
