"""Boot the pinned Linux kernel under QEMU or UML and run the socket lifetime suite."""
import argparse
import hashlib
import json
import os
import re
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
PROTOCOL = ROOT / 'crates/latent-streams/src/kernel/native/stream_protocol.rs'
TLS_PROFILE = ROOT / 'crates/latent-streams/src/tls/client_profile.rs'
TLS_IDENTITY = ROOT / 'crates/latent-streams/src/tests/maximum_tls.rs'
FACTORY = ('prepaid.h', 'stream-operation-private.h', 'factory-stream-operations.c')


def overlay(source):
    subprocess.run(['patch', '--batch', '--forward', '-p1', '-i', SUITE / 'linux-6.12.113.patch'],
                   cwd=source, check=True, timeout=30)
    for original, relative in ((MATERIALS / 'lineage.h', 'include/net/lsf_stream_lineage_core.h'),
            (MATERIALS / 'admission.h', 'include/net/lsf_stream_lineage_admission.h'),
            (SUITE / 'observer.h', 'include/net/lsf_stream_lifetime_kunit.h'),
            (SUITE / 'userspace-test.inc', 'net/core/lsf_stream_lifetime_userspace.inc'),
            (SUITE / 'provider-test.inc', 'net/core/lsf_stream_provider_test.inc'),
            *((MATERIALS / name, 'net/core/' + name) for name in FACTORY),
            (SUITE / 'userspace-observation.h', 'net/core/userspace-observation.h'),
            (SUITE / 'lifetime.c', 'net/core/lsf_stream_lifetime_kunit.c')):
        destination = source / relative
        with original.open('rb') as src, destination.open('xb') as target:
            shutil.copyfileobj(src, target)
    # Keep the dated factory object inputs intact. The bootable provider
    # carries this protocol fix and archives the exact compiled source below.
    for patch in ('stream-operation-deadlines.patch', 'stream-poll-events.patch'):
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-i', SUITE / patch],
                       cwd=source, check=True, timeout=30)


Q35_DEVICE = ('-machine q35,accel=tcg -netdev hubport,id=isolated,hubid=0 '
              '-device virtio-net-pci,netdev=isolated,disable-legacy=on,romfile=,mac=52:54:00:12:34:56 '
              '-netdev hubport,id=peer,hubid=0 '
              '-device virtio-net-pci,netdev=peer,disable-legacy=on,romfile=,mac=52:54:00:12:34:57 '
              '-netdev hubport,id=rx,hubid=0 '
              '-device virtio-net-pci,netdev=rx,disable-legacy=on,romfile=,mac=52:54:00:12:34:58')


def provider_libraries(target, broker):
    target = target.resolve()
    # This statically linked initramfs has no dynamically resolved libc
    # symbols. Use the actual Linux RNG for DNS query IDs.
    env = dict(os.environ, CARGO_PROFILE_DEV_DEBUG='0', CARGO_PROFILE_TEST_DEBUG='0')
    if 'CARGO_ENCODED_RUSTFLAGS' in env:
        env['CARGO_ENCODED_RUSTFLAGS'] = '\x1f'.join(filter(None, (
            env['CARGO_ENCODED_RUSTFLAGS'], '--cfg=getrandom_backend="linux_raw"')))
    else:
        env['RUSTFLAGS'] = (env.get('RUSTFLAGS', '') + ' --cfg=getrandom_backend="linux_raw"').strip()
    build = subprocess.run(['cargo', 'build', '--locked', '--tests', '--message-format=json-render-diagnostics',
                            '--target-dir', str(target), '-p', 'latent-streams'],
                           cwd=ROOT, check=True, stdout=subprocess.PIPE, timeout=600,
                           env=env)
    libraries = {}
    # Reuse the dependency build. Only the test crate is linked again,
    # statically, for the unprivileged process in the tiny initramfs.
    harness = subprocess.run(['cargo', 'rustc', '--locked', '--profile', 'test', '--lib',
                              '--message-format=json-render-diagnostics', '--target-dir', str(target),
                              '-p', 'latent-streams', '--', '-Ctarget-feature=+crt-static', '-Cstrip=symbols'],
                             cwd=ROOT, check=True, stdout=subprocess.PIPE, timeout=300,
                             env=dict(env, LSF_KUNIT_BROKER='loopback'))
    binary, = [event['executable'] for event in map(json.loads, harness.stdout.splitlines())
               if event['reason'] == 'compiler-artifact' and event['target']['name'] == 'latent_streams'
               and event['profile']['test'] and event['executable']]
    shutil.copyfile(binary, broker)
    broker.chmod(0o755)
    subprocess.run([str(broker), '--list', '--exact',
                    'kernel::native::tests::broker_session_retires_loopback_transport'],
                   check=True, timeout=10)
    for line in build.stdout.splitlines():
        event = json.loads(line)
        if event['reason'] != 'compiler-artifact' or event['target']['name'] not in (
                'rustls', 'rcgen', 'tokio', 'latent_network', 'latent_protected_files', 'latent_core', 'sha2'):
            continue
        name = event['target']['name']
        if name == 'sha2' and not event['package_id'].endswith('sha2@0.11.3'):
            continue
        if name == 'rustls' and 'latent-rustls-outbound' not in event['package_id']:
            continue
        library, = [Path(path) for path in event['filenames'] if path.endswith('.rlib')]
        if name in libraries or library.parent != target / 'debug/deps':
            raise ValueError('unexpected provider dependency output')
        libraries[name] = library
    return ['-L', f'dependency={target / "debug/deps"}', '--extern', f'rustls={libraries["rustls"]}',
            '--extern', f'rcgen={libraries["rcgen"]}', '--extern', f'tokio={libraries["tokio"]}',
            '--extern', f'latent_network={libraries["latent_network"]}',
            '--extern', f'latent_core={libraries["latent_core"]}',
            '--extern', f'latent_protected_files={libraries["latent_protected_files"]}',
            '--extern', f'sha2={libraries["sha2"]}']


def userspace_initramfs(directory):
    root = fresh(directory)
    executable = root / 'lsf-stream-client'
    library = root.parent / 'liblsf_provider.a'
    subprocess.run(['rustc', '--edition=2021', '--crate-type=staticlib', '-Cpanic=abort', '-O',
                    *provider_libraries(root.parent / 'client-target', root / 'lsf-broker'),
                    str(SUITE / 'provider-client.rs'), '-o', str(library)], cwd=ROOT, check=True, timeout=300)
    subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-static', '-s',
                    str(SUITE / 'userspace-client.c'), str(library), '-lpthread', '-ldl', '-lm',
                    '-o', str(executable)], check=True, timeout=60)
    executable.chmod(0o755)
    # The policy ledger reads /dev/urandom directly. Let the kernel build
    # its normal random device into this image without requiring host mknod.
    manifest_path = root.parent / 'userspace-initramfs.list'
    with manifest_path.open('x', encoding='utf-8') as output:
        output.write('dir /dev 0755 0 0\nnod /dev/urandom 0444 0 0 c 1 9\n')
        for binary in (executable, root / 'lsf-broker'):
            output.write(f'file /{binary.name} {binary.resolve()} 0755 0 0\n')
    return manifest_path


def kernel(build, machine):
    return build / ('linux' if machine == 'uml' else 'arch/x86/boot/bzImage')


def run(source, build, log, jobs, *, machine='uml'):
    arch = 'um' if machine == 'uml' else 'x86_64'
    command = [sys.executable, 'tools/testing/kunit/kunit.py', 'run', '--arch=' + arch,
               '--jobs=' + str(jobs), '--timeout=210', '--build_dir=' + str(build),
               '--kunitconfig=' + str(SUITE / 'kunitconfig')]
    if machine == 'q35':
        command.extend(['--kunitconfig=' + str(SUITE / 'q35.kunitconfig'), '--qemu_args=' + Q35_DEVICE])
    else:
        if machine == 'x86':
            command.append('--qemu_args=-machine pc,accel=tcg -cpu qemu64 -nic none')
        root = userspace_initramfs(build.parent / 'userspace-initramfs')
        command.extend(['--kunitconfig=' + str(SUITE / 'userspace.kunitconfig'),
                        f'--kconfig_add=CONFIG_INITRAMFS_SOURCE="{root}"'])
    command.append('lsf-stream-lifetime')
    with log.open('xb') as output:
        subprocess.run(command, cwd=source, check=True, timeout=3600, stdout=output,
                       stderr=subprocess.STDOUT, env={**os.environ, 'TMPDIR': str(build.parent)})
    serial = (build / 'test.log').read_text(encoding='utf-8', errors='replace')
    cases = ('socket_and_packet_final_frees', 'last_clone_releases_shared_head_and_pair',
             'timewait_outlives_the_connected_socket', 'tcp_timewait_capacity_precedes_allocation',
             'tcp_send_capacity_precedes_allocation',
             'loopback_send_uses_prepaid_buffers')
    if machine == 'q35':
        cases += ('virtio_xmit_releases_tracked_frame', 'virtio_receive_page_survives_driver_removal')
    cases += ('packet_list_releases_full_and_partial_bulk', 'napi_cache_retains_header_until_slab_bulk_free')
    cases += ('fragment_page_outlives_receive_cache', 'fragment_page_outlives_packet_clones')
    cases += ('dns_reply_outlives_resolver_socket',)
    if machine != 'q35':
        cases += ('userspace_tcp_fd_outlives_close', 'userspace_tcp_active_close_waits_for_timewait')
        cases += ('userspace_tcp_inode_outlives_file', 'userspace_tcp_refuses_partial_file_budget')
        cases += ('userspace_dns_reply_outlives_file',)
        cases += ('userspace_provider_retires_after_final_free',)
        cases += ('userspace_provider_dns_fallback_shares_owner',)
        cases += ('userspace_provider_dns_cache', 'userspace_provider_dns_address_denied',
                  'userspace_provider_dns_alias')
        cases += ('userspace_provider_tls12_retires', 'userspace_provider_tls13_retires',
                  'userspace_provider_tls_name_denied', 'userspace_provider_tls_issuer_denied')
        cases += ('userspace_provider_tls12_maximum_chain', 'userspace_provider_tls13_maximum_chain')
        cases += ('userspace_provider_tls12_missing_notify', 'userspace_provider_tls13_partial_record')
        cases += ('userspace_provider_cancel_before_connect', 'userspace_provider_cancel_after_write')
        cases += ('userspace_provider_named_tls12', 'userspace_provider_named_tls13',
                  'userspace_provider_alias_certificate_denied', 'userspace_provider_named_address_denied')
        cases += ('userspace_provider_cancel_tls12', 'userspace_provider_cancel_tls13')
        cases += ('userspace_provider_slot_reuse', 'userspace_provider_broker_session')
        cases += ('userspace_provider_broker_tls',)
    if 'ok 1 lsf-stream-lifetime' not in serial or any(
            'ok ' + str(index) + ' ' + case not in serial for index, case in enumerate(cases, 1)):
        raise ValueError('Linux did not report every TCP allocation and lifetime case')
    if machine != 'q35':
        for marker, baseline in [('LSFCANCEL', 'cancelledBaselineBytes'), ('LSFBROKER', 'brokerBaselineBytes'),
                                 ('LSFCRYPTCANCEL', 'tlsCancelledBaselineBytes'), ('LSFCRYPT', 'tlsBrokerBaselineBytes')]:
            sample, = re.findall(marker + r' (\d{1,10}) (\d{1,10}) (\d{1,10}) (\d{1,10})\b', serial)
            print(json.dumps(dict(zip((baseline, 'chargedBytes', 'pendingBytes', 'finalFrees'),
                                      map(int, sample), strict=True))))
        for line in serial.splitlines():
            reuse = re.search(r'LSFREUSE (\d) (\d{1,20}) (\d{1,10}) (\d{1,10})\b', line)
            if reuse:
                print(json.dumps(dict(zip(('reuseRound', 'ownerGeneration', 'pendingBytes', 'finalFrees'),
                                          map(int, reuse.groups()), strict=True))))
            match = re.search(r'LSFMEM (provider[a-z0-9-]{0,32})' + r' (\d{1,10})' * 7 + r'\b', line)
            if match:
                print(json.dumps(dict(zip(('case', 'stackResidentBytes', 'rootsPeakBytes', 'tlsPeakBytes',
                                           'dnsPeakBytes', 'pendingBytes', 'finalFrees', 'priorDnsFrees'),
                                          (match[1], *map(int, match.groups()[1:])), strict=True))))
    return kernel(build, machine)


def package(source, build, log, archive, *, machine='uml'):
    with tarfile.open(archive, 'x:gz', compresslevel=4, dereference=True) as tar:
        for path, name in ((kernel(build, machine), kernel(build, machine).name), (build / '.config', 'kernel.config'),
                (build / 'test.log', 'boot.log'), (log, 'kunit.log'),
                (source / 'COPYING', 'COPYING'), (source / 'LICENSES', 'LICENSES'),
                (MATERIALS / 'admission.h', 'overlay/admission.h'),
                (SUITE, 'overlay/kunit'), (MATERIALS / 'lineage.h', 'overlay/lineage.h'),
                *((MATERIALS / name, 'overlay/' + name) for name in FACTORY),
                (source / 'net/core/factory-stream-operations.c', 'compiled/net/core/factory-stream-operations.c'),
                (PROTOCOL, PROTOCOL.relative_to(ROOT).as_posix()),
                (PROTOCOL.with_name('dns_packets.rs'), PROTOCOL.with_name('dns_packets.rs').relative_to(ROOT).as_posix()),
                (ROOT / 'crates/latent-network/src', 'crates/latent-network/src'),
                (SUITE / 'provider-dns.rs', (SUITE / 'provider-dns.rs').relative_to(ROOT).as_posix()),
                (TLS_PROFILE, TLS_PROFILE.relative_to(ROOT).as_posix()),
                (TLS_PROFILE.with_name('trust.rs'), TLS_PROFILE.with_name('trust.rs').relative_to(ROOT).as_posix()),
                (ROOT / 'crates/latent-protected-files/src', 'crates/latent-protected-files/src'),
                (TLS_PROFILE.with_name('driver.rs'), TLS_PROFILE.with_name('driver.rs').relative_to(ROOT).as_posix()),
                (TLS_IDENTITY, TLS_IDENTITY.relative_to(ROOT).as_posix()),
                (ROOT / 'Cargo.lock', 'Cargo.lock'),
                (SUITE / 'provider-tls.rs', (SUITE / 'provider-tls.rs').relative_to(ROOT).as_posix()),
                (SUITE / 'provider-heap.rs', (SUITE / 'provider-heap.rs').relative_to(ROOT).as_posix()),
                (SUITE / 'provider-client.rs', (SUITE / 'provider-client.rs').relative_to(ROOT).as_posix()),
                (ROOT / 'rust-toolchain.toml', 'rust-toolchain.toml'),
                (MATERIALS / 'maintained-source-6.12.113.json', 'overlay/maintained-source-6.12.113.json')):
            tar.add(path, arcname=name)
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--linux-archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--machine', choices=('uml', 'x86', 'q35'), default='uml')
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
    run(source, build, log, args.jobs, machine=args.machine)
    archive = output / ('linux-' + info['version'] + '-stream-lifetime-' + args.machine + '.tar.gz')
    print(package(source, build, log, archive, machine=args.machine))


if __name__ == '__main__':
    main()
