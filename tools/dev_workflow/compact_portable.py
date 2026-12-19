"""Run compact application tests on the verified desktop Wasmtime host."""
from __future__ import annotations

import os
from pathlib import Path
import platform
import tempfile

from . import compact_package, compact_project, compact_store, compact_tests, portable, snapshot
from .common import HOST_ABI, require, sha

OUTPUTS = ('component', 'capsule', 'contracts')


def decision(view, installation):
    require(view.spec.profile == 'standard' and view.descriptor['hostAbi'] == HOST_ABI
            and not view.access, 'portable tests need a standalone capsule without provider grants')
    local = 'wsl2' if os.name == 'nt' else 'linux'
    require(installation['backend'] == local and platform.machine().lower() in ('amd64', 'x86_64')
            and installation.get('frontendManifest'), 'use the verified local Windows or Linux installation')
    return compact_store.Decision('portable',
        'Run this revision in the local Wasmtime test host without node admission or deployment',
        {'revision': view.identity, 'frontend': sha(installation['frontendManifest']),
         'toolkit': view.pins.manifest, 'backend': local, 'hostAbi': HOST_ABI})


def exercise(owner, build, selection):
    """Only three authenticated outputs and the bounded scenario projection are needed."""
    view, installation = owner.view, owner.installation
    require(decision(view, installation) in owner.decisions, 'explicit portable execution approval required')
    owner.check()
    descriptor = view.descriptor
    expected = {key: sha(build['artifacts'][key]) for key in OUTPUTS}
    names = {'application/' + descriptor['artifacts'][key]: value for key, value in expected.items()}
    files = {path: raw for path, raw in view.files.items() if path.startswith('tests/')}
    request = {'build': build['buildKey'], 'site': None, 'portable': True}

    def reserve(index):
        require(len(names) == len(OUTPUTS) and {k: v['sha256'] for k, v in index.items()} == names,
                'portable inputs differ from the accepted build')

    with tempfile.TemporaryDirectory(prefix='portable-', dir=owner.root) as work:
        root = Path(work)
        inputs = root / 'suite'
        snapshot.materialize(inputs, compact_project.snapshot_of(files), files)
        meta = compact_package.receive(root, owner.connection, request, owner.check, reserve=reserve)
        require(meta['package']['componentDigest'] == expected['component'], 'portable component changed')
        binary = compact_store.frontend_tool(installation, 'latent-portable-test-host')
        owner.check()
        def run(capture):
            return portable.execute(binary, inputs, root / 'application', descriptor, selection,
                host_identity={'frontend': installation['frontendManifest'], 'sourceCommit': installation['source']},
                diagnostic_observer=capture)

        report = compact_tests.capture_results(run, 'raw' if getattr(owner, 'raw', False) else 'errors')
        owner.check()
        require(report['environment'] == 'portable' and report['identity']['artifacts'] == expected
                and report['identity']['productionNode'] is False, 'unexpected portable result identity')
        results = compact_tests.explain(view, report)['results']
        passed = report['passed'] and bool(results) and all(t['status'] == 'passed' for t in results)
        return {'environment': 'portable', 'passed': passed, 'tests': results, 'cleanup': report['cleanup'],
                'excludedChecks': report['excludedChecks'], 'productionNode': False,
                'next': 'lsf test' if passed else 'lsf test --list'}
