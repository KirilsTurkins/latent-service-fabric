"""Compose the selected guest TLS engine behind the standard TypeScript TCP runtime."""
import json
import shutil

from tools import guest_tls_component as component, guest_tls_library as library
from tools.dotnet_guest import composer
from tools.rust_capsule_project import ROOT, digest, read_file, write_json

PROFILE = 'lsf-node-tls-client-v1'
CA_PATH = 'tls/ca.der'
DECLARATION = 'sdk/typescript-guest/runtime/tls.d.ts'
BACKEND = 'tools/typescript_guest/node_tls.mjs'
RECIPE = (*component.RECIPE, 'tools/typescript_guest/tls_profile.py', BACKEND, DECLARATION,
          'tools/dotnet_guest/composer.py')


def internal_world(source, world, output, label):
    # The original declarations are copied verbatim. Only this compiler-owned
    # dependency may import the private TLS engine when composing the capsule.
    if label not in ('application', 'runtime'):
        raise ValueError('invalid TypeScript TLS composition world')
    if any((source / 'deps' / key).exists() for key in ('lsf-original', 'lsf-guest-tls')):
        raise ValueError('reserved internal TypeScript TLS package path')
    output.mkdir()
    original = output / 'deps/lsf-original'
    original.mkdir(parents=True)
    for name in sorted(source.glob('*.wit')):
        shutil.copyfile(name, original / name.name)
    if (source / 'deps').is_dir():
        shutil.copytree(source / 'deps', output / 'deps', dirs_exist_ok=True)
    tls = output / 'deps/lsf-guest-tls'
    tls.mkdir()
    shutil.copyfile(ROOT / component.DIRECTORY / 'package.wit', tls / 'package.wit')
    # The engine package carries its own world declaration as well as the
    # resource interface. Its dependencies must be available to the WIT parser.
    for dependency in ('clock', 'random'):
        path = output / 'deps' / dependency / 'package.wit'
        raw = read_file(ROOT / 'wit/platform' / dependency / 'package.wit')
        if path.exists():
            if read_file(path) != raw:
                raise ValueError('TypeScript TLS platform interface changed')
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
    package = 'lsf:tls-' + label
    (output / 'world.wit').write_text('package ' + package + '@0.1.0;\nworld assembly {\n'
        '    include ' + world + ';\n    import ' + component.INTERFACE + ';\n}\n', encoding='ascii')
    return output, package + '/assembly@0.1.0'


def composer_identity(wac):
    from tools.build_observation import file_identity
    identity = file_identity(wac, 'component-composer', composer.SIZE)
    if identity['size'] != composer.SIZE or identity['digest'] != composer.DIGEST:
        raise ValueError('TypeScript TLS requires the reviewed component composer')
    return identity


def compose(compiler, tools, issuer, raw, final):
    wac = tools / 'bin/wac'
    owner = composer_identity(wac)
    engine = component.build(final.parent / 'guest-tls-engine', tools / (library.RELEASE + '.tar.bz2'),
        issuer, wasi_sdk=tools / 'wasi-sdk', wit_bindgen=tools / 'bin/wit-bindgen', wasm_tools=compiler.wasm,
        commands=compiler.commands)
    compiler.run('compose-guest-tls', wac, 'plug', '--plug', engine, raw, '-o', final)
    if owner != composer_identity(wac):
        raise ValueError('TypeScript TLS component composer changed')
    selection = json.loads(read_file(engine.parent / 'selection.json'))
    write_json(final.parent / 'typescript-tls-selection.json', {**selection, 'profile': PROFILE,
        'composer': owner, 'backendDigest': digest(read_file(ROOT / BACKEND)),
        'declarationDigest': digest(read_file(ROOT / DECLARATION))})
    shutil.copyfile(engine.parent / 'mbedtls-LICENSE.txt', final.parent / 'mbedtls-LICENSE.txt')
