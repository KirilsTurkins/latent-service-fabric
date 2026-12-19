"""Import only verified immutable build outputs from this application's last revision."""
from __future__ import annotations

from pathlib import Path
import tempfile

from . import build, build_artifacts, build_cache, helper_revision, paths, snapshot, state
from .common import MAX_SNAPSHOT, decode, digest, members, require, sha


def previous(root, prior):
    context = helper_revision.validate(prior)
    source = state.workspace(root.parent, context['workspace'])
    require(root != source and root.parent.name == helper_revision.DIRECTORY
            and state.load(source, helper_revision.OWNER) == context
            and helper_revision.compiler_root(source) == helper_revision.compiler_root(root)
            and not state.purge_pending(source) and not state.helper_purged(source),
            'different-web-build-owner')
    return source


def copy(source, destination, selected):
    total = 0
    for name in snapshot.inventory(source, selected, ()):
        raw = paths.read(source, name, MAX_SNAPSHOT)
        total += len(raw)
        require(total <= 2 * MAX_SNAPSHOT, 'web-reuse-output-limit')
        target = destination / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        paths.write_new(target, raw)


def component(root, args, descriptor):
    """Seed the ordinary cache. Its source, recipe, packager and artifact checks still run."""
    members(args, {'action', 'descriptor', 'prior', 'buildKey'})
    source = previous(root, args['prior'])
    key = sha(args['buildKey'])
    require(descriptor['language'] == 'typescript' and descriptor['build']['outputRoot'] == 'output',
            'typescript-web-api-required')
    with state.lock(source):
        saved = state.load(source, 'project.json')
        require(saved['descriptor'] == descriptor, 'different-api-recipe')
        working, receipt = build.accepted(source, saved)
        require(receipt['buildKey'] == key and 'executableApproval' not in receipt, 'different-web-build')
        record = decode(paths.read(working, 'snapshot.json'))
        snapshot.validate(record)
        require(record['identity'] == receipt['source'] and 'capturedInputs' not in record, 'different-web-source')
        builds = root / 'builds'
        if not builds.exists():
            paths.new_directory(builds)
        target = builds / working.parent.name
        if not target.exists():
            require(not any(builds.iterdir()), 'seed-only-a-new-revision')
            with tempfile.TemporaryDirectory(dir=root) as temp:
                staging = Path(temp) / target.name
                paths.new_directory(staging)
                destination = staging / 'source'
                files = {f['path']: paths.read(working, f['path']) for f in record['files']}
                snapshot.materialize(destination, record, files)
                copy(working, destination, ['output', 'build-receipt.json'])
                if (working.parent / 'tool-inventory.json').exists():
                    copy(working.parent, staging, ['tool-inventory.json'])
                state.atomic(staging, 'attempt.json', build_cache.owner(working.parent))
                build_artifacts.verify_receipt(destination, descriptor, receipt)
                paths.publish_directory(staging, target, 'web-build-cache-race')
        require(build_cache.owner(target)['key'] == key, 'different-api-build')
    return {'buildKey': key}


def assets(root, prior, expected):
    source = previous(root, prior)
    with state.lock(source):
        package = state.load(source, 'web-package.json')
        require(all(package[name] == expected[name] for name in ('identity', 'inventory', 'descriptor')),
                'different-web-package')
        with tempfile.TemporaryDirectory(dir=root) as temp:
            staging = Path(temp) / 'browser'
            paths.new_directory(staging)
            copy(source / 'browser', staging, ['package', 'inputs', 'observation.json'])
            observation = decode(paths.read(staging, 'observation.json'))
            materials = {row['name']: row['digest'] for row in observation['materials']}
            require(materials['static-capture-observation'] ==
                    digest(paths.read(staging, 'inputs/metadata/static-observation.json')),
                    'different-asset-observation')
            paths.publish_directory(staging, root / 'browser', 'web-package-race')
        return {key: package[key] for key in ('name', 'identity', 'packageDigest', 'assetsDigest', 'manifestDigest')}
