"""Compiler-free authenticated tools for an owned static publication."""
from __future__ import annotations

from . import candidate_inputs as inputs, paths, project, tool_manifest
from .common import HOST_ABI, decode, digest, encode, identifier, members, require, sha

SCHEMA = 'latent.dev.static-site.v1'
SIGNER = 'sdk/bin/capsule-test-signer'


def read(slot, inventory):
    product = inputs.Product('typescript-site', 'developer-typescript-site-tools', inputs.LINUX,
                             'typescript', inputs.SITE)
    inputs.verify_role(product, inventory)
    entries = {row['path']: row for row in inventory['files']}
    raw = paths.read(slot, 'guest-tools.json', tool_manifest.MAX_DOCUMENT)
    require(digest(raw) == entries['guest-tools.json']['sha256'], 'site tool inventory changed')
    tools = tool_manifest.validate(decode(raw, tool_manifest.MAX_DOCUMENT), 'typescript',
                                   project.LANGUAGES['typescript'], inputs.LINUX)
    require(tools['sourceCommit'] == inventory['sourceCommit'] and
            {row['path'] for row in tools['files']} == inputs.SITE_BINARIES and
            all((row['size'], row['sha256']) == (entries[row['path']]['size'], entries[row['path']]['sha256'])
                for row in tools['files']), 'different site tool distribution')
    return entries


def descriptor(name, source, inventory, signer):
    """No executable recipe or component identity exists for static files."""
    require(identifier(name) == name and name.endswith('-site'), 'static site name required')
    return {'schemaVersion': SCHEMA, 'language': 'typescript', 'tenant': 'examples', 'name': name,
            'service': 'examples/' + name, 'hostAbi': HOST_ABI,
            'template': {'revision': source, 'ownerIssue': project.LANGUAGES['typescript']},
            'build': {'inventory': {'path': 'guest-tools.json', 'sha256': sha(inventory)},
                      'tools': [{'name': 'test-signer', 'path': SIGNER, 'sha256': sha(signer)}]}}


def validate(value):
    members(value, {'schemaVersion', 'language', 'tenant', 'name', 'service', 'hostAbi', 'template', 'build'})
    build = members(value['build'], {'inventory', 'tools'})
    items = build['tools']
    require(isinstance(items, list) and len(items) == 1, 'one static signer required')
    require(value == descriptor(value['name'], members(value['template'], {'revision', 'ownerIssue'})['revision'],
                                members(build['inventory'], {'path', 'sha256'})['sha256'],
                                members(items[0], {'name', 'path', 'sha256'})['sha256']),
            'invalid static tool selection')
    return value


def template(slot, inventory, spec, origin):
    from .compact_model import Pins
    from .compact_project import Template
    require(spec.language == 'typescript' and spec.tenant == 'examples' and not origin.get('dependencies'),
            'site tools cannot host guest code')
    entries = read(slot, inventory)
    preset = entries['guest-tools.json']['sha256']
    recipe = descriptor(spec.name, inventory['sourceCommit'], preset, entries[SIGNER]['sha256'])
    return Template(Pins.selected(spec, inventory, preset, **origin), recipe, {})
