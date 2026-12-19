"""Publisher-verified kits, private project bindings and approval scopes."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
import time

from . import bundle, candidate_setup, paths, state
from .common import DevError, decode, digest, encode, require, sha
from .compact_model import Pins, Spec
from .compact_project import Template, View


def key(value):
    return digest(encode(value))[7:]


def file_identity(parent: Path, name: str):
    info = (parent / name).lstat()
    directory = (parent / name).is_dir()
    with (paths.directory(parent / name) if directory else paths.opened(parent, name)) as descriptor:
        device = info.st_dev
        if os.name == 'posix':
            from tools.native_runtime.files import persistent_fingerprint
            actual = os.fstat(descriptor)
            require((actual.st_dev, actual.st_ino) == (info.st_dev, info.st_ino), 'checkout changed, reopen it')
            # Keep two clones, replacement repositories and recycled inodes
            # distinct without tying the association to a boot's disk order.
            device = persistent_fingerprint(descriptor) or device
        identity = [device, info.st_ino]
    return identity if directory else [*identity, paths.digest_file(parent, name, 1048576)[0]]


def location(directory: Path) -> str:
    """A clone is not a trusted alias, even at a recycled path."""
    root = paths.absolute(directory.absolute())
    with paths.directory(root):
        linked = []
        for parent in (root, *root.parents):
            if os.path.lexists(parent / '.git'):
                linked = file_identity(parent, '.git')
                if (parent / '.git').is_dir() and os.path.lexists(parent / '.git/config'):
                    linked.append(paths.digest_file(parent / '.git', 'config', 1048576)[0])
                break
        return key([str(root), file_identity(root.parent, root.name), linked])


def child(parent: Path, name: str, *, create=False):
    paths.private_root(parent)
    path = parent / paths.relative(name)
    if create:
        try:
            paths.new_directory(path)
        except FileExistsError:
            pass
    if os.path.lexists(path):
        paths.private_root(path)
    return path


def project_home(store: Path, directory: Path, *, create=False) -> Path:
    return child(store, 'app-' + location(directory), create=create)


def catalog_name(spec: Spec):
    return f'current-{spec.language}-{spec.profile}.json'


def selection_name(pins: Pins):
    return 'kit-' + key([pins.bundle, pins.release, pins.selection, pins.runtime]) + '.json'


def options(record: dict, *, workspace='test-plan', port=30480, resume=False, reopen=False, provision=False):
    return SimpleNamespace(
        inputs=paths.absolute(Path(record['directory'])), selection_sha256=sha(record['receipt']),
        windows_verifier=Path(record['verifier']) if record.get('verifier') else None,
        windows_verifier_sha256=record.get('verifierDigest'),
        ssh_backend=Path(record['ssh']) if record.get('ssh') else None,
        language=record['language'], guest_profile=record['profile'], workspace=workspace,
        port=port, consent_install=not reopen, consent_provision=provision, resume=resume, reopen=reopen)


def register(store: Path, directory: Path, receipt: dict, *, verifier: Path | None, ssh: Path | None = None,
             activate=True, frontend_manifest=None) -> dict:
    """Only called by the authenticated installer or explicit candidate import.

    An application's lock is never the source of a publisher policy, trusted
    root, executable verifier or local backend address.
    """
    language = receipt['language']
    profile = receipt.get('profile', 'transaction')
    spec = Spec('preview', language, {'standard': 'greeting', 'transaction': 'order-draft',
                                      'site': 'site'}[profile])
    if profile != 'site':
        Spec.load(spec.render())
    record = {'language': language, 'profile': profile, 'directory': str(directory.absolute()),
              'receipt': sha(receipt['selectionSha256']), 'backend': receipt['backend']}
    if ssh:
        record['ssh'] = str(ssh.absolute())
    if os.name == 'nt':
        require(verifier is not None, 'install the independent GitHub CLI')
        verifier = verifier.resolve(strict=True)
        record.update(verifier=str(verifier),
                      verifierDigest=paths.digest_file(verifier.parent, verifier.name, 134217728)[0])
    plan = candidate_setup.preflight(options(record))
    require(all(receipt.get(k) == v for k, v in plan.receipt.items()), 'installer receipt changed')
    if ssh:
        record['sshDigest'] = digest(encode(plan.config))
    if frontend_manifest:
        role = 'windows' if os.name == 'nt' else 'linux'
        record.update(frontendManifest=sha(frontend_manifest), frontendArchive=sha(receipt['bundles'][role]))
    origin = {'release': receipt.get('releaseCommit', ''), 'selection': receipt.get('developerSelectionSha256', ''),
              'runtime': plan.receipt['releaseManifestSha256']}
    with state.lock(store, 'catalog.lock'):
        archive = plan.compiler['archive']
        reused = (store / 'bundles' / archive['sha256'][7:]).exists()
        slot = bundle.cache(store, directory / plan.profile.directory(language), plan.compiler)
        identities = candidate_setup.templates(slot, language, plan.compiler, plan.profile)
        pins = Pins.selected(spec, plan.compiler, identities[spec.template], **origin)
        record.update(origin=origin, bundle=pins.bundle, manifest=pins.manifest, source=pins.source, version=pins.version,
                      helper=plan.receipt['helperSha256'], templates=identities)
        name = selection_name(pins)
        state.atomic(store, name, record)
        if activate:
            state.atomic(store, catalog_name(spec), {'selection': name})
    return {'version': pins.version, 'language': language, 'profile': profile, 'backend': record['backend'],
            'reused': reused, 'archiveBytes': archive['size'], 'unpackedBytes': sum(r['size'] for r in plan.compiler['files']),
            'entries': len(plan.compiler['files']), 'bundle': pins.bundle, 'templates': sorted(identities)}


def lookup(store: Path, spec: Spec, pins: Pins | None = None) -> dict:
    paths.private_root(store)
    if pins:
        name = selection_name(pins)
    else:
        lookup_file = catalog_name(spec)
        require((store / lookup_file).exists(), f'{spec.language} {spec.profile} tools missing, run lsf restore')
        name = state.load(store, lookup_file)['selection']
        require('/' not in paths.relative(name) and name.startswith('kit-'), 'invalid toolkit selector')
    require((store / name).exists(), f'{spec.language} selection absent, restore the pinned toolkit')
    record = state.load(store, name)
    from . import toolkit_versions
    toolkit_versions.check(store, record['source'])
    require(record['language'] == spec.language and record['profile'] == spec.profile, 'different installed toolkit')
    if pins:
        require(record['bundle'] == pins.bundle and record['manifest'] == pins.manifest and
                record['origin'] == {'release': pins.release, 'selection': pins.selection, 'runtime': pins.runtime}
                and record['source'] == pins.source and record['version'] == pins.version
                and record['templates'][spec.preset] == pins.preset, 'lock differs from the verified installation')
    return record


def pin(root, directory, installation):
    home = project_home(root, directory, create=True)
    state.atomic(home, 'pin.json', {k: installation[k] for k in ('language', 'profile', 'bundle', 'version', 'backend')})


def select(store: Path, spec: Spec, pins: Pins | None = None):
    record = lookup(store, spec, pins)
    slot = store / 'bundles' / sha(record['bundle'])[7:]
    require(slot.is_dir(), 'installed toolkit missing, restore the selected version')
    inventory = bundle.cached(slot)
    require(digest(encode(inventory)) == record['manifest'], 'toolkit index changed, repair the installation')
    kit = Template.load(slot, inventory, spec, dependencies=pins.dependencies if pins else '',
                        library_bytes=pins.library_bytes if pins else '',
                        library_origin=pins.library_origin if pins else '', **record['origin'])
    require(kit.pins.preset == record['templates'][spec.preset] and (pins is None or kit.pins == pins),
            'project lock differs from the verified toolkit')
    return kit.with_libraries(store, spec)


def frontend_tool(installation, name):
    """The launcher pins this inventory independently of the capsule and its lock."""
    directory = Path(installation['directory']) / 'frontend'
    inventory = bundle.cached(directory)
    executable = 'bin/' + name + ('.exe' if os.name == 'nt' else '')
    require(digest(encode(inventory)) == installation.get('frontendManifest')
            and inventory['archive']['sha256'] == installation.get('frontendArchive')
            and inventory['sourceCommit'] == installation['source']
            and any(row['path'] == executable and row['executable'] for row in inventory['files']),
            'verified frontend required, run lsf restore')
    bundle.executable_tree(directory, inventory)
    bundle.verify_cache(directory, inventory)
    return directory / executable


def approval_scope(view: View, installation: dict) -> dict:
    owner = ({'limits': {}} if view.spec.profile == 'site' else decode(view.files['app/capsule-project.json']))
    return {'project': view.spec.service, 'recipe': view.recipe, 'toolkit': view.pins.manifest,
            'template': view.pins.preset, 'dependencies': view.pins.dependencies,
            'backend': installation['backend'], 'helper': installation['helper'],
            'remote': installation.get('sshDigest'), 'runtime': view.pins.runtime,
            'limits': owner['limits'], 'permissions': (view.access.request(view) if getattr(view, 'access', None)
                            else owner.get('capabilities', [])),
            'profile': view.spec.profile, 'language': view.spec.language}


@dataclass(frozen=True)
class Decision:
    scope: str
    description: str
    inputs: dict

    def request(self, home: Path):
        return {'scope': self.scope, 'description': self.description,
                'identity': digest(encode([home.name, self.scope, self.inputs])), 'inputs': self.inputs}

    def granted(self, home: Path):
        path = home / ('approve-' + self.scope + '.json')
        if not path.exists():
            return False
        previous = state.load(home, path.name)
        return previous['decision'] == self.request(home) and previous['expires'] > int(time.time())

    def confirm(self, home: Path, *, ask, check, duration=86400):
        if self.granted(home):
            return
        request = self.request(home)
        if not ask(request):
            error = DevError('approval-required')
            error.request = request
            raise error
        check()
        state.atomic(home, 'approve-' + self.scope + '.json',
                     {'decision': request, 'expires': int(time.time()) + duration})


def allocate():
    return 'test-' + secrets.token_hex(12)
