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
from tools.sdk_resolution_cost import candidate_cost, installed_cost, timed_resolve
from tools.application_dependency_store import Store
from tools.embedded_resource_fixture import capture
from tools.dotnet_guest import composer
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT, canonical, create, digest, fresh, read_file, read_json, write_json
from tools.rust_wasi_socket import PROFILE, WASI_TIMERS, WASI_WALL_ENTROPY, WASI_WALL_ENTROPY_TIMERS, prepare
from tools.rust_wasi_socket import build_type as socket_build_type
from tools.rust_wasi_smtp_node import run
from tools.rust_wasi_smtp_peer import stock, tls_materials

FIXTURE = ROOT / 'tools/fixtures/rust-lettre'
REGISTRY = {'lettre': ('0.11.26', '35263186e88019728d6587ceb8f70b0ce8fd1b9eb53de5b0707fbf9aecff237e'),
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


TLS_REGISTRY = {**REGISTRY,
    'cc': ('1.13.0', '53b4e5299ae8fd0d9e848f3efafd5b4feed729b8c731df9d62375cb1efdc3f4e'),
    'ring': ('0.17.14', 'a4689e6c2294d81e88dc6261c768b63bc4fcdb852be6d1352498b114f61383b7'),
    'rustls': ('0.23.48', '86c8de8f13bac4bb046743409c751e2343621c0293a805c143ede57c5c95c3f8'),
}
# The locked graph also contains conditional target build scripts. They require the same review.
TLS_EXECUTABLES = {**EXECUTABLES,
    'ring': 'a4689e6c2294d81e88dc6261c768b63bc4fcdb852be6d1352498b114f61383b7',
    'rustls': '86c8de8f13bac4bb046743409c751e2343621c0293a805c143ede57c5c95c3f8',
    'windows_aarch64_gnullvm': '32a4622180e7a0ec044bb555404c800bc9fd9ec262ec147edd5989ccd0c02cd3',
    'windows_aarch64_msvc': '09ec2a7bb152e2252b53fa7803150007879548bc709c039df7627cabbd05d469',
    'windows_i686_gnu': '8e9b5ad5ab802e97eb8e295ac6720e509ee4c243f69d781394014ebfe8bbfa0b',
    'windows_i686_gnullvm': '0eee52d38c090b3caa76c563b86c3a4bd71ef1a819287c19d586d7334ae8ed66',
    'windows_i686_msvc': '240948bc05c5e7c6dabba28bf89d89ffce3e303022809e73deaefe4f6ec56c66',
    'windows_x86_64_gnu': '147a5c80aabfbf0c7d901cb5895d1de30ef2907eb21fbbab29ca94c5b08b1a78',
    'windows_x86_64_gnullvm': '24d5b23dc417412679681396f2b49f3de8c1473deb516bd34410872eff51ed0d',
    'windows_x86_64_msvc': '589f6da84c646204747d1270a2a5661ea66ed1cced2631d546fdfb155959f9ec',
}


def socket_profile(secure, timers):
    if secure:
        return WASI_WALL_ENTROPY_TIMERS if timers else WASI_WALL_ENTROPY
    return WASI_TIMERS if timers else PROFILE


def application(work: Path, cargo: Path, *, trust: Path | None = None, timers=False):
    name = 'external-mail-' + secrets.token_hex(7)
    outside = work / 'outside-developer-library'
    (outside / 'src').mkdir(parents=True)
    fixture = FIXTURE / 'starttls' if trust is not None else FIXTURE
    runtime = socket_profile(trust is not None, timers)
    registry = TLS_REGISTRY if trust is not None else REGISTRY
    features = ['smtp-transport']
    if trust is not None:
        features.append('rustls-tls')
        (outside / 'src/root.pem').write_bytes(read_file(trust))
    (outside / 'src/lib.rs').write_bytes(read_file(fixture / 'lib.rs'))
    (outside / 'Cargo.toml').write_text('[package]\nname="' + name + '"\nversion="1.0.0"\nedition="2021"\n'
        '[dependencies]\nlettre = {version="=' + REGISTRY['lettre'][0] + '", default-features=false, features=' + json.dumps(features) + '}\n',
        encoding='utf-8')
    app = create(work / 'application', 'greeting', name='rust-required-starttls' if trust is not None else 'rust-wasi-smtp',
                 runtime_profile=runtime)
    entry = app / 'src/lib.rs'
    raw = entry.read_text(encoding='utf-8')
    marker = '    let name = name.trim();'
    require(raw.count(marker) == 1, 'rust-smtp-authoring-template')
    source = ('    if let Some(port) = name.strip_prefix("smtp:") {\n'
              '        let port = port.parse::<u16>().map_err(|error| error.to_string())?;\n'
              '        return ' + name.replace('-', '_') + '::submit(port).map(|code| code.to_string());\n    }\n')
    if timers:
        # A timer without a live socket must wait on the host. Require an
        # elapsed monotonic interval before lettre can contact the peer.
        source = ('''    let interval = std::time::Duration::from_millis(6);
    let started = std::time::Instant::now();
    std::thread::sleep(interval);
    if started.elapsed() < interval { return Err("early timer".into()); }
''' + source)
    entry.write_text(raw.replace(marker, source + marker), encoding='utf-8')
    config = read_json(app / 'capsule-project.json')
    config['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000, cpuFuel=1_000_000_000,
                            outboundRequests=2)
    (app / 'capsule-project.json').write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    cargo_native_authoring.author(app, 'add', identity=name, version='1.0.0', local=outside, cargo=cargo)
    locked = read_file(fixture / 'Cargo.lock.in')
    require(locked.count(b'LSF_OUTSIDE_CRATE') == 2, 'rust-smtp-locked-outside-coordinate')
    (app / 'Cargo.lock').write_bytes(locked.replace(b'LSF_OUTSIDE_CRATE', name.encode()))
    candidate = work / 'reviewed-dependency-graph.json'
    graph, elapsed = timed_resolve(rust_application_dependencies.resolve, app, candidate, cargo=cargo)
    rows = {r['metadata'].get('package'): r for r in graph['artifacts'] if r['metadata'].get('package') in registry}
    require({key: (r['metadata']['version'], r['metadata']['vendorChecksum']['package']) for key, r in rows.items()}
            == registry and graph['selection']['runtimeProfile'] == runtime and graph['selection']['target'] == 'wasm32-wasip2',
            'rust-smtp-unchanged-released-inputs')
    candidate_digest = digest(read_file(candidate, 8 * 1024 * 1024))
    rust_dependency_authoring.review(app, candidate, candidate_digest)
    entry = next(r for r in graph['artifacts'] if r['metadata'].get('package') == name and r['role'] == 'application')
    objects = Store(app / 'dependency-inputs/objects', create=False)
    original = next(row for row in json.loads(objects.get(**entry['original'])) if row['path'] == 'src/lib.rs')
    require(objects.get(original['digest'], original['size']) == read_file(fixture / 'lib.rs'), 'rust-smtp-outside-source')
    selection = {'package': name, 'originalSource': original['digest'], 'artifact': entry['id'],
                 'candidateDigest': candidate_digest, 'artifactCount': len(graph['artifacts']), 'registry': registry,
                 'sourceResolution': candidate_cost(candidate, elapsed)}
    return app, outside, graph, selection


def build(app, graph, output, native, rust_bin, runtime, *, wasi_sdk=None):
    approved = TLS_EXECUTABLES if wasi_sdk is not None else EXECUTABLES
    inputs = [r for r in graph['artifacts'] if r['role'] == 'build-tool']
    require(len(inputs) == len(approved) and
            {r['metadata']['package']: r['metadata']['vendorChecksum']['package'] for r in inputs} == approved,
            'rust-smtp-fixture-executable-inputs')
    args = (native / 'capsule_contracts', native / 'package', 'https://github.com/KirilsTurkins/latent-service-fabric')
    options = {'rust_bin': rust_bin, 'standard_runtime': runtime, 'offline': True}
    if wasi_sdk is not None:
        options['wasi_sdk'] = wasi_sdk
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
    if wasi_sdk is not None:
        from tools.rust_compiler_environment import TARGET_C_DIGEST, TARGET_C_DISTRIBUTION, TARGET_C_PROFILE
        compiler = read_json(denied / 'rust-compiler-inputs.json', 8 * 1024 * 1024)
        require(compiler['declaredEnvironment']['profile'] == TARGET_C_PROFILE
                and digest(canonical(compiler['distributions'][TARGET_C_DISTRIBUTION])) == TARGET_C_DIGEST,
                'rust-starttls-pinned-target-c-compiler')
    return rust_capsule_build.build(app, output / 'authoring', *args, **options, executable_approval=request['identity'])


def recovery_resource(destination, native, rust_bin):
    destination.mkdir()
    app, captured = capture('rust', destination / 'project', destination / 'outside', rust_bin / 'cargo')
    artifact = rust_capsule_build.build(app, destination / 'authoring', native / 'capsule_contracts', native / 'package',
        'https://github.com/KirilsTurkins/latent-service-fabric', rust_bin=rust_bin, offline=True)
    inputs = read_json(artifact / 'cargo-inputs.json')
    require(captured['originalsRemoved'] and inputs['networkResolution'] is False
            and inputs['inputIdentity'] == captured['capturedInputIdentity']
            and read_json(artifact / 'capsule.json')['imports'] == [], 'rust-smtp-captured-import-free-resource')
    return artifact, {'component': file_identity(artifact / 'component.wasm'),
                      'packages': captured['packages'], 'capturedInputIdentity': inputs['inputIdentity'],
                      'buildObservation': file_identity(artifact / 'build-observation.json')}


def qualify(output, native, rust_bin, wasm, supplied_composer, *, wasi_sdk=None, timers=False):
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
        profile = socket_profile(wasi_sdk is not None, timers)
        build_type = socket_build_type(profile)
        tls = tls_materials(tools) if wasi_sdk is not None else None
        prepared = prepare(runtime, cargo=rust_bin / 'cargo', rustc=rust_bin / 'rustc', wasm=wasm,
                           wac=wac, cargo_home=cache, fetch=True, profile=profile)
        resource, recovery = recovery_resource(output / 'foreign-resource', native, rust_bin)
        for index in range(2):
            destination = output / ('first' if index == 0 else 'renamed')
            destination.mkdir()
            with tempfile.TemporaryDirectory(prefix='independent-rust-smtp-') as temporary:
                work = Path(temporary)
                app, outside, graph, selection = application(work, rust_bin / 'cargo',
                        trust=tls['valid'] / 'ca.pem' if tls else None, timers=timers)
                parser = tls is None and index == 0
                control = stock(work / 'stock', app, outside, selection['package'], rust_bin / 'cargo', parser=parser,
                                cache=tools / 'stock-cargo', target=tools / 'stock-target', tls=tls,
                                diagnostics=destination / 'stock-commands')
                outside.rename(work / 'retained-library')
                artifact = build(app, graph, destination, native, rust_bin, runtime, wasi_sdk=wasi_sdk)
                selection['sourceResolution'] = installed_cost(artifact, selection['sourceResolution'])
                require(not outside.exists(), 'rust-smtp-captured-outside-directory')
                proper = read_json(artifact / 'build-observation.json')
                require(proper['buildType'] == build_type
                        and proper['parameters']['target'] == 'wasm32-wasip2', 'rust-smtp-bound-provenance')
                signed = run(artifact, native, destination / 'signed', control, tls_materials=tls,
                             recovery_artifact=resource, timers=timers)
                record = {'library': selection, 'stock': control, 'signed': signed,
                          'buildObservation': file_identity(artifact / 'build-observation.json'),
                          'composition': file_identity(artifact / 'rust-wasi-socket-composition.json')}
                if parser:
                    record['parser'] = run(artifact, native, destination / 'parser',
                                           {'cases': control['parserCases']}, recovery_artifact=resource,
                                           timers=timers, parser=True)
                write_json(destination / 'result.json', record)
                records.append(record)
    require(records[0]['library']['package'] != records[1]['library']['package']
            and records[0]['library']['originalSource'] == records[1]['library']['originalSource'],
            'rust-smtp-independent-package-identities')
    result = {'schemaVersion': 'latent.rust.wasi-smtp-qualification.v1', 'status': 'passed',
              'runtimeProfile': profile, 'prepared': prepared, 'recoveryResource': recovery, 'builds': records}
    write_json(output / 'receipt.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'native', 'rust-bin', 'wasm-tools'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--composer', type=Path)
    parser.add_argument('--activation-timers', action='store_true', help='Exercise a timer-only poll before SMTP')
    parser.add_argument('--wasi-sdk', type=Path, help='Qualify required STARTTLS with the pinned WASI SDK 29')
    args = parser.parse_args()
    result = qualify(args.output, args.native, args.rust_bin, args.wasm_tools, args.composer,
                     wasi_sdk=args.wasi_sdk, timers=args.activation_timers)
    print(json.dumps({'status': result['status'], 'builds': len(result['builds'])}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
