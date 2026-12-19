"""Run a single installed guest against a fresh unprivileged Ubuntu home on ext4."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile


def command(*args, deadline=60):
    return subprocess.check_output(args, timeout=deadline, text=True).strip()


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
        finally:
            subprocess.run(['docker', 'rm', '--force', '--volumes', cid], check=True, timeout=90)


if __name__ == '__main__':
    main(sys.argv[1])
