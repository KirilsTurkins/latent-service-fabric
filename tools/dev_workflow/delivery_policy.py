"""Operator-side verification. Only independently selected files carry authority."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import time

from . import handoff_files as files, paths, process
from .client import Client, successful
from .common import decode, digest, encode, require


def absolute(value):
    return paths.absolute(Path(os.path.abspath(value)))


def location(value, artifact):
    path = absolute(value)
    require(not path.is_relative_to(artifact), 'choose operator inputs separately from the transfer')
    return path


def local(binary, home, *arguments, transaction=False):
    selected = ['--phase4'] if transaction else []
    result = process.run([str(binary), '--output', 'json', *selected, *map(str, arguments)], home,
                         timeout=90, maximum=1048576)
    require(result.returncode == 0, 'operator-' + '-'.join(map(str, arguments[:2])) + '-rejected')
    return successful(decode(result.stdout, 1048576))


def operator(config, tenant):
    with paths.opened(config.parent, config.name) as fd:
        meta = os.fstat(fd)
        require(meta.st_uid == os.geteuid() and not meta.st_mode & 0o077, 'protect the operator client file')
    raw = paths.read(config.parent, config.name)
    doc = decode(raw)
    matches = [p for p in doc['profiles'] if p['name'] == doc.get('defaultProfile')]
    require(len(matches) == 1 and matches[0]['tenant'] == tenant, 'wrong-default-operator-tenant')
    return digest(raw), matches[0]['endpoint']


def isolated(test, config, endpoint, policy, evidence, data):
    """The disposable signer is valid only on its own explicitly selected loopback test node."""
    root = absolute(test)
    paths.private_root(root)
    require(re.fullmatch('test-[a-f0-9]{24}', root.name) and config == root / 'runtime/config/client/client.json'
            and policy == root / 'test-signing/policy.json' and evidence.is_relative_to(root / 'test-signing'),
            'disposable-evidence-needs-its-original-test-node')
    from .node_test_profile import signed_target
    node = files.read(root, 'runtime/config/node.json')
    require(endpoint == 'http://' + node['bind'] and re.fullmatch(r'127\.0\.0\.1:\d+', node['bind']) and
            signed_target(root, root, node), 'different-test-target')
    release = files.read(root, 'test-signing/release-set.json')
    require(release['trust'] == 'isolated-short-lived-demo-only' and release['expiresAtUnixSeconds'] > time.time()
            and release['policyDigest'] == paths.digest_file(policy.parent, policy.name)[0]
            and any(row['packageDigest'] == data['package']['packageDigest'] for row in release['releases']),
            'wrong-test-release')


def signed(binary, home, artifact, data, policy, evidence, *, test=False):
    require(data['package'], 'select the static publication workflow for a site-only transfer')
    tenant = data['service'].split('/')[0]
    proof = local(binary, home, 'package', 'verify', artifact / 'application/package',
                  '--policy', policy, '--evidence-root', evidence, '--evidence-index', evidence / 'index.json',
                  '--tenant', tenant, transaction=data['runtime']['profile'] != 'standard')
    require(proof['tenant'] == tenant and all(proof[k] == data['package'][k] for k in
            ('packageDigest', 'componentDigest', 'sbomInventoryDigest')) and int(proof['validUntilUnixSeconds']) > time.time(),
            'wrong-signed-package-or-expired-evidence')
    demo = (proof['publisher'] == 'local-demo-publisher', proof['builder'] == 'local-demo-builder')
    require(demo == (test, test), 'disposable-identity-rejected-use-independent-publisher-and-builder')
    return {k: proof[k] for k in ('publisher', 'builder', 'policyDigest', 'signatureDigest',
                                   'provenanceDigest', 'validUntilUnixSeconds')}


def read_inputs(args):
    artifact = absolute(args.artifact)
    receipt = location(args.receipt, artifact)
    trusted = files.read(receipt.parent, receipt.name)
    data = files.verify(artifact, trusted)
    return artifact, trusted, data


def connection(values, home, service):
    require(sys.platform == 'linux', 'use the installed Linux operator client')
    config = absolute(values['config'])
    binary = absolute(values['cli'])
    tenant = service.split('/')[0]
    identity, endpoint = operator(config, tenant)
    require(identity == values['configIdentity'] and values['binary'] ==
            paths.digest_file(binary.parent, binary.name, 256 * 1024 * 1024)[0],
            'operator-environment-changed')
    cli = Client(binary, config, home, phase4=values['transaction'])
    cli.pin_config(identity)
    return cli, endpoint


def select(args, home):
    artifact, trusted, data = read_inputs(args)
    require(sys.platform == 'linux', 'use the installed Linux operator client')
    require(data['tests'].get('status') == 'passed' and data['tests'].get('revision') == data['revision']
            and data['tests'].get('selection') == {'build': data['build'],
                'site': (data['sitePackage'] or {}).get('packageDigest')}, 'missing-matching-test-receipt')
    require(data['package'], 'use the static release workflow for a site')
    config = location(args.config, artifact)
    binary = location(absolute(args.cli).resolve(strict=True), artifact)
    policy = location(args.policy, artifact)
    evidence = location(args.evidence, artifact)
    profile = data['runtime']['profile']
    name = data['service'].split('/')[0]
    config_sha, endpoint = operator(config, name)
    transaction = profile != 'standard'
    profile_doc = None
    if args.deployment:
        selected = location(args.deployment, artifact)
        profile_doc = files.read(selected.parent, selected.name, 65536)
    proposed = files.read(artifact, 'application/deployment.json', 65536)
    if profile_doc is not None:
        require(proposed['metadata'] == profile_doc['metadata'] and
                all(profile_doc['spec'][k] == proposed['spec'][k] for k in ('service', 'release')) and
                'publication' not in profile_doc['spec'], 'environment-cannot-change-release-or-service')
        proposed = profile_doc
    require(not transaction or profile_doc and proposed['spec'].get('grants'),
            'transaction-deployment-needs-explicit-namespace-and-grants')
    if args.test_node:
        isolated(args.test_node, config, endpoint, policy, evidence, data)
    verified = signed(binary, home, artifact, data, policy, evidence, test=bool(args.test_node))
    validation = location(args.deployment, artifact) if args.deployment else artifact / 'application/deployment.json'
    local(binary, home, 'validate', 'deployment', validation,
          '--capsule', artifact / 'application/capsule.json', '--component', artifact / 'application/component.wasm',
          transaction=transaction)
    values = {'artifact': str(artifact), 'receipt': str(location(args.receipt, artifact)),
              'cli': str(binary), 'config': str(config), 'policy': str(policy), 'evidence': str(evidence),
              'deployment': str(validation) if args.deployment else None,
              'incarnation': args.incarnation, 'test_node': str(absolute(args.test_node)) if args.test_node else None, 'transaction': transaction,
              'configIdentity': config_sha, 'binary': paths.digest_file(binary.parent, binary.name, 256 * 1024 * 1024)[0],
              'proofs': digest(encode(files.tree(evidence))), 'policyFile': paths.digest_file(policy.parent, policy.name)[0]}
    return values, trusted, data, proposed, verified
