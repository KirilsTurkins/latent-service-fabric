"""Build the in-guest TLS record component from the captured issuer and Mbed TLS release."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import guest_tls_library as library
from tools.rust_capsule_project import ROOT, digest, fresh, read_file, write_json

INTERFACE = 'lsf:guest-tls/client@0.1.0'
DIRECTORY = 'sdk/guest-tls/component'
MAX_MEMORY = 4 * 1024 * 1024
RECIPE = (*library.RECIPE, DIRECTORY + '/package.wit', DIRECTORY + '/engine.c',
          'tools/guest_tls_component.py', 'wit/platform/clock/package.wit', 'wit/platform/random/package.wit')


def build(output, archive, ca, *, wasi_sdk, wit_bindgen, wasm_tools, root=ROOT):
    ca = library.certificate(ca)
    output = fresh(output)
    clang = wasi_sdk.resolve() / 'bin/clang'
    bindgen, wasm = wit_bindgen.resolve(), wasm_tools.resolve()

    def run(_stage, command, *args, cwd=output):
        subprocess.run([clang if command == 'clang' else command, *args], cwd=cwd, check=True, timeout=300)

    wit = output / 'wit'
    wit.mkdir()
    shutil.copyfile(root / DIRECTORY / 'package.wit', wit / 'package.wit')
    for dependency in ('clock', 'random'):
        directory = wit / 'deps' / dependency
        directory.mkdir(parents=True)
        shutil.copyfile(root / 'wit/platform' / dependency / 'package.wit', directory / 'package.wit')

    generated = output / 'bindings'
    run('guest-tls-bindings', bindgen, 'c', wit, '--world', 'engine', '--rename-world', 'probe',
        '--out-dir', generated, '--no-sig-flattening')
    work = output / 'mbedtls'
    objects, observation = library.prepare(archive, work, run, root=root, guest_wall_clock=True)
    src = work / 'source' / library.RELEASE
    library.write_ca_header(work / 'ca.h', ca)
    core = output / 'core.wasm'
    run('guest-tls-record-component', 'clang', '-target', 'wasm32-wasip1', '-std=c11', '-O2',
        '-ffunction-sections', '-fdata-sections', '-mexec-model=reactor', '-Wl,--no-entry',
        '-Wl,--gc-sections', '-Wl,-z,stack-size=65536', '-Wl,--max-memory=' + str(MAX_MEMORY),
        '-DMBEDTLS_CONFIG_FILE="' + str(work / 'guest-tls-config.h') + '"',
        '-I', generated, '-I', work, '-I', root / 'sdk/guest-tls', '-I', src, '-I', src / 'include',
        generated / 'probe.c', generated / 'probe_component_type.o',
        root / DIRECTORY / 'engine.c', root / library.PLATFORM, *objects, '-o', core)
    component = output / 'component.wasm'
    run('guest-tls-encode', wasm, 'component', 'new', core, '-o', component)
    run('guest-tls-validate', wasm, 'validate', '--features', 'all', component)
    surface = subprocess.check_output([wasm, 'component', 'wit', component, '--json'], timeout=30)
    graph = json.loads(surface)
    from tools.typescript_guest.runtime_profile import public_component_graph
    typed = public_component_graph(graph)
    # The selected stream-only TLS configuration reads wall time for certificates.
    if set(typed['imports']) != {'latent:random/random@0.1.0', 'latent:clock/wall@0.1.0'} or set(typed['exports']) != {INTERFACE}:
        raise ValueError('guest TLS component interface changed')
    shutil.copyfile(src / 'LICENSE', output / 'mbedtls-LICENSE.txt')
    write_json(output / 'selection.json', {**observation, 'interface': INTERFACE,
        'componentDigest': digest(read_file(component)), 'trustAnchorDigest': digest(ca),
        'linearMemoryMaximum': MAX_MEMORY, 'issuerBytes': len(ca),
        'adapterSources': {name: digest(read_file(root / name)) for name in RECIPE}})
    return component


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'linux-wasi-sdk', 'wit-bindgen', 'wasm-tools', 'mbedtls-source', 'ca-der'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    print(build(args.output, args.mbedtls_source, read_file(args.ca_der, library.MAX_CA_BYTES),
                wasi_sdk=args.linux_wasi_sdk, wit_bindgen=args.wit_bindgen, wasm_tools=args.wasm_tools))


if __name__ == '__main__':
    main()
