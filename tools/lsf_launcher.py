"""Installed user command. Only standard library modules precede verification."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import tomllib
from types import SimpleNamespace
import zipfile

HERE = Path(__file__).absolute().parent
STARTER = HERE / 'get-lsf-candidate.pyz'
READ_ONLY = ('review', 'inspect', 'status', 'logs', 'doctor', 'validate', 'stop', 'clean', 'recover', 'version', 'migrate')
PROJECT_ACTIONS = ('run', 'build', 'test', 'invoke', 'restore', 'editor', 'watch', 'api', 'library', 'state', 'access', 'web', 'package', 'ci')
LANGUAGES = ('c', 'dotnet', 'go', 'java', 'rust', 'typescript')
TRANSACTIONS = ('transactional-aggregate', 'order-draft', 'counter')


def main():
    """Re-enter the installed launcher without cwd, PYTHONPATH or site hooks."""
    child = [sys.executable, '-I', '-S', '-B', str(Path(__file__).absolute()), *sys.argv[1:]]
    try:
        return subprocess.call(child)
    except KeyboardInterrupt:
        return 130


def report(machine, **fields):
    if machine:
        print(json.dumps({'schemaVersion': 'latent.launcher.v1', **fields}, ensure_ascii=True))
    else:
        from tools.lsf_host import display
        display(fields)


def argument(argv, flag, default=None, *, consume=False):
    if flag not in argv:
        return default
    index = argv.index(flag)
    if (argv.count(flag) != 1 or len(argv) <= index + 1 or not argv[index + 1]
            or argv[index + 1].startswith('--')):
        from tools.dev_workflow.public_options import Usage
        raise Usage(message='Supply one value for ' + flag)
    value = argv[index + 1]
    if consume:
        del argv[index:index + 2]
    return value


def choose(argv, extras=None):
    """Read only the fields needed to identify an installed selection."""
    from tools.dev_workflow import paths
    from tools.dev_workflow.common import DevError, decode, require
    where = Path(argument(argv, '--project', os.getcwd())).absolute()
    with paths.directory(where):
        if argv[:2] in (['workspace', 'new'], ['web', 'new'], ['web', 'init']):
            if (extras is not None and argv[:2] == ['workspace', 'new']
                    and argument(argv, '--provider') == 'c'):
                extras.append((where, 'c', 'greeting', None))
            template = 'site' if argv[0] == 'web' and '--api' not in argv else 'greeting'
            return where, 'typescript', template, None
        if argv[0] in ('new', 'init') or argv[0] == 'restore' and '--lang' in argv:
            language = argument(argv, '--lang')
            name = argument(argv, '--template', 'greeting')
            return where, language, name, None
        for parent in (where, *where.parents):
            if os.path.lexists(parent / 'latent.project.json'):
                require(argv[0] == 'migrate', 'legacy-project-use-lsf-migrate')
                old = decode(paths.read(parent, 'latent.project.json', 262144))
                from tools.dev_workflow.common import TRANSACTION_HOST_ABI
                return parent, old['language'], 'order-draft' if old['hostAbi'] == TRANSACTION_HOST_ABI else 'greeting', None
            if os.path.lexists(parent / 'lsf.toml'):
                doc = tomllib.loads(paths.read(parent, 'lsf.toml', 65536).decode('utf-8'))
                if 'workspace' in doc:
                    from tools.dev_workflow import workspace_selector
                    if argv[:2] == ['workspace', 'add']:
                        return parent, argument(argv, '--lang'), 'greeting', None
                    lock = (tomllib.loads(paths.read(parent, 'lsf.lock', 32768).decode())
                            if (parent / 'lsf.lock').exists() else None)
                    selections = workspace_selector.choose(doc, lock, parent, where, argument(argv, '--member'),
                        affected='--affected' in argv, all_members='--all' in argv, command=argv[0],
                        action=argv[1] if len(argv) > 1 and argv[0] == 'workspace' else None)
                    if extras is not None:
                        extras.extend(selections[1:])
                    return selections[0]
                lock = None
                if (parent / 'lsf.lock').exists():
                    lock = tomllib.loads(paths.read(parent, 'lsf.lock', 8192).decode('utf-8'))
                elif argv[0] in PROJECT_ACTIONS:
                    raise DevError('missing-lsf-lock-restore-the-committed-file')
                if 'site' in doc and not doc.get('route'):
                    return parent, 'typescript', 'site', lock
                return parent, doc['language'], doc.get('template', 'greeting'), lock
            if os.path.lexists(parent / '.git') or os.path.lexists(parent / 'lsf.lock'):
                break
    raise DevError('no-lsf-project-here-use-lsf-new')


def independent_verifier(project):
    from tools.dev_workflow.common import require
    name = 'gh.exe' if os.name == 'nt' else 'gh'
    for value in os.get_exec_path():
        directory = Path(value)
        if not directory.is_absolute():
            continue
        path = directory / name
        if path.is_file() and os.access(path, os.X_OK):
            resolved = path.resolve(strict=True)
            require(not resolved.is_relative_to(project) and resolved.parent != Path.cwd(),
                    'independent-github-cli-outside-project-required')
            return resolved
    raise FileNotFoundError('missing verifier')


def tag_identity(verifier, folder, tag):
    from tools import dev_candidate
    from tools.dev_workflow.bundle import REPOSITORY
    from tools.dev_workflow.common import decode, require
    def get(endpoint):
        return decode(dev_candidate.gh(verifier, folder, 'api', 'repos/' + REPOSITORY + '/git/' + endpoint))
    result = get('ref/tags/' + tag)
    require(result['ref'] == 'refs/tags/' + tag, 'different-release-tag')
    tag_object = result['object']
    if tag_object['type'] == 'tag':
        require(re.fullmatch('[a-f0-9]{40}', tag_object['sha']), 'invalid-tag-identity')
        annotated = get('tags/' + tag_object['sha'])
        require(annotated['tag'] == tag and annotated['sha'] == tag_object['sha'], 'different-annotated-tag')
        tag_object = annotated['object']
    require(tag_object['type'] == 'commit' and re.fullmatch('[a-f0-9]{40}', tag_object['sha']),
            'exact-release-commit-required')
    return tag_object['sha']


def fetch(selected, meta, directory, verifier, downloads):
    from tools import dev_candidate
    from tools.dev_workflow import candidate_inputs as inputs, paths
    from tools.dev_workflow.common import encode, require
    with zipfile.ZipFile(STARTER) as archive:
        roots = archive.read('trusted_root.jsonl')
        setup = inputs.workspace_script(sys.platform, selected['backend'])
        script = archive.read(setup) if setup else None
    candidate = meta['mode'] == 'candidate'
    paths.write_new(directory / 'policies.json', encode(meta['policies']))
    parameters = SimpleNamespace(
        policies=directory / 'policies.json', language=selected['language'], profile=selected['profile'],
        backend=selected['backend'], include_clients=False, output=directory / 'inputs', plan=False,
        developer_run=str(meta['developerRun']) if candidate else None,
        runtime_run=str(meta['nativeRun']) if candidate and selected['backend'] != 'client' else None,
        release_commit=None if candidate else tag_identity(verifier, directory, meta['version']),
        verifier=verifier, aggregate_peer=False, retain_proof=True, release_transfer=downloads)
    sys.argv[0] = str(STARTER)
    receipt = dev_candidate.prepare(parameters, meta['sourceCommit'], tuple(meta['linuxVerifier']), roots, script)
    require(str(meta['developerRun']) == receipt['developerRun']
            and (selected['backend'] == 'client' or str(meta['nativeRun']) == receipt['runtimeRun']),
            'different-selected-workflow')
    return receipt


def agree(request, argv):
    from tools.dev_workflow.common import digest, encode
    key = digest(encode(request))
    machine = '--json' in argv
    approval = 'download=' + key
    for i, flag in enumerate(argv):
        if flag == '--approve' and argv[i + 1:i + 2] == [approval]:
            del argv[i:i + 2]
            return True
    if machine or '--no-prompt' in argv or not (sys.stdin.isatty() and sys.stderr.isatty()):
        report(machine, ok=False, error='download-approval-required',
               request={'scope': 'download', 'identity': key, 'inputs': request})
        return False
    estimate = request['bundleBytes']
    size = f'about {estimate / 1048576:.0f} MiB' if estimate else 'the selected candidate archives'
    if request.get('repair'):
        print('Recheck the selected toolkit. Damaged files will be retained separately.', file=sys.stderr)
    print(f'Download and verify {size} from GitHub for {request["language"] or "client"} '
          f'on {request["backend"]}? [y/N] ', file=sys.stderr, end='', flush=True)
    return sys.stdin.readline().strip().lower() in ('y', 'yes')


def frontend(folder, receipt, selected_manifest):
    from tools.dev_workflow import bundle, paths
    from tools.dev_workflow.common import digest, encode, require
    root = folder / 'inputs/frontend'
    role = 'windows' if os.name == 'nt' else 'linux'
    inventory = bundle.cached(root)
    require(digest(encode(inventory)) == selected_manifest
            and inventory['archive']['sha256'] == receipt['bundles'][role]
            and inventory['sourceCommit'] == receipt['sourceCommit'], 'frontend-selection-changed')
    bundle.executable_tree(root, inventory)
    bundle.verify_cache(root, inventory)
    name = 'bin/latent-dev.exe' if os.name == 'nt' else 'bin/latent-dev'
    require(any(r['path'] == name and r['executable'] for r in inventory['files']), 'missing-verified-frontend')
    return root / name


def invoke(binary, root, argv, *, quiet=False):
    # No release login or shell script is required by an offline frontend.
    environment = {k: v for k, v in os.environ.items()
                   if k.upper() not in ('GH_TOKEN', 'GITHUB_TOKEN', 'PYTHONPATH', 'PYTHONHOME', 'LD_PRELOAD',
                                        'LD_LIBRARY_PATH', 'NODE_OPTIONS', 'JAVA_TOOL_OPTIONS', 'MSBUILD_EXE_PATH')}
    environment['LSF_INSTALLED_INTERPRETER'] = str(Path(sys.executable).absolute())
    result = subprocess.run([str(binary), 'app', '--state-root', str(root), *argv], env=environment,
                            stdout=subprocess.PIPE if quiet else None)
    if quiet and result.returncode:
        sys.stdout.buffer.write(result.stdout)
    return result.returncode


def install(root, key, selection, meta, verifier, ssh, *, incoming=None, lock=None, repair=False):
    """Prepare a separate version, then switch the current receipt atomically."""
    from tools.dev_workflow import bundle, paths, state
    from tools.dev_workflow.common import digest, encode, require
    from tools.dev_workflow.toolkit_versions import writer
    from tools.lsf_transfer import Downloads, publish, repair_expansion
    downloads = Downloads(root)
    with writer(root):
        if (root / key).exists() and incoming is None and not repair:
            return state.load(root, key)
        with tempfile.TemporaryDirectory(prefix='.stage-', dir=root) as scratch:
            directory = Path(scratch) / 'install'
            paths.new_directory(directory)
            if incoming:
                from tools.lsf_transfer import restore
                receipt = restore(incoming, directory, selection, verifier, STARTER, meta, lock)
            else:
                receipt = fetch(selection, meta, directory, verifier, downloads)
            manifest = digest(encode(bundle.cached(directory / 'inputs/frontend')))
            frontend(directory, receipt, manifest)
            if lock:
                require(commit_matches(lock, receipt, selection['profile'], selection['language']),
                        'different-toolkit-required-by-lock')
            target, replica = publish(root, directory, receipt, manifest)
            frontend(target, receipt, manifest)
            if repair:
                repair_expansion(root, target, receipt, selection)
            active = {'manifest': manifest, 'folder': target.name, 'selection': selection}
            if replica:
                active['replica'] = replica
            if ssh:
                active['ssh'] = str(ssh)
            state.atomic(root, key, active)
            downloads.finish()
            return active


def commit_matches(lock, receipt, profile, language):
    from tools.dev_workflow import candidate_inputs as inputs
    return (lock['bundle'] == receipt['bundles'][inputs.PROFILES[profile].directory(language)]
            and lock.get('release') == receipt.get('releaseCommit')
            and lock.get('selection') == receipt.get('developerSelectionSha256')
            and lock['runtime'] == receipt['releaseManifestSha256'])


def run(argv, meta, *, register_only=None, plans=None):
    from tools.dev_workflow import paths, state, candidate_inputs as inputs
    from tools.dev_workflow.common import DevError, decode, digest, encode, require
    from tools.dev_workflow import public_options
    argv, literal = public_options.route(argv)
    machine = '--json' in argv
    require(platform.machine().lower() in ('x86_64', 'amd64') and sys.platform in ('win32', 'linux'),
            'supported-windows-or-linux-x86-64-required')
    from tools import lsf_commands
    if lsf_commands.requested(argv):
        return lsf_commands.show(argv, report)
    if argv[0] in ('version', '--version'):
        report(machine, ok=True, version=meta['version'], channel=meta['mode'], developerSource=meta['sourceCommit'],
               developerRun=meta['developerRun'], nativeRun=meta['nativeRun'], platform=sys.platform,
               command=str(Path(sys.executable).absolute()) + ' -I -m latent_service_fabric')
        return 0
    default = (Path(os.environ['LOCALAPPDATA']) / 'LatentDev' if os.name == 'nt' else Path.home() / '.latent-dev')
    original = list(argv)
    extras = []
    prefix = argument(argv, '--state-root', consume=True)
    root = paths.absolute(Path(prefix).absolute() if prefix else default / ('lsf-' + meta['sourceCommit'][:16]))
    from tools import lsf_inventory
    from tools.dev_workflow import toolkit_versions as versions
    if argv[0] == 'delivery':
        from tools import lsf_delivery
        return lsf_delivery.run(argv[1:], root, report)
    if argv[0] == 'cache':
        return lsf_inventory.cache(argv[1:], root, report, default=not prefix) or 0
    if argv[0] == 'server':
        from tools import lsf_native
        verifier = None if 'plan' in argv else independent_verifier(Path.cwd())
        return lsf_native.run(argv[1:], root, meta, STARTER, verifier, tag_identity, agree, report)
    backend = argument(argv, '--backend', 'wsl2' if os.name == 'nt' else 'linux', consume=True)
    ssh = argument(argv, '--ssh-backend', consume=True)
    if argv[0] == 'offline':
        transfer = lsf_commands.offline_parser().parse_args(argv[1:])
    if argv[0] == 'doctor':
        diagnosis = lsf_inventory.host(root, backend, ssh)
        try:
            if backend == 'client':
                project, language, template, lock = Path.cwd(), None, None, None
            else:
                project, language, template, lock = choose(['restore', *argv[1:]] if '--lang' in argv else argv)
        except DevError as error:
            diagnosis['project'] = error.code
        else:
            from tools import lsf_host
            require(backend == 'client' or language in LANGUAGES, 'unknown-project-language')
            profile = None if backend == 'client' else 'site' if template == 'site' else 'transaction' if template in TRANSACTIONS else 'standard'
            diagnosis['project'] = {'language': language, 'template': template, 'pinned': bool(lock),
                                    'selected': bool(lock and lock.get('source') == meta['sourceCommit'])}
            if backend in diagnosis['supported']:
                products = inputs.selection(sys.platform, backend, language, False, profile=profile)
                roles = [r.directory for r in products] + ([] if backend == 'client' else ['native'])
                total = sum(meta['bytesByRole'].get(k, 0) for k in roles)
                selection = dict(version=meta['version'], sourceCommit=meta['sourceCommit'], channel=meta['mode'],
                                 language=language, backend=backend, profile=profile)
                local = (root / versions.key(selection)).exists()
                selected_root = root
                if lock and (lock.get('source'), lock.get('version')) != (meta['sourceCommit'], meta['version']):
                    total = None
                    local = False
                    try:
                        selected_root, selection = versions.installed(root, meta, lock, backend=backend,
                                                                     language=language, profile=profile)
                        local = True
                    except DevError as error:
                        diagnosis['requirements'].append(error.code)
                source = selection['sourceCommit']
                if local and versions.blocked(selected_root, source):
                    diagnosis['requirements'].append('review the locally blocked toolkit with your operator')
                if total and not local and diagnosis['freeBytes'] < total * 5:
                    diagnosis['requirements'].append('make room for the archive and verified working copies')
                diagnosis.update(roles=roles, localReceipt=local, selectedAssetBytes=total,
                                 readyForPreparation=not diagnosis['requirements'],
                                 selectedVersion=lock.get('version') if lock else meta['version'],
                                 **lsf_host.preparation(selected_root, backend, profile, local, ssh))
        report(machine, ok=True, **diagnosis)
        return 0
    require(backend != 'devcontainer' or sys.platform == 'linux',
            'use the Linux frontend inside the devcontainer for this connection')
    client = argv[0] == 'client' or backend == 'client'
    if client:
        require(argv[0] in ('client', 'offline', 'restore'), 'client-backend-has-no-guest-tools')
        require(sys.platform == 'linux' and not ssh, 'client-only-installation-requires-linux')
        backend, language, profile, lock = 'client', None, None, None
        project = Path(argument(argv, '--project', os.getcwd())).absolute()
    else:
        project, language, template, lock = register_only or choose(argv, extras)
        if not language and argv[0] in ('new', 'init'):
            report(machine, ok=True, languages=', '.join(LANGUAGES), next='lsf new hello --lang java')
            return 0
        require(language in LANGUAGES, 'unknown-project-language')
        if argv[:2] == ['state', 'enable']:
            require(lock and lock['source'] == meta['sourceCommit'] and lock['language'] == language,
                    'select-the-project-toolkit-before-changing-transaction-profile')
            template, lock = 'counter', None
        profile = 'site' if template == 'site' else 'transaction' if template in TRANSACTIONS else 'standard'
    require(not root.is_relative_to(project) or argv[0] == 'new' or argv[:2] in (['workspace', 'new'], ['web', 'new'])
            or lock is None and argv[0] == 'restore',
            'private-store-outside-project-required')
    updating = argv[0] == 'update'
    staging = updating and '--stage' in argv
    repair = argv[0] == 'restore' and '--repair' in argv
    older = None
    if lock:
        require(lock['language'] == language, 'wrong-language-in-lsf-lock')
        if updating:
            # Only the new frontend may plan a transition. It must open and compare
            # the previous protected selection before any replacement is proposed.
            lock = None
        elif (lock['source'], lock['version']) != (meta['sourceCommit'], meta['version']):
            require(not repair and '--from' not in argv and argv[0] != 'offline',
                    'use the pinned launcher for repair or offline transfers')
            root, older = versions.installed(root, meta, lock, backend=backend, language=language, profile=profile)
            require(not root.is_relative_to(project), 'private-store-outside-project-required')
    if argv[0] not in ('status', 'stop', 'logs'):
        versions.check(root, older['sourceCommit'] if older else meta['sourceCommit'])
    if extras and (argv[0] in ('restore', 'update') or argv[:2] == ['workspace', 'new'] or
                   argv[0] in PROJECT_ACTIONS and argv[0] not in READ_ONLY and '--from' not in argv):
        require('--from' not in argv, 'restore-offline-transfers-one-language-at-a-time-using-member')
        require(not any(value in argv for value in ('--libraries', '--registry')), 'library-transfers-are-per-project')
        all_plans = []
        planning = argv[0] in ('restore', 'update') and '--plan' in argv
        for selected in ([*extras, (project, language, template, lock)] if planning else extras):
            require(selected[1] in LANGUAGES and (not selected[3] or updating or
                    selected[3]['source'] == (older or meta)['sourceCommit'] and
                    selected[3]['version'] == (older or meta)['version']),
                    'incompatible-workspace-selection')
            status = run(original.copy(), meta, register_only=selected, plans=all_plans if planning else None)
            if status:
                return status
        if planning:
            unique = {role for plan in all_plans if plan['downloadBytes'] for role in plan['roles']}
            report(machine, ok=True, toolkits=all_plans, downloadBytes=sum(meta['bytesByRole'].get(k, 0) for k in unique))
            return 0
    products = inputs.selection(sys.platform, backend, language, False, profile=profile)
    roles = [r.directory for r in products] + ([] if client else ['native'])
    selection = {'version': meta['version'], 'sourceCommit': meta['sourceCommit'], 'backend': backend,
                 'language': language, 'profile': profile, 'channel': meta['mode']}
    library_lock = lock if lock and lock.get('dependencies') else None
    selection = older or selection
    key = versions.key(selection)
    if root.exists():
        paths.private_root(root)
    existing = (root / key).exists()
    planned_reuse = existing and not repair
    if argv[0] == 'offline' and transfer.action in ('inspect', 'verify'):
        from tools.lsf_transfer import inspect, restore
        source = transfer.source.absolute()
        index = inspect(source, selection, library_lock)
        if argv[1] == 'verify':
            with tempfile.TemporaryDirectory(prefix='lsf-verification-') as scratch:
                folder = Path(scratch) / 'verified'
                paths.new_directory(folder)
                check = restore(source, folder, selection, independent_verifier(project), STARTER, meta, library_lock)
                if lock:
                    require(commit_matches(lock, check, profile, language), 'different-offline-project-lock')
        report(machine, ok=True, files=len(index['files']), bytes=sum(r['size'] for r in index['files'].values()),
               verified=argv[1] == 'verify')
        return 0
    if argv[0] in ('restore', 'new', 'init', 'update') and '--plan' in argv:
        from tools import lsf_host
        total = sum(meta['bytesByRole'].get(k, 0) for k in roles)
        plan = dict(language=language, roles=roles, localReceipt=existing, selectedAssetBytes=None if older else total,
               repair=repair, downloadBytes=0 if planned_reuse else total, estimatedFreeBytes=0 if planned_reuse else total * 5,
               verification='pending local proof and file checks', backend=backend, source=selection['sourceCommit'],
               releaseCommit=lock.get('release') if lock else None, version=selection['version'],
               selection=lock.get('selection') if lock else None, channel=meta['mode'], profile=profile,
               applicationDependencies=lock.get('dependencies') if lock else None,
               libraryBytes=int(lock.get('library_bytes', '0')) if lock else 0,
               libraryOrigin=lock.get('library_origin') if lock else None,
               libraryAvailable=bool(lock and re.fullmatch('sha256:[0-9a-f]{64}', lock.get('dependencies', ''))
                                     and (root / ('graph-' + lock['dependencies'][7:] + '.lsf')).is_file()),
               authorization='separate approval for network, private packages and execution',
               **lsf_host.preparation(root, backend, profile, planned_reuse, ssh, incoming='--from' in argv))
        if '--from' in argv:
            plan['downloadBytes'] = 0
        if plans is None:
            report(machine, ok=True, **plan)
        else:
            plans.append(plan)
        return 0
    incoming = argument(argv, '--from', consume=True) if argv[0] == 'restore' or staging else None
    require(not updating or existing or staging, 'preview download with lsf update --plan, then lsf update --stage')
    require(not older or existing, 'previous toolkit missing, restore it with the original launcher')
    if not existing or incoming or repair:
        if argv[0] == 'migrate':
            profile = ' --template order-draft' if template == 'order-draft' else ''
            raise DevError(f'restore the matching toolkit first with lsf restore --lang {language}{profile}')
        require(staging or argv[0] in ('new', 'init', 'client', *PROJECT_ACTIONS)
                or argv[:2] in (['workspace', 'new'], ['workspace', 'add']), 'tools-missing-use-lsf-restore')
        require(incoming or '--offline' not in argv, 'offline-toolkit-missing-use-lsf-restore-from')
        require((backend in ('ssh', 'devcontainer')) == bool(ssh), 'choose-explicit-ssh-backend')
        total = sum(meta['bytesByRole'].get(k, 0) for k in roles)
        request = dict(selection, bundleBytes=total, roles=roles, estimatedFreeBytes=total * 5,
                       developerRun=meta['developerRun'], nativeRun=meta['nativeRun'])
        if repair:
            request['repair'] = True
        require(lsf_inventory.free(root) >= max(1048576, total * 5), 'insufficient local space, inspect lsf cache')
        if not incoming and not agree(request, argv):
            return 4
        verifier = independent_verifier(project)
        if not prefix and not default.exists():
            versions.ensure_store(default)
        versions.ensure_store(root)
        active = install(root, key, selection, meta, verifier, Path(ssh).absolute() if ssh else None,
                         incoming=Path(incoming).absolute() if incoming else None, lock=lock, repair=repair)
    else:
        active = state.load(root, key)
    from tools.lsf_transfer import distribution
    require(active['selection'] == selection and re.fullmatch('distribution-[a-f0-9]{64}', active['folder']),
            'different-installation')
    folder = root / active['folder']
    paths.private_root(folder)
    receipt = state.load(folder, 'verified.json')
    require(receipt['sourceCommit'] == selection['sourceCommit'] and receipt['version'] == selection['version']
            and receipt['language'] == language and receipt['backend'] == backend
            and folder.name == distribution(receipt, active['manifest'], active.get('replica', 0)),
            'installer-receipt-changed')
    if lock:
        require(commit_matches(lock, receipt, profile, language), 'different-toolkit-required-by-lock')
    if ssh:
        require(str(Path(ssh).absolute()) == active.get('ssh'), 'review-a-new-ssh-backend-before-use')
    binary = frontend(folder, receipt, active['manifest'])
    if argv[0] == 'offline':
        from tools.lsf_transfer import export
        target = transfer.output.absolute()
        require(not target.is_relative_to(project) and not target.is_relative_to(root),
                'export-outside-checkout-and-installation')
        result = export(folder, target, selection, STARTER, meta, library_lock,
                        include_private=transfer.include_private)
        report(machine, ok=True, **result)
        return 0
    if client:
        if argv[0] == 'restore':
            report(machine, ok=True, roles=roles, bundle=receipt['bundles']['clients'], native=False)
            return 0
        return invoke(binary, root, [*argv, '--inputs', str(folder / 'inputs'), '--selection-sha256',
                                    receipt['selectionSha256']])
    if '--offline' in argv and argv[0] not in ('run', 'invoke', 'test', 'build', 'watch', 'restore', 'library', 'state', 'web', 'ci', 'package', 'update', 'rollback', 'editor'):
        argv.remove('--offline')
    link = 'current-' + language + '-' + profile + '.json'
    unpacked = root / 'bundles' / receipt['bundles'][inputs.PROFILES[profile].directory(language)][7:]
    if not (root / link).exists() or not unpacked.is_dir() or incoming or argv[0] == 'restore':
        require(argv[0] not in READ_ONLY and (not updating or staging), 'run-lsf-restore-to-complete-installation')
        verifier = independent_verifier(project)
        setup = ['restore', '--inputs', str(folder / 'inputs'), '--receipt', str(folder / 'verified.json'),
                 '--frontend-manifest', active['manifest']]
        if os.name == 'nt':
            setup += ['--verifier', str(verifier)]
        if active.get('ssh'):
            setup += ['--ssh-backend', active['ssh']]
        standalone = argv[0] == 'restore' and not lock and not register_only
        status = invoke(binary, root, [*setup, '--json'] if machine else setup, quiet=not standalone)
        if status or standalone:
            return status
    if register_only:
        return 0
    if argv[0] == 'restore':
        options = [v for v in ('--json', '--offline', '--no-prompt', '--frozen', '--affected', '--all') if v in argv]
        if incoming and library_lock:
            from tools.dev_workflow import library_wire
            require('--libraries' not in argv and '--registry' not in argv, 'choose-one-library-transfer')
            options.extend(['--libraries', str(Path(incoming).absolute() / library_wire.TRANSFER)])
        for name in ('--libraries', '--registry', '--member'):
            value = argument(argv, name)
            if value:
                options.extend([name, value])
        return invoke(binary, root, ['restore', '--project', argument(argv, '--project', os.getcwd()), *options])
    return invoke(binary, root, argv + literal)


def isolated(argv):
    machine = '--json' in (argv[:argv.index('--')] if '--' in argv else argv)
    try:
        meta = json.loads((HERE / 'install.json').read_bytes())
        if ('sha256:' + hashlib.sha256(STARTER.read_bytes()).hexdigest() != meta['starter']
                or sys.version_info < (3, 13)):
            raise ValueError('invalid-starter')
        sys.path.insert(0, str(STARTER))
        from tools.dev_workflow.common import DevError
        from tools.native_runtime.common import InstallError
        from tools.dev_workflow.public_options import Usage
        try:
            return run(argv, meta)
        except Usage as error:
            report(machine, **error.result())
        except (DevError, InstallError) as error:
            hint = {'toolkit-busy': 'Wait for the other install or restore to finish and retry.',
                    'loopback-port-in-use': 'Retry when the configured loopback port is free.',
                    'no-foreground-node-running': 'Start the installed node with lsf server serve.'}.get(
                        str(error), 'lsf doctor')
            report(machine, ok=False, error=str(error), next=hint)
    except KeyboardInterrupt:
        return 130
    except (OSError, KeyError, TypeError, ValueError, RecursionError, zipfile.BadZipFile):
        report(machine, ok=False, error='unavailable-or-invalid-input', next='Check the installed command and GitHub CLI.')
    return 2


if __name__ == '__main__':
    raise SystemExit(isolated(sys.argv[1:]))
