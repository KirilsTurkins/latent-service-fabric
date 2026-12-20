"""Guided native installation. Verification and lifecycle stay in lsf-install."""
from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

from tools.dev_workflow.public_options import Parser
from tools.dev_workflow import bundle, candidate_release, node_output, paths, state
from tools.dev_workflow.common import DevError, decode, digest, encode, require
from tools.native_runtime import verify

LOCAL = 'local-experimental-v1'
EXTERNAL = 'external-capsule-v1'


def parser():
    command = Parser(prog='lsf server')
    command.add_argument('action', choices=('plan', 'verify', 'install', 'evaluate', 'serve', 'status',
                                           'readiness', 'remove', 'purge'))
    where = command.add_mutually_exclusive_group()
    where.add_argument('--system', action='store_true', help='operate on the persistent systemd service')
    where.add_argument('--directory', type=Path, help='dedicated rootless evaluation directory')
    command.add_argument('--port', type=int, default=50051)
    command.add_argument('--profile', choices=(LOCAL, EXTERNAL))
    command.add_argument('--trust-policy', type=Path)
    command.add_argument('--apply', action='store_true')
    command.add_argument('--resume', action='store_true')
    command.add_argument('--start', action='store_true')
    command.add_argument('--enable', action='store_true')
    command.add_argument('--upgrade', action='store_true')
    command.add_argument('--expect-transition-sha256')
    command.add_argument('--approve-compiler-sha256')
    command.add_argument('--confirm-installation')
    command.add_argument('--approve', action='append', default=[])
    command.add_argument('--no-prompt', action='store_true')
    command.add_argument('--offline', action='store_true')
    command.add_argument('--json', action='store_true')
    return command


def plan(args, store, version):
    require(sys.platform == 'linux', 'native-server-requires-linux-x86-64')
    require(1024 <= args.port <= 65535, 'choose-an-unprivileged-port')
    require(not args.system or args.action not in ('evaluate', 'serve'), 'evaluation-is-rootless-only')
    require(args.system or not (args.start or args.enable), 'only-a-system-service-can-start-or-enable-at-install')
    location = Path('/opt/lsf') if args.system else (args.directory or store / 'evaluation').absolute()
    paths.absolute(location)
    profile = args.profile or (EXTERNAL if args.system else LOCAL)
    require(profile == LOCAL or args.system, 'external-profile-requires-a-system-service')
    require(not args.system or profile == EXTERNAL, 'persistent-service-requires-external-admission')
    require(not args.system or not args.directory, 'separate-system-and-evaluation-installations')
    services = ('/etc/systemd/system/lsf.service', '/etc/lsf', '/var/lib/lsf', '/var/cache/lsf')
    present = os.path.lexists(location / 'installed.json')
    partial = os.path.lexists(location / 'transaction.json')
    blocked = []
    if args.system and not Path('/run/systemd/system').is_dir():
        blocked.append('systemd is unavailable')
    if not present and not partial:
        if os.path.lexists(location) or (args.system and any(os.path.lexists(p) for p in services)):
            blocked.append('an existing unowned installation or directory is present')
        with socket.socket() as test:
            try:
                test.bind(('127.0.0.1', args.port))
            except OSError:
                blocked.append('the selected loopback port is occupied')
    if not args.system and os.geteuid() == 0:
        blocked.append('run evaluation as an ordinary Linux user')
    if args.system and not args.trust_policy and not present:
        blocked.append('an operator-owned external admission policy is required')
    if partial and not args.resume:
        blocked.append('inspect the previous install and repeat with --resume')
    disks = shutil.disk_usage(next(x for x in (location, *location.parents) if x.is_dir()))
    return {'version': version, 'location': str(location), 'profile': profile,
            'privilege': 'system administrator' if args.system else 'current unprivileged user',
            'bind': '127.0.0.1:' + str(args.port), 'data': '/var/lib/lsf' if args.system else str(location / 'data'),
            'owner': 'lsf' if args.system else 'current user', 'freeBytes': disks.free,
            'changes': list(services) if args.system else ['private foreground installation'],
            'systemd': {'start': args.start, 'enable': args.enable} if args.system else None,
            'backup': 'Back up retained data, identity and operator policy separately before replacement.',
            'installed': present, 'interrupted': partial, 'blocked': blocked, 'stateful': False,
            'assets': sorted(candidate_release.file_limits(version)['native'])}


def authenticate(directory, meta, verifier, starter, commit):
    version = meta['version']
    with zipfile.ZipFile(starter) as archive:
        roots = archive.read('trusted_root.jsonl')
    require(roots == paths.read(directory, 'trusted_root.jsonl', 262144), 'native-trust-root-changed')
    policy = {'schemaVersion': 'latent.native-publisher-policy.v1', 'repository': bundle.REPOSITORY,
              'version': version, 'sourceCommit': commit, 'sourceRef': 'refs/tags/' + version,
              'purpose': 'release', 'workflow': verify.RELEASE_WORKFLOW}
    require(decode(paths.read(directory, 'publisher.json')) == policy, 'different-native-publisher')
    trust = verify.PublisherTrust(directory / 'publisher.json', directory / 'trusted_root.jsonl', verifier)
    with verify.release(directory / 'release', version, trust) as signed:
        return signed.metadata


def acquire(store, meta, verifier, starter, tag_identity):
    from tools import dev_candidate
    destination = store / 'native-server'
    if destination.exists():
        paths.private_root(destination)
        return destination
    with tempfile.TemporaryDirectory(prefix='.server-', dir=store) as work:
        staging = Path(work) / 'new'
        paths.new_directory(staging)
        version = meta['version']
        commit = tag_identity(verifier, staging, version)
        policy = {'schemaVersion': 'latent.native-publisher-policy.v1', 'repository': bundle.REPOSITORY,
                  'version': version, 'sourceCommit': commit, 'sourceRef': 'refs/tags/' + version,
                  'purpose': 'release', 'workflow': verify.RELEASE_WORKFLOW}
        with zipfile.ZipFile(starter) as archive:
            paths.write_new(staging / 'trusted_root.jsonl', archive.read('trusted_root.jsonl'))
        paths.write_new(staging / 'publisher.json', encode(policy))
        assets = staging / 'release'
        paths.new_directory(assets)
        release_meta = decode(dev_candidate.gh(verifier, staging, 'release', 'view', version, '--repo',
            bundle.REPOSITORY, '--json', 'tagName,isDraft,assets'), 2 * 1024 * 1024)
        require(not release_meta['isDraft'] and release_meta['tagName'] == version, 'published-release-required')
        catalog = {item['name']: item for item in release_meta['assets']}
        candidate_release.fetch(lambda cwd, *args, **kw: dev_candidate.gh(verifier, cwd, *args, **kw),
                                assets, version, catalog, candidate_release.file_limits(version)['native'])
        authenticate(staging, meta, verifier, starter, commit)
        paths.publish_directory(staging, destination, 'concurrent-native-installation')
    return destination


def command(argv, *, timeout=120, uncertain=False):
    from tools.dev_workflow import process
    result = process.run([str(a) for a in argv], Path('/'), env=process.environment(),
                         maximum=1048576, timeout=timeout)
    if result.returncode:
        # Never pass installer or management stderr through to a support export.
        code = 'native-action-failed-check-installation-and-readiness'
        try:
            diagnostic = decode(result.stderr).get('diagnostic', '')
            if diagnostic and all(c.isascii() and (c.isalnum() or c == '-') for c in diagnostic):
                code = diagnostic[:180]
        except (ValueError, AttributeError):
            pass
        raise DevError(code, uncertain=uncertain)
    return decode(result.stdout, 1048576)


def sample(home: Path, prefix: Path):
    """The example is intentionally confined to an owned, rootless fresh install."""
    executable = prefix / 'current/bin/latent'
    example = prefix / 'current/examples/echo'
    client = [executable, '--config', prefix / 'config/client/client.json', '--output', 'json']
    state_file = 'example.json'
    journal = state.load(home, state_file) if (home / state_file).exists() else {}
    require(not journal.get('pending'), 'inspect-original-example-operation-before-retry')
    require(journal, 'sample-requires-a-fresh-evaluation')
    if not journal.get('deployed'):
        publisher, deployer = 'eval-publish-' + secrets.token_hex(8), 'eval-deploy-' + secrets.token_hex(8)
        state.atomic(home, state_file, {**journal, 'pending': publisher})
        result = command([*client, 'release', 'publish', '--manifest', example / 'capsule.json',
                          '--component', example / 'echo-capsule.wasm', '--contracts', example / 'contracts.json',
                          '--operation-id', publisher, '--expected-generation', '0'], uncertain=True)
        release = result['data']['release']
        deployment = decode((example / 'deployment.json').read_bytes())
        deployment['spec'].update(release=release['digest'], publication=release['publication']['id'])
        state.atomic(home, 'deployment.json', deployment)
        state.atomic(home, state_file, {**journal, 'publication': publisher, 'pending': deployer})
        command([*client, 'deployment', 'apply', home / 'deployment.json', '--expected-generation', '0',
                 '--expected-state-version', '0', '--operation-id', deployer], uncertain=True)
        journal.update(deployed=deployer, publication=publisher)
        state.atomic(home, state_file, journal)
    activation = 'eval-' + secrets.token_hex(12)
    state.atomic(home, state_file, {**journal, 'pending': activation})
    response = command([*client, 'invoke', '--service', 'examples/echo', '--contract', 'examples:echo/api@0.1.0',
                        '--function', 'echo', '--input', example / 'input.json', '--activation-id', activation,
                        '--cpu-fuel', '1000000', '--memory-bytes', '4194304', '--log-bytes', '16384',
                        '--wall-time-ms', '5000', '--rpc-timeout-ms', '5000'], uncertain=True)
    require(response['category'] == 'success' and response['data']['activationId'] == activation, 'sample-invocation-failed')
    state.atomic(home, state_file, {**journal, 'last': activation})
    return {'activation': activation, 'category': response['category'],
            'release': response['data']['resolvedRevision']['releaseDigest']}


def require_foreground(prefix):
    """Refuse a rootless probe when the retained node no longer owns its run lock."""
    from tools.native_runtime import files
    from tools.native_runtime.common import InstallError
    try:
        with files.lock(prefix / 'run.lock', timeout=0, create=False):
            pass
    except FileNotFoundError:
        pass
    except InstallError as error:
        if str(error) == 'installation-busy':
            return
        raise
    raise DevError('no-foreground-node-running')


def evaluate(home, prefix, installer, where, *, on_serve=None):
    config = decode(paths.read(prefix / 'config', 'node.json'))
    node_output.check_port(config['bind'])
    child = subprocess.Popen([*installer, 'run-local', *where], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             cwd='/', env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}, start_new_session=True)
    output = None
    try:
        # run-local replaces itself with latentd. Only that child's stdout
        # can confirm the configured endpoint, even if the port changed hands.
        output = node_output.NodeOutput(child, None)
        output.bound(config, lambda: child.poll() is not None, time.monotonic() + 40)
        result = command([*installer, 'readiness', *where], timeout=45)
        require(child.poll() is None and result.get('authenticated') and result.get('activationReady'),
                'native-node-not-ready')
        if on_serve is not None:
            # run-local holds run.lock across exec. Release the launcher's
            # startup lock so another terminal can inspect the live node.
            on_serve()
            print('Authenticated local node ready. Press Ctrl+C to stop the foreground process.', flush=True)
            require(child.wait() == 0, 'local-node-stopped-unexpectedly')
        else:
            result['example'] = sample(home, prefix)
        return result
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGTERM)
        try:
            child.wait(timeout=45)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise DevError('owned-node-did-not-drain-inspect-data', uncertain=True)
        finally:
            if output is not None:
                output.finish()
            child.stdout.close()
            child.stderr.close()


def run(argv, store, meta, starter, verifier, tag_identity, agree, report):
    args = parser().parse_args(argv)
    version = meta['version']
    require(meta['mode'] == 'release', 'a-developer-node-cannot-install-a-release-server')
    overview = plan(args, store, version)
    prefix = Path(overview['location'])
    system = args.system
    where = ['--system'] if system else ['--directory', str(prefix)]
    if args.action == 'plan' or args.action in ('install', 'remove', 'purge') and not args.apply:
        report(args.json, **overview, action=args.action, download='native release only',
               estimatedBytes=meta.get('bytesByRole', {}).get('native'))
        return 0
    if system:
        require(os.geteuid() == 0, 'review-server-plan-and-run-as-an-authorized-administrator')
    else:
        require(os.geteuid() != 0, 'ordinary-user-required')
    if args.action in ('evaluate', 'install'):
        require(not overview['blocked'], 'server-prerequisite-failed-run-lsf-server-plan')
    available = os.path.lexists(store / 'native-server')
    require(available or not args.offline, 'offline-server-archive-missing')
    if not available:
        if not agree({'version': version, 'language': 'native server', 'backend': 'linux',
                      'roles': ['native release'], 'bundleBytes': meta.get('bytesByRole', {}).get('native', 0)}, argv):
            return 4
        if not store.parent.exists():
            paths.new_directory(store.parent)
        if not store.exists():
            paths.new_directory(store)
    paths.private_root(store)
    identity = digest(encode([str(prefix), system]))[7:]
    with ExitStack() as startup:
        startup.enter_context(state.lock(store, 'server-' + identity + '.lock'))
        folder = acquire(store, meta, verifier, starter, tag_identity)
        commit = decode(paths.read(folder, 'publisher.json'))['sourceCommit']
        metadata = authenticate(folder, meta, verifier, starter, commit)
        installer = [sys.executable, '-I', '-B', str(folder / 'release/lsf-install.pyz')]
        release = ['--version', version, '--release-directory', folder / 'release', '--publisher-policy',
                   folder / 'publisher.json', '--trusted-root', folder / 'trusted_root.jsonl', '--verifier', verifier]
        if args.action == 'verify':
            return output(report, args, command([*installer, 'verify', *release,
                                                *(where if overview['installed'] else [])]))
        home = store / ('evaluation-' + identity)
        if args.action == 'install' or args.action == 'evaluate' and not overview['installed']:
            require(not (args.action == 'evaluate' and overview['interrupted'] and not args.resume),
                    'inspect-the-original-installation')
            options = ['--profile', overview['profile'], '--port', str(args.port)]
            if not system:
                options.append('--acknowledge-experimental')
            if args.trust_policy:
                options.extend(['--trust-policy', args.trust_policy.absolute()])
            for flag in ('resume', 'upgrade', 'start', 'enable'):
                if getattr(args, flag):
                    options.append('--' + flag)
            for flag in ('expect_transition_sha256', 'approve_compiler_sha256'):
                if getattr(args, flag):
                    options.extend(['--' + flag.replace('_', '-'), getattr(args, flag)])
            receipt = command([*installer, 'install', *release, *where, *options], timeout=600)
            if args.action == 'install':
                return output(report, args, receipt)
            if not home.exists():
                paths.new_directory(home)
            paths.private_root(home)
            state.atomic(home, 'example.json', {'installation': receipt['installationId']})
        if args.action in ('evaluate', 'serve'):
            status = command([*installer, 'status', *where])
            require(status['currentVersion'] == metadata['version'] and status['profile'] == LOCAL,
                    'select-the-matching-retained-version')
            if args.action == 'evaluate':
                require(home.exists() and state.load(home, 'example.json')['installation'] == status['installationId'],
                        'never-publish-a-sample-into-an-existing-installation')
            on_serve = startup.close if args.action == 'serve' else None
            return output(report, args, evaluate(home, prefix, installer, where, on_serve=on_serve))
        if args.action == 'readiness' and not system:
            require_foreground(prefix)
        action = [args.action]
        if args.action == 'purge':
            require(args.confirm_installation, 'purge-requires-the-removed-installation-id')
            action.extend(['--confirm-installation', args.confirm_installation])
        return output(report, args, command([*installer, *action, *where]))


def output(report, args, result):
    fields = ('installationId', 'profile', 'status', 'version', 'currentVersion', 'sourceCommit', 'example',
              'authenticated', 'activationReady', 'purged', 'configurationAndDataRetained', 'transition')
    report(args.json, ok=True, **{k: result[k] for k in fields if k in result})
    return 0
