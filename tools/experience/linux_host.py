"""Run a single installed guest against a fresh unprivileged Ubuntu home on ext4."""
from contextlib import contextmanager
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


def image_files(image, scratch):
    """Reuse the pinned OS without installing a package on the runner."""
    root = scratch / 'prerequisites'
    if root.exists():
        if not root.is_dir() or root.is_symlink():
            raise ValueError('invalid prerequisites root')
        return root
    root.mkdir(mode=0o700)
    cid = command('docker', 'create', image, '/usr/bin/true')
    if not re.fullmatch(r'[0-9a-f]{64}', cid):
        raise ValueError('missing prerequisites image')
    try:
        for directory in ('usr', 'etc'):
            command('docker', 'cp', f'{cid}:/{directory}', root, deadline=300)
    finally:
        subprocess.run(['docker', 'rm', '--volumes', cid], check=True, timeout=90)
    # Bind targets under the read-only OS must already exist.
    (root / 'usr/bin/git').touch(exist_ok=False)
    (root / 'usr/lib/git-core').mkdir()
    resolver = root / 'etc/resolv.conf'
    if resolver.is_symlink():
        resolver.unlink()
    if not resolver.exists():
        resolver.touch(exist_ok=False)
    if not resolver.is_file():
        raise ValueError('invalid resolver mount target')
    return root


# SHA-256 of usr/bin/bwrap from the amd64 deb in qualification-ubuntu.lock.
# The same executable starts both the user session and the compiler sandbox.
BWRAP_SHA256 = 'e318903862396f96de3df57264e0158682b952fd3fb53ac23d876413e7b30f71'
WORKFLOW = 'KirilsTurkins/latent-service-fabric/.github/workflows/developer-packaged-qualification.yml'


def hosted_profile(launcher, environment):
    """Allow user namespaces only for this job's private copy of Bubblewrap."""
    required = {'GITHUB_ACTIONS': 'true', 'RUNNER_ENVIRONMENT': 'github-hosted',
                'GITHUB_EVENT_NAME': 'workflow_dispatch', 'RUNNER_OS': 'Linux',
                'GITHUB_WORKFLOW_REF': WORKFLOW + '@refs/heads/development',
                'RUNNER_TEMP': '/home/runner/work/_temp'}
    if any(environment.get(k) != v for k, v in required.items()):
        raise ValueError('namespace preparation requires the hosted development qualification job')
    # No patterns, aliases, policy fragments or user-provided filenames.
    match = re.fullmatch(r'/home/runner/work/_temp/tmp([a-z0-9_]{8})/prerequisites/usr/bin/bwrap', launcher)
    if not match:
        raise ValueError('unexpected qualification launcher path')
    return (f'abi <abi/4.0>,\nprofile lsf-qa-{match[1]} {launcher} flags=(default_allow) {{\n'
            '  userns,\n}\n').encode('ascii')


@contextmanager
def compiler_namespaces(root):
    """Use Ubuntu's per-application userns rule on the disposable hosted VM."""
    restriction = Path('/proc/sys/kernel/apparmor_restrict_unprivileged_userns')
    if not restriction.exists() or restriction.read_text().strip() == '0':
        yield
        return
    launcher = root / 'usr/bin/bwrap'
    profile = hosted_profile(str(launcher), os.environ)
    info = launcher.lstat()
    if (launcher.resolve(strict=True) != launcher or not launcher.is_file() or info.st_nlink != 1
            or info.st_mode & 0o6022 or info.st_size > 262144
            or hashlib.sha256(launcher.read_bytes()).hexdigest() != BWRAP_SHA256):
        raise ValueError('unexpected qualification launcher binary')

    def policy(action):
        # No worker credentials, interactive password, persistent profile,
        # global sysctl change or replacement of an existing profile.
        subprocess.run(['/usr/bin/sudo', '-n', '/usr/sbin/apparmor_parser', '--skip-cache', action],
                       cwd='/', env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'}, input=profile,
                       check=True, timeout=30)

    policy('--add')
    try:
        yield
    finally:
        policy('--remove')


def isolated_launch(root, mounts, home, *, offline):
    """C dependencies require a second, compiler-owned namespace sandbox."""
    uid, user = ('23002', 'lsfremote') if offline else ('23001', 'lsfqa')
    guest = '/home/' + user
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': guest, 'LANG': 'C.UTF-8', 'USER': user}
    # Start with a closed environment. Keep the token out of argv and out
    # of the disconnected recipient entirely.
    if not offline:
        env['GH_TOKEN'] = os.environ['GH_TOKEN']
    launcher = root / 'usr/bin/bwrap'
    cmd = ['/usr/bin/prlimit', '--nproc=2048:2048', '--', launcher, '--die-with-parent', '--new-session',
           '--unshare-all', '--unshare-user', '--uid', uid, '--gid', uid, '--cap-drop', 'ALL',
           '--ro-bind', root / 'usr', '/usr', '--ro-bind', root / 'etc', '/etc',
           '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
           '--symlink', 'usr/lib64', '/lib64', '--symlink', 'usr/sbin', '/sbin',
           '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--tmpfs', '/run',
           '--dir', '/home', '--bind', home, guest, '--chdir', guest]
    if not offline:
        cmd.extend(['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf'])
    for source, target in mounts:
        cmd.extend(['--ro-bind', source, target])
    return [*cmd, '--remount-ro', '/', '--'], env


@contextmanager
def run_host(image, mounts, scratch, language, mode=None, *, performance=False):
    """Each run sees a fresh home. Copy only its report and named transfers."""
    offline = mode == 'offline'
    guest = '/home/lsfremote' if mode else '/home/lsfqa'
    timeout = 2700 if mode else 3 * 3600
    probe = ['/usr/local/bin/python3.13', '-I', '-B', '/probe/experience.pyz',
             '--work', 'independent' if mode else 'first-use', '--output', 'report', '--language', language]
    if performance:
        if mode:
            raise ValueError('the paired workload owns both installations')
        timeout = 320 * 60
        part = 'guests' if os.environ.get('LSF_GUEST_COMPARISON') == 'true' else 'performance'
        probe.extend(['--part', part])
    if mode:
        probe.extend(['--receive', mode])
    if language == 'c' and (not mode or offline):
        # Docker's default syscall filter cannot run the inner C compiler
        # sandbox. Keep that filter intact on the other legs and use a
        # rootless mount, PID and user namespace here. Never run privileged.
        root = image_files(image, scratch)
        with tempfile.TemporaryDirectory(dir=scratch) as fresh, compiler_namespaces(root):
            home = Path(fresh)
            prefix, env = isolated_launch(root, mounts, home, offline=offline)
            # Refuse an unsupported kernel before any download or compilation.
            subprocess.run([*prefix, '/usr/bin/bwrap', '--unshare-all', '--ro-bind', '/usr', '/usr',
                            '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
                            '--', '/usr/bin/true'], check=True, timeout=30,
                           env={key: value for key, value in env.items() if key != 'GH_TOKEN'})
            completed = subprocess.run([*prefix, *probe], timeout=timeout, env=env)

            def copy(name, output):
                path = home / name
                if (not path.is_relative_to(home) or path.resolve(strict=True) != path
                        or not path.is_file() or path.stat().st_nlink != 1):
                    raise ValueError('invalid named host output')
                shutil.copyfile(path, output)

            yield completed, copy
        return
    uid = '23002' if mode else '23001'
    network = ['--network', 'none'] if offline else ['--env', 'GH_TOKEN']
    flags = [opt for src, dst in mounts for opt in ('--mount', f'type=bind,src={src},dst={dst},readonly')]
    cid = command('docker', 'create', '--init', '--user', f'{uid}:{uid}', '--workdir', guest,
                  '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--pids-limit', '2048',
                  '--mount', 'type=volume,dst=/home', *flags, *network, '--env', 'HOME=' + guest, image, *probe)
    if not re.fullmatch(r'[0-9a-f]{64}', cid):
        raise ValueError('missing isolated application container')
    try:
        storage = json.loads(command('docker', 'inspect', '--format', '{{json .Mounts}}', cid))
        volume, = (m for m in storage if m['Destination'] == '/home')
        if volume.get('Type') != 'volume' or volume.get('Driver') != 'local' or not volume.get('RW'):
            raise ValueError('local home volume required')
        completed = subprocess.run(['docker', 'start', '--attach', cid], timeout=timeout)

        def copy(name, output):
            command('docker', 'cp', f'{cid}:{guest}/{name}', output, deadline=300)

        yield completed, copy
    finally:
        subprocess.run(['docker', 'rm', '--force', '--volumes', cid], check=True, timeout=90)


def recipient(image, mounts, mode, transfer, expected, scratch, language):
    """Use a new home and a different UID. Only the offline leg sees donor products."""
    mounts = list(mounts)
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
        mounts.append((transfer, '/transfer.tar'))
    if mode == 'online' and language == 'c':
        for name in ('delivery.tar', 'receipts.json'):
            mounts.append((scratch / name, '/' + name))
    with run_host(image, mounts, scratch, language, mode) as (completed, copy):
        path = scratch / (mode + '.json')
        copy('report/application.json', path)
        report = json.loads(path.read_bytes())
        if completed.returncode or not report.get('completed') or report['received']['mode'] != mode:
            raise ValueError('fresh recipient failed')
        return report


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
        # Provide Git and its local plumbing for clone and history checks
        # without exposing the runner's compilers or source tree.
        mounts = [(support, '/probe'), ('/usr/bin/git', '/usr/bin/git'), ('/usr/lib/git-core', '/usr/lib/git-core')]
        performance = os.environ.get('LSF_PAIRED_INSTALLS') == 'true'
        with run_host(image, mounts, context, language, performance=performance) as (completed, copy):
            copy('report/application.json', results / 'application.json')
            result = json.loads((results / 'application.json').read_bytes())
            if completed.returncode or not result.get('completed'):
                raise ValueError('installed Linux application schedule failed')
            if performance:
                if not result.get('comparison'):
                    raise ValueError('missing paired observations')
                return
            if language == 'c':
                for name in ('delivery.tar', 'receipts.json'):
                    path = context / name
                    copy(f'first-use/{name}', path)
                    if path.is_symlink() or not path.is_file():
                        raise ValueError('invalid delivery inputs')
                    with path.open('rb') as raw:
                        actual = {'bytes': path.stat().st_size, 'sha256': hashlib.file_digest(raw, 'sha256').hexdigest()}
                    if actual != result['handoff'][path.stem]:
                        raise ValueError('delivery input changed')
                    path.chmod(0o644)
            for mode in ('online', 'offline'):
                copy(f'first-use/{mode}.tar', context / (mode + '.tar'))
        # Destroy the donor home before either consumer sees its export.
        result['completed'] = False
        result['recipients'] = {}
        output = results / 'application.json'
        output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8')
        for mode in ('online', 'offline'):
            report = recipient(image, mounts, mode, context / (mode + '.tar'), result['transfer'][mode], context, language)
            if (report['source'], report['version']) != (result['source'], result['version']):
                raise ValueError('different recipient toolkit')
            if mode == 'online' and language == 'c' and report['delivery']['packages'] != result['handoff']['packages']:
                raise ValueError('received different application artifacts')
            result['recipients'][mode] = report
        if language == 'c':
            client = recipient(image, mounts, 'client', None, None, context, language)
            if (client['source'], client['version']) != (result['source'], result['version']):
                raise ValueError('client toolkit drift')
            result['recipients']['client'] = client
        result['completed'] = True
        output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8')


if __name__ == '__main__':
    main(sys.argv[1])
