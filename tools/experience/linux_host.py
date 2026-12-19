"""Run a single installed guest against a fresh unprivileged Ubuntu home on ext4."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile


def command(*args, deadline=60):
    return subprocess.check_output(args, timeout=deadline, text=True).strip()


def recipient(image, flags, mode, transfer, expected, scratch, language):
    """Use a new volume and a different UID. Only the offline leg sees donor products."""
    network = ['--network', 'none'] if mode == 'offline' else ['--env', 'GH_TOKEN']
    if mode == 'client':
        if transfer is not None or expected is not None:
            raise ValueError('client-only host must start without donor inputs')
    else:
        if mode not in ('online', 'offline') or not transfer.is_file() or transfer.is_symlink():
            raise ValueError('invalid test handoff')
        with transfer.open('rb') as raw:
            if expected['sha256'] != hashlib.file_digest(raw, 'sha256').hexdigest() or expected['bytes'] != transfer.stat().st_size:
                raise ValueError('test handoff changed')
        transfer.chmod(0o644)
        network.extend(['--mount', f'type=bind,src={transfer},dst=/transfer.tar,readonly'])
    if mode == 'online' and language == 'c':
        for name in ('delivery.tar', 'receipts.json'):
            network.extend(['--mount', f'type=bind,src={scratch / name},dst=/{name},readonly'])
    cid = command('docker', 'create', '--init', '--user', '23002:23002', '--workdir', '/home/lsfremote',
                  '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--pids-limit', '2048',
                  '--mount', 'type=volume,dst=/home', *flags, *network, '--env', 'HOME=/home/lsfremote',
                  image, '/usr/local/bin/python3.13', '-I', '-B', '/probe/experience.pyz',
                  '--work', 'independent', '--output', 'report', '--language', language, '--receive', mode)
    if not re.fullmatch(r'[0-9a-f]{64}', cid):
        raise ValueError('missing isolated recipient')
    try:
        completed = subprocess.run(['docker', 'start', '--attach', cid], timeout=2700)
        path = scratch / (mode + '.json')
        command('docker', 'cp', f'{cid}:/home/lsfremote/report/application.json', path)
        report = json.loads(path.read_bytes())
        if completed.returncode or not report.get('completed') or report['received']['mode'] != mode:
            raise ValueError('fresh recipient failed')
        return report
    finally:
        subprocess.run(['docker', 'rm', '--force', '--volumes', cid], check=True, timeout=90)


def main(language):
    if language not in ('c', 'typescript', 'rust', 'dotnet', 'java', 'go') or os.getuid() == 0:
        raise ValueError('ordinary Ubuntu runner and selected language required')
    parent = Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    support = parent / 'packaged-support'
    results = parent / 'experience-results'
    results.mkdir(mode=0o700)
    selected = json.loads((support / 'selection.json').read_bytes())
    if not (selected['independentPolicyApproved'] is True and selected['consentProvisionAndInstall'] is True
            and selected['conductorSourceCommit'] == os.environ['GITHUB_SHA']):
        raise ValueError('approval missing for the selected probe')
    shutil.copyfile(support / 'gh-linux', support / 'gh')
    (support / 'gh').chmod(0o755)
    with tempfile.TemporaryDirectory(dir=parent) as scratch:
        # Use the same signed OS closure as the packaged SSH schedule. The last
        # image stage contains the old conductor and is deliberately not built.
        context = Path(scratch)
        for source, target in [('qualification.Dockerfile', 'Dockerfile'),
                               ('qualification-ubuntu.lock', 'ubuntu-packages.lock'),
                               ('install-ubuntu-packages.sh', 'install-ubuntu-packages.sh')]:
            shutil.copyfile(support / source, context / target)
        iid = context / 'image-id'
        subprocess.run(['docker', 'build', '--target', 'prerequisites', '--iidfile', iid,
                        context], timeout=1100, check=True)
        image = iid.read_text('ascii').strip()
        if not re.fullmatch(r'sha256:[a-f0-9]{64}', image):
            raise ValueError('missing qualification image')
        # Git is used only by the outside measurement process. Supply the two
        # Ubuntu binaries and local plumbing without mounting the host toolchain.
        mounts = [(support, '/probe'), ('/usr/bin/git', '/usr/bin/git'), ('/usr/lib/git-core', '/usr/lib/git-core')]
        flags = [opt for src, dst in mounts for opt in ('--mount', f'type=bind,src={src},dst={dst},readonly')]
        cid = command('docker', 'create', '--init', '--user', '23001:23001', '--workdir', '/home/lsfqa',
                      '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--pids-limit', '2048',
                      '--mount', 'type=volume,dst=/home', *flags, '--env', 'GH_TOKEN', '--env', 'HOME=/home/lsfqa',
                      image, '/usr/local/bin/python3.13', '-I', '-B', '/probe/experience.pyz',
                      '--work', 'first-use', '--output', 'report', '--language', language)
        if not re.fullmatch(r'[0-9a-f]{64}', cid):
            raise ValueError('missing isolated application container')
        try:
            # Read just the mount inventory. Never print container environment.
            storage = json.loads(command('docker', 'inspect', '--format', '{{json .Mounts}}', cid))
            home, = (m for m in storage if m['Destination'] == '/home')
            if home.get('Type') != 'volume' or home.get('Driver') != 'local' or not home.get('RW'):
                raise ValueError('local home volume required')
            completed = subprocess.run(['docker', 'start', '--attach', cid], timeout=3 * 3600)
            command('docker', 'cp', f'{cid}:/home/lsfqa/report/application.json', results / 'application.json')
            result = json.loads((results / 'application.json').read_bytes())
            if completed.returncode or not result.get('completed'):
                raise ValueError('installed Linux application schedule failed')
            if language == 'c':
                for name in ('delivery.tar', 'receipts.json'):
                    path = context / name
                    command('docker', 'cp', f'{cid}:/home/lsfqa/first-use/{name}', path, deadline=120)
                    if path.is_symlink() or not path.is_file():
                        raise ValueError('invalid delivery inputs')
                    with path.open('rb') as raw:
                        actual = {'bytes': path.stat().st_size, 'sha256': hashlib.file_digest(raw, 'sha256').hexdigest()}
                    if actual != result['handoff'][path.stem]:
                        raise ValueError('delivery input changed')
                    path.chmod(0o644)
            for mode in ('online', 'offline'):
                command('docker', 'cp', f'{cid}:/home/lsfqa/first-use/{mode}.tar', context / (mode + '.tar'), deadline=300)
        finally:
            subprocess.run(['docker', 'rm', '--force', '--volumes', cid], check=True, timeout=90)
        # Destroy the donor volume before either consumer sees its export.
        result['completed'] = False
        result['recipients'] = {}
        output = results / 'application.json'
        output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8')
        for mode in ('online', 'offline'):
            report = recipient(image, flags, mode, context / (mode + '.tar'), result['transfer'][mode], context, language)
            if (report['source'], report['version']) != (result['source'], result['version']):
                raise ValueError('different recipient toolkit')
            if mode == 'online' and language == 'c' and report['delivery']['packages'] != result['handoff']['packages']:
                raise ValueError('received different application artifacts')
            result['recipients'][mode] = report
        if language == 'c':
            client = recipient(image, flags, 'client', None, None, context, language)
            if (client['source'], client['version']) != (result['source'], result['version']):
                raise ValueError('client toolkit drift')
            result['recipients']['client'] = client
        result['completed'] = True
        output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8')


if __name__ == '__main__':
    main(sys.argv[1])
