"""Build the opt-in JSSE client and bind its clock, trust and entropy to the capsule."""
from pathlib import Path
import ssl

from tools import guest_tls_library as library
from tools.rust_capsule_project import ROOT, digest, read_file

PROFILE = 'mbedtls-x509-client-v1'
CA_PATH = 'tls/ca.der'
MAX_CA_BYTES = 65536
RECIPE = (*library.RECIPE, 'tools/java_guest/tls.py')


def certificate(data: bytes) -> bytes:
    if not data or len(data) > MAX_CA_BYTES:
        raise ValueError('Java TLS requires one bounded public DER CA certificate')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        context.load_verify_locations(cadata=data)
    except ssl.SSLError as error:
        raise ValueError('Java TLS requires one public DER CA certificate') from error
    if context.get_ca_certs(binary_form=True) != [data]:
        raise ValueError('Java TLS requires exactly one DER certificate with CA authority')
    return data


def selection(project, files):
    if 'guestTls' not in project:
        return
    from tools.java_capsule_project import FIBER_IO_PROFILE
    if project['guestTls'] != PROFILE or project.get('runtimeProfile') != FIBER_IO_PROFILE:
        raise ValueError('unsupported Java TLS client profile')
    certificate(files.get(CA_PATH, b''))


def compile_client(compiler, destination, archive, ca):
    work = destination / 'guest-tls'
    compiled, detail = library.prepare(archive, work, compiler.run, guest_wall_clock=True)
    upstream = work / 'source' / library.RELEASE
    # The source release carries all upstream notices, including the bundled
    # acceleration code. Keep the upstream license alongside the capsule.
    (destination / 'mbedtls-LICENSE.txt').write_bytes(read_file(upstream / 'LICENSE'))
    (work / 'ca.h').write_text('static const unsigned char ca_der[] = {\n' +
        ',\n'.join(','.join(str(byte) for byte in ca[pos:pos + 32])
                    for pos in range(0, len(ca), 32)) + '\n};\n', encoding='ascii')
    options = ('-target', 'wasm32-wasip1', '-std=c11', '-O2', '-ffunction-sections',
               '-fdata-sections', '-DMBEDTLS_CONFIG_FILE="' + str(work / 'guest-tls-config.h') + '"',
               '-I', work, '-I', upstream, '-I', upstream / 'include', '-I', destination / 'bindings',
               '-I', ROOT / 'sdk/guest-tls')
    objects = list(compiled)
    for filename in ('platform.c', 'client-bridge.c'):
        source = compiler.sdk / 'socket/tls' / filename
        obj = work / (source.stem + '.o')
        compiler.run('guest-tls-' + source.stem, 'clang', *options, '-c', source, '-o', obj)
        objects.append(obj)
    obj = work / 'guest-tls.o'
    compiler.run('guest-tls-object', 'clang', '-target', 'wasm32-wasip1', '-nostdlib',
                 '-Wl,-r', '-o', obj, *objects)
    detail.update(profile=PROFILE, trustAnchorDigest=digest(ca),
                  entropy='latent:random/random@0.1.0', wall='latent:clock/wall@0.1.0',
                  monotonic='latent:clock/monotonic@0.1.0', implicitGrant=False)
    return obj, detail
