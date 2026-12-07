"""Build a disposable User-Mode Linux kernel and run the LSF socket lifetime suite."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.host_stream_kernel_maintained import manifest
from tools.rust_capsule_project import ROOT, fresh

MATERIALS = ROOT / 'research/standard-outbound/linux-6.12-lineage'
SUITE = MATERIALS / 'kunit'


def overlay(source):
    subprocess.run(['patch', '--batch', '--forward', '-p1', '-i', SUITE / 'linux-6.12.113.patch'],
                   cwd=source, check=True, timeout=30)
    for original, relative in ((MATERIALS / 'lineage.h', 'include/net/lsf_stream_lineage_core.h'),
            (MATERIALS / 'admission.h', 'include/net/lsf_stream_lineage_admission.h'),
            (SUITE / 'observer.h', 'include/net/lsf_stream_lifetime_kunit.h'),
            (SUITE / 'lifetime.c', 'net/core/lsf_stream_lifetime_kunit.c')):
        destination = source / relative
        with original.open('rb') as src, destination.open('xb') as target:
            shutil.copyfileobj(src, target)


def run(source, build, log, jobs):
    command = [sys.executable, 'tools/testing/kunit/kunit.py', 'run', '--arch=um',
               '--jobs=' + str(jobs), '--timeout=100', '--build_dir=' + str(build),
               '--kunitconfig=' + str(SUITE / 'kunitconfig'), 'lsf-stream-lifetime']
    # KUnit runs the actual kernel as an ordinary Linux process and parses KTAP.
    with log.open('xb') as output:
        subprocess.run(command, cwd=source, check=True, timeout=3600, stdout=output,
                       stderr=subprocess.STDOUT, env={**os.environ, 'TMPDIR': str(build.parent)})
    serial = (build / 'test.log').read_text(encoding='utf-8', errors='replace')
    cases = ('socket_and_packet_final_frees', 'last_clone_releases_shared_head_and_pair',
             'timewait_outlives_the_connected_socket', 'tcp_send_capacity_precedes_allocation',
             'loopback_send_uses_prepaid_buffers')
    if 'ok 1 lsf-stream-lifetime' not in serial or any(
            'ok ' + str(index) + ' ' + case not in serial for index, case in enumerate(cases, 1)):
        raise ValueError('Linux did not report every TCP allocation and lifetime case')
    return build / 'linux'


def package(source, build, log, archive):
    with tarfile.open(archive, 'x:gz', compresslevel=4, dereference=True) as tar:
        for path, name in ((build / 'linux', 'linux'), (build / '.config', 'kernel.config'),
                (build / 'test.log', 'boot.log'), (log, 'kunit.log'),
                (source / 'COPYING', 'COPYING'), (source / 'LICENSES', 'LICENSES'),
                (MATERIALS / 'admission.h', 'overlay/admission.h'),
                (SUITE, 'overlay/kunit'), (MATERIALS / 'lineage.h', 'overlay/lineage.h'),
                (MATERIALS / 'maintained-source-6.12.113.json', 'overlay/maintained-source-6.12.113.json')):
            tar.add(path, arcname=name)
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--linux-archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 64:
        parser.error('--jobs must be between 1 and 64')
    info = manifest()
    with args.linux_archive.open('rb') as archive:
        if (archive.seek(0, 2) != info['archive']['bytes']
                or archive.seek(0) != 0
                or hashlib.file_digest(archive, 'sha256').hexdigest() != info['archive']['sha256']):
            raise ValueError('expected the pinned Linux ' + info['version'] + ' archive')
        archive.seek(0)
        output = fresh(args.output)
        with tarfile.open(fileobj=archive, mode='r:xz') as tar:
            tar.extractall(output, filter='data')
    source = output / ('linux-' + info['version'])
    overlay(source)
    build, log = output / 'build', output / 'kunit.log'
    run(source, build, log, args.jobs)
    print(package(source, build, log, output / ('linux-' + info['version'] + '-stream-lifetime-uml.tar.gz')))


if __name__ == '__main__':
    main()
