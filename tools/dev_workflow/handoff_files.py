"""A receipt authenticates the complete transfer, independent of any installation."""
from __future__ import annotations

from pathlib import Path
import stat

from . import paths
from .common import decode, digest, encode, integer, members, require, sha

PROFILE = 'latent.application.transfer.v1'
RECEIPT = 'latent.application.receipt.v1'
INDEX = 'handoff.json'
MAX_COUNT = 4096
MAX_BYTES = 512 * 1024 * 1024
MAX_ONE = 96 * 1024 * 1024
MAX_INDEX = 2 * 1024 * 1024
CHUNK = 2 * 1024 * 1024


def entry(raw):
    return {'size': len(raw), 'sha256': digest(raw)}


def write(directory: Path, name: str, raw: bytes):
    target = directory / paths.relative(name)
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    paths.write_new(target, raw)


def validate(files):
    require(isinstance(files, dict) and 0 < len(files) <= MAX_COUNT, 'handoff-file-limit')
    size, seen = 0, set()
    for name, row in files.items():
        key = paths.alias(paths.relative(name))
        require(key not in seen and not paths.excluded(name) and not key.startswith('.'), 'handoff-path-alias')
        seen.add(key)
        members(row, {'size', 'sha256'})
        size += integer(row['size'], 0, MAX_ONE)
        sha(row['sha256'])
    require(size <= MAX_BYTES, 'handoff-size-limit')
    return size


def tree(root):
    """Count even unexpected dotfiles and directories. No symlinks or alternate names."""
    pending = [root]
    files, aliases = {}, set()
    total = 0
    while pending:
        parent = pending.pop()
        with paths.directory(parent):
            for item in parent.iterdir():
                name = paths.relative(item.relative_to(root).as_posix())
                key = paths.alias(name)
                require(len(aliases) < 3 * MAX_COUNT and key not in aliases and not paths.excluded(name),
                        'artifact-tree-limit-or-collision')
                aliases.add(key)
                meta = item.lstat()
                require(not stat.S_ISLNK(meta.st_mode) and not getattr(meta, 'st_file_attributes', 0) & 0x400,
                        'artifact-link')
                if stat.S_ISDIR(meta.st_mode):
                    pending.append(item)
                else:
                    checksum, length = paths.digest_file(root, name, MAX_ONE)
                    total += length
                    require(len(files) < MAX_COUNT + 1 and total <= MAX_BYTES + MAX_INDEX, 'artifact-size-limit')
                    files[name] = {'sha256': checksum, 'size': length}
    return files


def read(directory, name, maximum=MAX_INDEX):
    return decode(paths.read(directory, name, maximum), maximum, maximum_items=100000)


def verify_package(directory, files, prefix, package, *, site=False):
    base = prefix + 'package/'
    manifest = read(directory, base + 'manifest.json')
    config = read(directory, base + 'config.json')
    require(files[base + 'manifest.json']['sha256'] == sha(package['packageDigest']) and
            files[base + 'config.json'] == {'sha256': manifest['config']['digest'], 'size': manifest['config']['size']}
            and config['kind'] == ('browser-assets' if site else 'capsule'), 'different-package-manifest')
    descriptors = manifest['layers']
    require(len(descriptors) == len(config['layers']) and len(descriptors) <= 256, 'unexpected-package-layers')
    names = {base + 'manifest.json', base + 'config.json'}
    for layer, descriptor in zip(config['layers'], descriptors, strict=True):
        name = base + 'layers/' + paths.relative(layer['path'])
        require(name not in names and files[name] == {'sha256': layer['digest'], 'size': layer['size']}
                and layer['digest'] == descriptor['digest'] and layer['size'] == descriptor['size']
                and layer['mediaType'] == descriptor['mediaType'], 'different-package-layer')
        names.add(name)
    require(names == {n for n in files if n.startswith(base)}, 'unexpected-package-content')
    if not site:
        require(config['componentDigest'] == package['componentDigest'] == files[prefix + 'component.wasm']['sha256'],
                'wrong-package-component')
        require(files[prefix + 'controller-sbom.json'] and sha(package['sbomInventoryDigest']),
                'unsigned-build-inventory-missing')
        observation = read(directory, prefix + 'build-observation.json')
        receipt = read(directory, prefix + 'controller-packaging.json')
        require(observation['componentDigest'] == package['componentDigest'] and
                observation['source']['snapshotDigest'] == files[prefix + 'source-inputs.json']['sha256'] and
                receipt['observation'] == files[prefix + 'build-observation.json']['sha256'] and
                receipt['packageDigest'] == package['packageDigest'], 'different-package-observation')
        capsule = read(directory, prefix + 'capsule.json')
        deployment = read(directory, prefix + 'deployment.json')
        require(capsule['metadata']['name'] == deployment['spec']['service']
                and capsule['component']['digest'] == deployment['spec']['release'] == package['componentDigest']
                and 'publication' not in deployment['spec'], 'invalid-deployment-input')


def receipt(data):
    return {'schemaVersion': RECEIPT, 'identity': digest(encode(data)), 'service': data['service'],
            'revision': data['revision'], 'authored': data['authored'], 'lock': data['lock'],
            'runtime': data['runtime'], 'toolkit': data['toolkit'], 'interface': data['interface'],
            'dependencies': data['dependencies'], 'package': data['package'],
            'sitePackage': data['sitePackage'], 'tests': data['tests']}


def verify(directory, trusted):
    raw = paths.read(directory, INDEX, MAX_INDEX)
    require(trusted.get('schemaVersion') == RECEIPT and trusted.get('identity') == digest(raw),
            'artifact-differs-from-trusted-receipt')
    data = decode(raw, MAX_INDEX, maximum_items=100000)
    require(data['schemaVersion'] == PROFILE and receipt(data) == trusted, 'inconsistent-transfer-receipt')
    files = data['files']
    validate(files)
    require(INDEX not in files and tree(directory) == {INDEX: entry(raw), **files}, 'handoff-files-changed')
    require(data['package'] or data['sitePackage'], 'empty-handoff')
    if data['package']:
        verify_package(directory, files, 'application/', data['package'])
        require(read(directory, 'application/deployment.json')['spec']['service'] == data['service']
                and files['application/wit-lock.json']['sha256'] == data['interface'], 'different-application')
    if data['sitePackage']:
        verify_package(directory, files, 'site/', data['sitePackage'], site=True)
    require(files['toolkit/sbom.spdx.json'] and any(n.startswith('toolkit/licenses/') for n in files),
            'missing-toolkit-notices')
    return data


def summary(data):
    package, site = data['package'] or {}, data['sitePackage'] or {}
    return {'service': data['service'], 'source': data['authored'], 'revision': data['revision'],
            'language': data['language'], 'runtime': data['runtime'], 'lock': data['lock'],
            'interface': data['interface'], 'component': package.get('componentDigest'),
            'package': package.get('packageDigest'), 'sbom': package.get('sbomInventoryDigest'),
            'staticPublicationPackage': site.get('packageDigest'), 'checks': data['tests'],
            'fileCount': len(data['files']), 'bytes': validate(data['files']),
            'signature': None, 'publication': None, 'deployment': None}
