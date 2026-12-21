"""Read the accepted build only. A signer, a log and a node database are never transfer roots."""
from __future__ import annotations

import base64
import os

from . import build, handoff_files as files, paths, snapshot, state
from .common import decode, digest, integer, members, require, sha

OBSERVED = ('BUILD-COMPLETE.json', 'build-observation.json', 'compiler-build-observation.json',
            'compiler-BUILD-COMPLETE.json', 'controller-packaging.json', 'controller-sbom.json',
            'source-inputs.json', 'package-source.json', 'package-inputs.json', 'deployment.json')


def selection(root, requested):
    members(requested, {'build', 'site'}, {'provider', 'portable'})
    if 'portable' in requested:
        require(requested['portable'] is True and requested['build'] and requested['site'] is None
                and 'provider' not in requested, 'portable-build-required')
    if 'provider' in requested:
        require(requested['provider'] is True and requested['build'] and not requested['site'], 'provider-build-required')
    require(requested['build'] or requested['site'], 'no-owned-package')
    entries = {}
    application = publication = None

    def add(prefix, parent, names):
        for name in sorted(set(names)):
            paths.relative(name)
            require(name.split('/')[0] not in ('runtime', 'test-signing', 'logs', 'build-cache')
                    and not paths.excluded(name), 'handoff-path-not-allowed')
            entries[prefix + '/' + name] = (parent, name)

    if requested['build']:
        saved = state.load(root, 'project.json')
        source, receipt = build.accepted(root, saved)
        require(sha(requested['build']) == receipt['buildKey'] and
                saved['descriptor']['artifacts']['packageRoot'] == 'output/package', 'wrong-accepted-build')
        output = source / 'output'
        package = receipt['package']
        application = {k: sha(package[k]) for k in ('packageDigest', 'componentDigest', 'sbomInventoryDigest')}
        require(application['componentDigest'] == receipt['artifacts']['component'], 'different-build-output')
        if requested.get('portable'):
            names = ('output/component.wasm', 'output/capsule.json', 'output/contracts.json')
            require(tuple(saved['descriptor']['artifacts'][key] for key in ('component', 'capsule', 'contracts'))
                    == names, 'portable-output-boundary')
            add('application', source, names)
            return entries, application, None
        recipe = decode(paths.read(output, 'package-source.json'))
        names = [paths.relative(item['source']) for item in recipe['layers']]
        require(all(name.split('/')[0] not in ('logs', 'package') for name in names), 'unportable-recipe')
        if requested.get('provider'):
            require(saved['descriptor']['language'] == 'c' and 'executableApproval' not in receipt
                    and 'dependencyInputs' not in saved['descriptor'], 'unsupported-provider-build')
            for key, path in saved['descriptor']['artifacts'].items():
                require(path.startswith('output/'), 'provider-output-boundary')
                if key != 'packageRoot':
                    names.append(path.removeprefix('output/'))
        add('application', output, [*names, *OBSERVED, *snapshot.inventory(output, ['package'], ())])
    if requested['site']:
        site = state.load(root, 'web-package.json')
        require(sha(requested['site']) == site['packageDigest'], 'wrong-site-package')
        publication = {key: site[key] for key in ('name', 'identity', 'packageDigest', 'assetsDigest', 'manifestDigest')}
        add('site', root / 'browser', snapshot.inventory(root / 'browser', ['inputs', 'package', 'observation.json'], ()))
    return entries, application, publication


def serve(root, arguments):
    members(arguments, {'selection'}, {'part'})
    entries, application, publication = selection(root, arguments['selection'])
    if 'part' not in arguments:
        index = {}
        for name, (directory, path) in entries.items():
            checksum, size = paths.digest_file(directory, path, files.MAX_ONE)
            index[name] = {'sha256': checksum, 'size': size}
        files.validate(index)
        result = {'files': index, 'package': application, 'sitePackage': publication}
        if arguments['selection'].get('provider'):
            # No compiler logs, host paths or operator material cross this boundary.
            receipt = state.load(root, 'last-build.json')['receipt']
            result['receipt'] = {k: receipt[k] for k in (
                'schemaVersion', 'buildKey', 'source', 'recipe', 'artifacts', 'attempt', 'packager', 'package',
                'host', 'hostAbi', 'target', 'template', 'authority')}
        return result
    request = members(arguments['part'], {'chunks'})
    todo = request['chunks']
    require(isinstance(todo, list) and 1 <= len(todo) <= 128, 'handoff-part-limit')
    result, count = [], 0
    for part in todo:
        members(part, {'file', 'offset', 'size'})
        offset = integer(part['offset'], 0, files.MAX_ONE)
        size = integer(part['size'], 0, files.CHUNK)
        count += size
        require(count <= files.CHUNK and part['file'] in entries, 'handoff-chunk-limit')
        directory, path = entries[part['file']]
        with paths.opened(directory, path) as selected:
            raw = os.pread(selected, size, offset)
        require(len(raw) == size, 'handoff-chunk-incomplete')
        result.append({'data': base64.b64encode(raw).decode('ascii'), 'sha256': digest(raw)})
    return {'chunks': result}
