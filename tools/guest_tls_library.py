"""Build the released Mbed TLS client from pinned source with the guest's WASI C compiler."""
from pathlib import Path
import re

from tools.rust_capsule_project import ROOT, digest, read_file
from tools.sdk_source_archive import extract

RELEASE = 'mbedtls-3.6.8'
ARCHIVE = 'sha256:bc54b818e87f49c0b3281dd85d24adaede0e63b4e822e3fbd49c005a38b9595b'
URL = 'https://github.com/Mbed-TLS/mbedtls/releases/download/' + RELEASE + '/' + RELEASE + '.tar.bz2'
BUNDLE_PATH = 'guest-tls/' + RELEASE + '.tar.bz2'
CONFIG = 'sdk/c-guest/ports/mbedtls/configure.cmake'
ENGINE = 'sdk/guest-tls/client.c'
HEADER = 'sdk/guest-tls/client.h'
RECIPE = ('tools/guest_tls_library.py', 'tools/sdk_source_archive.py', CONFIG, ENGINE, HEADER)


def configuration(source: bytes) -> bytes:
    """Use the same upstream base profile and options as the signed C TLS port."""
    text = source.decode('ascii')
    header = ['#include "configs/config-suite-b.h"']
    for group in ('client_disabled', 'client_enabled'):
        match = re.search(r'(?m)^set\(' + group + r'\n((?:    [A-Z][A-Z_0-9]*(?:=[0-9]+)?\n)+)\)', text)
        if match is None:
            raise ValueError('guest-tls-upstream-configuration')
        for option in match[1].split():
            name, _separator, value = option.partition('=')
            header.append('#undef ' + name)
            if group == 'client_enabled':
                header.append(('#define ' + name + ' ' + value).rstrip())
    return ('\n'.join(header) + '\n').encode('ascii')


def prepare(archive: Path, work: Path, run, *, root: Path = ROOT, guest_wall_clock: bool = False):
    """Compile source, with no executable package hooks or network resolution.

    The caller owns the WASI Clang and its normal bounded subprocess runner.
    The object files and public includes are private to this build attempt.
    """
    work.mkdir(mode=0o700)
    src = extract(archive, work / 'source', release=RELEASE, archive_digest=ARCHIVE,
                  archive_bytes=6 * 1024 * 1024, source_bytes=50 * 1024 * 1024, label='guest-tls')
    config = work / 'guest-tls-config.h'
    header = configuration(read_file(root / CONFIG))
    if guest_wall_clock:
        header += (b'#include <time.h>\ntime_t lsf_guest_tls_wall_time(time_t *);\n'
                   b'#define MBEDTLS_PLATFORM_TIME_MACRO lsf_guest_tls_wall_time\n')
    config.write_bytes(header)
    directories = (src, src / 'include', src / 'library', src / '3rdparty/everest/include',
                   src / '3rdparty/everest/include/everest', src / '3rdparty/everest/include/everest/kremlib',
                   src / '3rdparty/p256-m', src / '3rdparty/p256-m/p256-m')
    options = ['-target', 'wasm32-wasip1', '-std=c99', '-O2', '-ffunction-sections', '-fdata-sections',
               '-DMBEDTLS_CONFIG_FILE="' + str(config) + '"']
    for directory in directories:
        options.extend(('-isystem', str(directory)))
    # This file is textually included by ecp_curves.c. The other library C
    # files and the two acceleration modules are the upstream CMake source set.
    units = sorted(p for p in (src / 'library').glob('*.c') if p.name != 'ecp_curves_new.c')
    units += [src / name for name in ('3rdparty/everest/library/Hacl_Curve25519_joined.c',
              '3rdparty/everest/library/everest.c', '3rdparty/everest/library/x25519.c',
              '3rdparty/p256-m/p256-m/p256-m.c', '3rdparty/p256-m/p256-m_driver_entrypoints.c')]
    objects = work / 'objects'
    objects.mkdir(mode=0o700)
    run('guest-tls-library', 'clang', *options, '-c', *units, root / ENGINE, cwd=objects)
    compiled = tuple(objects / (unit.stem + '.o') for unit in (*units, root / ENGINE))
    if len(set(compiled)) != len(compiled) or any(not obj.is_file() for obj in compiled):
        raise ValueError('guest-tls-source-build-incomplete')
    return compiled, {'release': RELEASE, 'archive': ARCHIVE, 'archiveBytes': archive.stat().st_size, 'translationUnits': len(units),
                      'engineDigest': digest(read_file(root / ENGINE)), 'configurationDigest': digest(config.read_bytes())}
