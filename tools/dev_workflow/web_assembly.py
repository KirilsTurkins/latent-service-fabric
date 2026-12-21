"""Assemble explicit supplied files with the installed browser packager and isolated test trust."""
from __future__ import annotations

from pathlib import Path
import time

from . import paths, process, state, tool_inventory, web_capture
from .client import successful
from .common import decode, digest, encode, integer, require, sha


def ingress(port):
    integer(port, 1024, 65535)
    return {'formatVersion': 1, 'bind': f'127.0.0.1:{port}', 'transport': {'mode': 'loopback'},
            'authentication': {'mode': 'public-origins', 'origins': [
                {'authority': f'127.0.0.1:{port}', 'subject': 'site-browser', 'tenant': 'examples'}]},
            'limits': {'maximumConnections': 8, 'maximumExchanges': 2, 'maximumBufferBytes': 50331648,
                       'maximumRequestsPerConnection': 8, 'idleTimeoutMillis': 1000, 'headerTimeoutMillis': 1000}}


def assemble(base, cli, site, public, inventory):
    """Produce the same supplied-files observation consumed by the ordinary web package verifier."""
    paths.new_directory(base)
    started = int(time.time())
    assembler, length = paths.digest_file(cli.parent, cli.name, 256 * 1024 * 1024)
    tools = {'inventory': sha(inventory), 'assembler': assembler}
    inputs = base / 'inputs'
    report = web_capture.capture(site, public, tools, inputs)
    command = [str(cli), '--output', 'json', 'package', 'build', '--source', str(inputs / 'package-source.json'),
               '--input-root', str(inputs), '--sbom-inputs', str(inputs / 'sbom-inputs.json'),
               '--output-dir', str(base / 'package'), '--validate-web']
    result = process.run(command, base, timeout=60, maximum=1048576)
    require(result.returncode == 0, 'web-package-assembly-failed')
    summary = successful(decode(result.stdout, 1048576))
    require(summary['kind'] == 'browser-assets' and summary['componentDigest'] is None and
            summary['sbomInventoryDigest'] and summary['webBuildOutputs'], 'static-package-without-guest-required')
    outputs = summary['webBuildOutputs']
    source = next(item for item in report['observations'] if item['kind'] == 'source')
    materials = [{'name': 'package-assembler', 'digest': assembler, 'size': length}]
    for item in report['observations']:
        selected = {'source': 'source-snapshot', 'build': 'build-recipe', 'toolchain': 'toolchain-config'}[item['kind']]
        materials.append({'name': selected, 'size': item['size'], 'digest': item['digest']})
    raw = paths.read(inputs / 'metadata', 'static-observation.json')
    materials.append({'name': 'static-capture-observation', 'size': len(raw), 'digest': digest(raw)})
    require(paths.digest_file(cli.parent, cli.name, 256 * 1024 * 1024) == (assembler, length),
            'static-assembler-changed')
    observation = {'formatVersion': 1, 'buildType': 'https://latent.dev/build/web-package-assembly/v1',
        'source': {'repository': 'https://localhost.invalid/lsf/' + site.package, 'revision': source['digest'][7:],
                   'snapshotDigest': source['digest'], 'repositoryTrust': 'operator-asserted', 'capture': 'explicit-input-files'},
        'outputsDigest': outputs['digest'], 'outputsCount': outputs['count'], 'outputsBytes': int(outputs['bytes']),
        'materials': sorted(materials, key=lambda value: value['name']),
        'parameters': {'assembler': 'lsf-web-package-assembly', 'recipeVersion': 1, 'inputMode': 'explicit-supplied-files'},
        'startedAt': started, 'finishedAt': int(time.time()), 'reproducibility': 'not-checked', 'hermetic': False,
        'dependencyCompleteness': 'declared-inputs-incomplete'}
    paths.write_new(base / 'observation.json', encode(observation))
    return {'name': site.package, 'identity': web_capture.identity(site, public),
            'packageDigest': sha(summary['packageDigest']), 'assetsDigest': report['assetsDigest'],
            'manifestDigest': report['webManifestDigest']}


def signed(record, web):
    frontend = record.get('frontend')
    require(frontend and frontend['name'] == web['name'] and frontend['renderer'] is None
            and frontend['packageDigest'] == web['packageDigest'] and frontend['assetsDigest'] == web['assetsDigest']
            and frontend['manifestDigest'] == web['manifestDigest'], 'different-web-package-signed')
    return frontend['name']


def sign_site(root: Path, descriptor: dict, tools: Path, web: dict):
    target = root / 'test-signing'
    require(root.name.startswith('test-') and not web['api'] and not (root / 'last-build.json').exists()
            and not (root / 'project.json').exists(), 'static-signing-requires-a-fresh-owned-node')
    pins = [item for item in descriptor['build']['tools'] if item['name'] == 'test-signer']
    require(len(pins) == 1 and pins[0]['path'] == 'sdk/bin/capsule-test-signer', 'static-signer-tool-required')
    inventory = tool_inventory.check(tools, descriptor, 'linux-x86_64')
    require(inventory and inventory == web['inventory'], 'web-signer-inventory-changed')
    intent = {'web': web, 'inventory': inventory, 'signer': pins[0]['sha256']}
    if (root / 'test-signing-intent.json').exists():
        require(state.load(root, 'test-signing-intent.json') == intent, 'different-static-signing-intent')
    else:
        require(not target.exists(), 'new-test-signing-output-required')
        state.atomic(root, 'test-signing-intent.json', intent)
        command = [str(tools / pins[0]['path']), 'demo-sign-static', str(target), str(root / 'browser')]
        result = process.run(command, root, timeout=60, maximum=1048576)
        require(result.returncode == 0, 'web-test-signing-failed')
        require(tool_inventory.check(tools, descriptor, 'linux-x86_64') == inventory, 'web-signer-inventory-changed')
    receipt = decode(paths.read(target, 'release-set.json'))
    require(receipt['tenant'] == 'examples' and receipt['releases'] == []
            and receipt['schemaVersion'] == 'latent.capsule.demo.v1'
            and receipt['trust'] == 'isolated-short-lived-demo-only' and time.time() < receipt['expiresAtUnixSeconds']
            and receipt['policyDigest'] == digest(paths.read(target, 'policy.json')), 'web-signature-scope')
    signed(receipt, web)
    return {'web': web, 'trust': receipt['trust'], 'expiresAtUnixSeconds': receipt['expiresAtUnixSeconds'],
            'policySha256': receipt['policyDigest']}
