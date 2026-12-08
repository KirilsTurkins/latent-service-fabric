"""Build the in-guest TLS record component from the captured issuer and Mbed TLS release."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tomllib

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import guest_tls_library as library
from tools.build_observation import build_environment, file_identity
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, digest, fresh, read_file, write_json

INTERFACE = 'lsf:guest-tls/client@0.1.0'
DIRECTORY = 'sdk/guest-tls/component'
MAX_MEMORY = 4 * 1024 * 1024
RECIPE = (*library.RECIPE, DIRECTORY + '/package.wit', DIRECTORY + '/engine.c',
          'tools/guest_tls_component.py', 'tools/toolchain.toml', 'wit/platform/clock/package.wit', 'wit/platform/random/package.wit')


def build(output, archive, ca, *, wasi_sdk, wit_bindgen, wasm_tools, root=ROOT, commands=None):
    ca = library.certificate(ca)
    output = fresh(output)
    if commands is None:
        commands = Commands(output, output, build_environment(output))
    clang = (wasi_sdk / 'bin/clang').resolve(strict=True)
    bindgen, wasm = wit_bindgen.resolve(strict=True), wasm_tools.resolve(strict=True)
    version = read_file(wasi_sdk / 'VERSION', 1024).decode('ascii').splitlines()
    if version != ['29.0', 'wasi-libc: ac020b86fd44', 'llvm: 222fc11f2b8f',
                   'llvm-version: 21.1.4', 'config: f992bcc08219']:
        raise ValueError('unsupported guest TLS WASI SDK')
    binaries = {'clang': clang, 'wit-bindgen': bindgen, 'wasm-tools': wasm}
    identities = [file_identity(path, name) for name, path in binaries.items()]

    def run(stage, command, *args, cwd=output):
        return commands.run(stage, clang if command == 'clang' else command, *args, cwd=cwd)

    contracts = tomllib.loads(read_file(root / 'tools/toolchain.toml').decode('utf-8'))['contracts']
    if run('guest-tls-bindgen-version', bindgen, '--version').split()[:2] != [
            b'wit-bindgen-cli', contracts['wit-bindgen-cli'].encode('ascii')]:
        raise ValueError('unsupported guest TLS WIT binding generator')
    if run('guest-tls-wasm-tools-version', wasm, '--version').split()[:2] != [
            b'wasm-tools', contracts['wasm-tools'].encode('ascii')]:
        raise ValueError('unsupported guest TLS component encoder')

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
    surface = run('guest-tls-surface', wasm, 'component', 'wit', component, '--json')
    graph = json.loads(surface)
    from tools.typescript_guest.runtime_profile import public_component_graph
    typed = public_component_graph(graph)
    # The selected stream-only TLS configuration reads wall time for certificates.
    if set(typed['imports']) != {'latent:random/random@0.1.0', 'latent:clock/wall@0.1.0'} or set(typed['exports']) != {INTERFACE}:
        raise ValueError('guest TLS component interface changed')
    shutil.copyfile(src / 'LICENSE', output / 'mbedtls-LICENSE.txt')
    if identities != [file_identity(path, name) for name, path in binaries.items()]:
        raise ValueError('guest TLS compiler inputs changed during the build')
    write_json(output / 'selection.json', {**observation, 'interface': INTERFACE, 'tools': identities,
        'wasiSdkVersion': version[0],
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
