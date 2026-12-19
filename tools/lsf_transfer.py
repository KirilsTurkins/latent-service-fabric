"""Public, exact-member, offline distribution transfer for the installed launcher."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile
import zipfile

from tools.dev_workflow import bundle, candidate_inputs as inputs, candidate_release as release, candidate_review, library_wire, paths
from tools.dev_workflow.common import decode, digest, encode, members, require, sha
from tools.native_runtime import verify

# Extracted from the independently pinned GitHub CLI archive used by the
# Windows qualification process. A transferred verification binary cannot
# self-select its authority. Linux uses the recipient's own GitHub CLI.
LINUX_GH = 'sha256:56b8bbbb27b066ecb33dbef9a256dc9d1314adaeff0908a752feba6c34053b40'
INDEX = 'transfer.json'
FORMAT = 'latent.offline-tools.v1'
PROOF = {'developer-selection.json': release.MAX_SELECTION, 'developer-selection.sigstore.json': 1048576}


def allowed(selection):
    sizes = release.file_limits(selection['version'])
    roles = inputs.selection(sys.platform, selection['backend'], selection['language'], False, profile=selection['profile'])
    keys = [r.directory for r in roles]
    if selection['backend'] != 'client':
        keys.append('native')
    result = {key + '/' + name: size for key in keys for name, size in sizes[key].items()}
    result.update({'candidate.json': 16384, 'LICENSE': 65536, 'NOTICE': 65536})
    if os.name == 'nt':
        result['gh-linux'] = 134217728
    if selection['channel'] == 'release':
        result.update(PROOF)
    return result


def inspect(directory: Path, selection: dict, lock=None) -> dict:
    with paths.directory(directory):
        index = decode(paths.read(directory, INDEX, 65536))
        members(index, {'schemaVersion', 'selection', 'releaseCommit', 'files'})
        require(index['schemaVersion'] == FORMAT and index['selection'] == selection, 'different-transfer-selection')
        limits = allowed(selection)
        if lock and lock.get('dependencies'):
            limits[library_wire.TRANSFER] = library_wire.MAX_BYTES
        files = members(index['files'], set(limits))
        for name, item in files.items():
            members(item, {'sha256', 'size'})
            require(type(item['size']) is int and 0 < item['size'] <= limits[name], 'transfer-member-size')
            sha(item['sha256'])
        require({f.name for f in directory.iterdir()} == {INDEX, *(k.split('/')[0] for k in files)},
                'unexpected-offline-member')
        for folder in {k.split('/')[0] for k in files if '/' in k}:
            with paths.directory(directory / folder):
                require({folder + '/' + f.name for f in (directory / folder).iterdir()}
                        == {k for k in files if k.startswith(folder + '/')}, 'unexpected-offline-member')
    return index


def copy(source, destination, name, maximum, expected=None, *, source_name=None):
    """Single bounded copy from a held file. No archive or installer code runs."""
    target = destination / paths.relative(name)
    if not target.parent.exists():
        paths.new_directory(target.parent)
    sha256 = hashlib.sha256()
    size = 0
    with paths.opened(source, source_name or name) as fd, paths.directory(target.parent):
        before = os.fstat(fd)
        require(0 < before.st_size <= maximum, 'invalid-transfer-size')
        if expected is not None:
            require(before.st_size == expected['size'], 'transfer-size-changed')
        with paths.filesystem_path(target).open('xb') as output:
            while data := os.read(fd, 1024 * 1024):
                size += len(data)
                require(size <= maximum, 'transfer-size-limit')
                sha256.update(data)
                output.write(data)
            output.flush()
            os.fsync(output.fileno())
        after = os.fstat(fd)
        require(size == before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns,
                'transfer-input-changed')
    actual = {'size': size, 'sha256': 'sha256:' + sha256.hexdigest()}
    require(expected is None or actual == expected, 'transfer-member-changed')
    return actual


def export(folder, destination, selection, starter, metadata, lock=None, *, include_private=False):
    source = folder / 'inputs'
    receipt = decode(paths.read(folder, 'verified.json', 16384))
    require(digest(paths.read(source, 'candidate.json', 16384)) == receipt['selectionSha256'], 'changed-installation')
    result = {'schemaVersion': FORMAT, 'selection': selection, 'releaseCommit': receipt.get('releaseCommit'), 'files': {}}
    require(not os.path.lexists(destination), 'new-transfer-directory-required')
    with paths.directory(destination.parent), tempfile.TemporaryDirectory(
            dir=destination.parent, prefix='.lsf-transfer-') as scratch:
        staging = Path(scratch) / 'transfer'
        paths.new_directory(staging)
        for name, limit in sorted(allowed(selection).items()):
            if name in ('LICENSE', 'NOTICE'):
                with zipfile.ZipFile(starter) as archive:
                    raw = archive.read(name)
                paths.write_new(staging / name, raw)
                item = {'size': len(raw), 'sha256': digest(raw)}
            else:
                item = copy(source, staging, name, limit)
            result['files'][name] = item
        if lock and lock.get('dependencies'):
            require(include_private or lock.get('library_origin') == 'public', 'private-libraries-require-include-private')
            result['files'][library_wire.TRANSFER] = copy(folder.parent, staging, library_wire.TRANSFER,
                library_wire.MAX_BYTES, source_name=library_wire.filename(lock['dependencies']))
            library_wire.verify(staging / library_wire.TRANSFER, lock)
        paths.write_new(staging / INDEX, encode(result))
        require(inspect(staging, selection, lock) == result, 'offline-transfer-incomplete')
        paths.publish_directory(staging, destination, 'destination-already-exists')
    return {'files': len(result['files']), 'bytes': sum(v['size'] for v in result['files'].values()),
            'channel': metadata['mode'], 'selection': receipt['selectionSha256']}


def verify_release(root, commit, receipt, verifier, meta, starter):
    require(isinstance(commit, str) and re.fullmatch('[a-f0-9]{40}', commit), 'release-tag-commit-required')
    version = meta['version']
    policy = verify.publisher_policy({'schemaVersion': 'latent.native-publisher-policy.v1',
        'repository': bundle.REPOSITORY, 'version': version, 'sourceCommit': commit, 'sourceRef': 'refs/tags/' + version,
        'purpose': 'release', 'workflow': verify.RELEASE_WORKFLOW}, version)
    raw = paths.read(root, release.SELECTION, release.MAX_SELECTION)
    proof = paths.read(root, 'developer-selection.sigstore.json', 1048576)
    identity = paths.digest_file(verifier.parent, verifier.name, 134217728)[0]
    bundle.verify_inventory(raw, proof, policy, root / 'trusted_root.jsonl', verifier, identity, subject=release.SELECTION)
    index = decode(raw)
    license_record = release.terms(paths.read(root, 'LICENSE', 65536), paths.read(root, 'NOTICE', 65536))
    release.check_selection(index, meta['policies'], license_record, tuple(meta['linuxVerifier']))
    require(str(index['developerRun']) == receipt['developerRun']
            and ('runtimeRun' not in receipt or str(index['nativeRun']) == receipt['runtimeRun']),
            'unexpected-release-run')
    row, = (r for r in index['bundles']['setup']['files'] if r['name'] == release.STARTER)
    require(meta['starter'] == 'sha256:' + row['sha256'], 'unexpected-release-starter')
    for role in [*receipt['bundles'], *(['native'] if 'runtimeRun' in receipt else [])]:
        for row in index['bundles'][role]['files']:
            require(paths.digest_file(root / role, row['name'], row['size']) == ('sha256:' + row['sha256'], row['size']),
                    'wrong-distribution-member')
    return {'releaseCommit': commit, 'developerSelectionSha256': digest(raw)}


def restore(source, directory, selection, verifier, starter, meta, lock=None):
    """Reconstruct authority from the installed wheel and independent verifier."""
    index = inspect(source, selection, lock)
    if lock and lock.get('dependencies'):
        with tempfile.TemporaryDirectory(dir=directory, prefix='library-') as scratch:
            copy(source, Path(scratch), library_wire.TRANSFER, library_wire.MAX_BYTES,
                 index['files'][library_wire.TRANSFER])
            library_wire.verify(Path(scratch) / library_wire.TRANSFER, lock)
    root = directory / 'inputs'
    paths.new_directory(root)
    for name, limit in allowed(selection).items():
        copy(source, root, name, limit, index['files'][name])
    with zipfile.ZipFile(starter) as archive:
        roots = archive.read('trusted_root.jsonl')
        paths.write_new(root / 'trusted_root.jsonl', roots)
        for name in ('LICENSE', 'NOTICE'):
            require(paths.read(root, name, 65536) == archive.read(name), 'different-license-or-notice')
        if script := inputs.workspace_script(sys.platform, selection['backend']):
            paths.write_new(root / script, archive.read(script))
    approved = directory / 'policies.json'
    paths.write_new(approved, encode(meta['policies']))
    paths.write_new(root / 'developer-policy.json', encode(meta['policies']['developer']))
    if selection['backend'] != 'client':
        paths.write_new(root / 'native-policy.json', encode(meta['policies']['runtime']))
    receipt = inputs.read_receipt(root, index['files']['candidate.json']['sha256'])
    require(receipt['language'] == selection['language'] and receipt['backend'] == selection['backend']
            and receipt['developerRun'] == str(meta['developerRun'])
            and (selection['backend'] == 'client' or
                 (receipt.get('profile', 'transaction') == selection['profile']
                  and receipt['runtimeRun'] == str(meta['nativeRun']))), 'different-transfer-product')
    candidate_review.products(receipt, sys.platform)
    if os.name == 'nt':
        require(receipt['linuxVerifierSha256'] == LINUX_GH, 'unexpected-linux-verifier')
    else:
        raw = paths.read(verifier.parent, verifier.name, 134217728)
        paths.write_new(root / 'gh-linux', raw)
        (root / 'gh-linux').chmod(0o700)
        receipt['linuxVerifierSha256'] = digest(raw)
    origin = {}
    if selection['channel'] == 'release':
        origin = verify_release(root, index['releaseCommit'], receipt, verifier, meta, starter)
    else:
        require(index['releaseCommit'] is None, 'release-identity-on-candidate')
    for name in ('LICENSE', 'NOTICE', 'candidate.json'):
        (root / name).unlink()
    paths.write_new(root / 'candidate.json', encode(receipt))
    authority = inputs.Authority(verifier, paths.digest_file(verifier.parent, verifier.name, 134217728)[0],
                                 root / 'trusted_root.jsonl', meta['version'])
    role = candidate_review.products(receipt, sys.platform)[0]
    manifest = authority.authenticate(root / role.directory, role)
    bundle.extract(root / role.directory, manifest, root / 'frontend')
    candidate_review.review(root, digest(encode(receipt)), approved, verifier, meta['sourceCommit'], roots)
    return {**receipt, 'selectionSha256': digest(encode(receipt)), **origin}


def distribution(receipt, manifest, replica=0):
    """Keep the original address for a healthy installation."""
    require(type(replica) is int and 0 <= replica < bundle.MAX_CACHED_BUNDLES, 'invalid installation copy')
    key = [receipt, manifest] if not replica else [receipt, manifest, replica]
    return 'distribution-' + digest(encode(key))[7:]


def identical(staged, previous):
    """Compare only the known selection. Never follow entries from a damaged installation."""
    import stat
    try:
        paths.private_root(previous)
        pending = [staged]
        while pending:
            parent = pending.pop()
            other = previous / parent.relative_to(staged)
            with paths.directory(other):
                if {p.name for p in other.iterdir()} != {p.name for p in parent.iterdir()}:
                    return False
                for item in parent.iterdir():
                    known = item.lstat()
                    if stat.S_ISDIR(known.st_mode):
                        pending.append(item)
                        continue
                    paths.regular(known)
                    old = (other / item.name).lstat()
                    paths.regular(old)
                    if known.st_mode != old.st_mode or known.st_size != old.st_size or (
                            paths.digest_file(parent, item.name, bundle.MAX_BUNDLE)
                            != paths.digest_file(other, item.name, bundle.MAX_BUNDLE)):
                        return False
        return True
    except (OSError, ValueError):
        return False


def publish(root, staged, receipt, manifest):
    """Place an authenticated copy before updating any reference to the current one."""
    from tools.dev_workflow import state
    state.atomic(staged, 'verified.json', receipt)
    for replica in range(bundle.MAX_CACHED_BUNDLES):
        target = root / distribution(receipt, manifest, replica)
        if not os.path.lexists(target):
            paths.publish_directory(staged, target, 'another-install-won')
            return target, replica
        if identical(staged, target):
            return target, replica
    raise ValueError('too many damaged copies, inspect lsf cache')


def repair_expansion(root, folder, receipt, selection):
    """An authenticated replacement archive can repair its own unpacked SDK only."""
    from tools import lsf_cache
    from tools.dev_workflow import state, toolkit_versions
    if selection['backend'] == 'client':
        return
    lang, profile = selection['language'], selection['profile']
    role = inputs.PROFILES[profile].directory(lang)
    key = sha(receipt['bundles'][role])
    slot = root / 'bundles' / key[7:]
    if not os.path.lexists(slot):
        return  # the normal frontend will install the missing expansion
    directory = folder / 'inputs'
    raw = paths.read(directory / role, 'developer-bundle.json', bundle.MAX_MANIFEST)
    inventory = decode(raw, bundle.MAX_MANIFEST)
    with state.lock(root, 'catalog.lock'), state.lock(root, 'bundle.lock'):
        try:
            bundle.executable_tree(slot, inventory)
            bundle.verify_cache(slot, inventory)
        except (ValueError, OSError):
            with toolkit_versions.exclusive(root):
                lsf_cache.repair(root, {'directory': str(directory), 'bundle': key, 'language': lang,
                    'profile': profile, 'version': receipt['version'], 'source': receipt['sourceCommit'],
                    'manifest': digest(encode(inventory)), 'receipt': receipt['selectionSha256']})


class Downloads:
    """Restart at a verified asset boundary, under the installer's writer lock.

    Never use a saved policy or index. Rows are from this invocation's fresh,
    publisher-authenticated selection. Only the unfinished portion is retained.
    """

    def __init__(self, store):
        self.store = store
        self.pending = store / 'pending-assets'
        self.used = set()
        self.reused_bytes = 0

    def find(self, role, row):
        expected = ('sha256:' + row['sha256'], row['size'])
        for parent, name in [(self.pending, row['sha256']), *(
                (d / 'inputs' / role, row['name']) for d in self.store.iterdir()
                if re.fullmatch('distribution-[a-f0-9]{64}', d.name))]:
            if os.path.lexists(parent / name):
                try:
                    if paths.digest_file(parent, name, bundle.MAX_BUNDLE) == expected:
                        return parent, name
                except (ValueError, OSError):
                    if parent == self.pending:
                        raise
                    continue  # never reuse or alter a damaged or linked installation
                if parent == self.pending:
                    # Only an unreferenced, change-detected staging file is disposable.
                    (parent / name).unlink()
        return None

    def __call__(self, selected, gh, directory):
        if not self.pending.exists():
            paths.new_directory(self.pending)
        paths.private_root(self.pending)
        paths.new_directory(directory)
        role = directory.name
        for row in selected.index['bundles'][role]['files']:
            source = self.find(role, row)
            if source is None:
                require(sum(1 for _ in self.pending.iterdir()) < 128, 'partial-download-quota-use-lsf-cache-prune')
                with tempfile.TemporaryDirectory(prefix='.part-', dir=self.store) as work:
                    parent = Path(work)
                    release.fetch(gh, parent, selected.index['version'], selected.catalog, {row['asset']: row['size']})
                    require(paths.digest_file(parent, row['asset'], row['size']) ==
                            ('sha256:' + row['sha256'], row['size']), 'release-asset-mismatch')
                    (parent / row['asset']).rename(self.pending / row['sha256'])
                source = self.pending, row['sha256']
            else:
                self.reused_bytes += row['size']
            if source[0] == self.pending:
                self.used.add(source[1])
            copy(source[0], directory, row['name'], row['size'],
                 {'size': row['size'], 'sha256': 'sha256:' + row['sha256']}, source_name=source[1])

    def finish(self):
        for name in self.used:
            with paths.directory(self.pending):
                paths.regular((self.pending / name).lstat())
                (self.pending / name).unlink()
