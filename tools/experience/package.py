"""Create the probe and candidate installation requirement at the approved tool source."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from tools import build_dev_candidate
from tools.dev_workflow import candidate_release
from tools.dev_workflow.common import digest, require

ROOT = Path(__file__).resolve().parents[2]

# Only code used by the independent measurements. No compiler, template,
# source starter, project materializer, workspace installer or SDK is included.
SUPPORT = ('compact_budget', 'application_dependencies', 'application_dependency_store', 'build_process',
           'build_process_signals', 'build_process_windows', 'build_process_linux', 'build_snapshot',
           'guest_resources', 'rust_capsule_project')
VALIDATION = ('__init__', 'common', 'beta0_templates', 'compact_model', 'compact_methods', 'compact_requirements', 'dependencies',
              'project', 'paths', 'process', 'state', 'windows', 'snapshot', 'transaction_binding',
              'http_fixture', 'secret_fixture', 'local_service_fixture', 'resource_inputs', 'diagnostics',
              'build', 'build_cache', 'build_artifacts', 'tool_inventory', 'tool_manifest', 'order_draft')


def probe(destination):
    modules = [*SUPPORT, *('dev_workflow/' + name for name in VALIDATION)]
    modules.extend('experience/' + path.stem for path in sorted((ROOT / 'tools/experience').glob('*.py'))
                   if path.name not in ('package.py', 'linux_host.py'))
    files = {'tools/' + name + '.py': (ROOT / 'tools' / (name + '.py')).read_bytes() for name in modules}
    from . import article
    for language in article.LANGUAGES:
        article.example(language)
    article.scoped_inputs()
    for name in (article.GUIDE, article.ACCESS):
        files['tools/experience/' + name] = article.guide(name).encode()
    files.update({'tools/__init__.py': b'', '__main__.py':
        b'from tools.experience.main import main\nraise SystemExit(main())\n',
        'LICENSE': (ROOT / 'LICENSE').read_bytes(), 'NOTICE': (ROOT / 'NOTICE').read_bytes()})
    with zipfile.ZipFile(destination, 'x') as output:
        for name, raw in sorted(files.items()):
            output.writestr(zipfile.ZipInfo(name, (2026, 12, 19, 0, 0, 0)), raw, compress_type=zipfile.ZIP_DEFLATED)


def prepare(support, selection, conductor):
    source = selection['sourceCommit']
    require(source == conductor == selection['conductorSourceCommit'], 'candidate launcher and conductor must match')
    estimates = {name: row['size'] for name, row in selection['downloads']['archives'].items()}
    require(set(candidate_release.products(selection['approvedDeveloperPolicy']['version'])) | {'native'} == estimates.keys(), 'incomplete schedule')
    policies = {'developer': selection['approvedDeveloperPolicy'], 'runtime': selection['approvedRuntimePolicy']}
    require(selection['independentPolicyApproved'] is True and selection['consentProvisionAndInstall'] is True and
            {source} == {v['sourceCommit'] for v in policies.values()}, 'explicit matching candidate approvals required')
    starter = support / candidate_release.STARTER
    build_dev_candidate.build(starter, source)
    # The checked-out source must rebuild the exact archive from the selected
    # publisher. The public starter authenticates it and both runs before
    # emitting the candidate wheel, just as on a developer's machine.
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        policy = path / 'approved.json'
        policy.write_bytes(json.dumps(policies).encode())
        dist = path / 'candidate'
        subprocess.run([sys.executable, '-I', '-B', str(starter.absolute()), 'launcher', '--policies', str(policy),
                        '--developer-run', str(selection['candidateRuns']['developer']['id']),
                        '--runtime-run', str(selection['candidateRuns']['runtime']['id']), '--output', str(dist)],
                       check=True, timeout=360)
        wheel = support / candidate_release.wheel_name(policies['developer']['version'])
        raw = (dist / wheel.name).read_bytes()
        with zipfile.ZipFile(dist / wheel.name) as archive:
            require(json.loads(archive.read('latent_service_fabric/install.json'))['bytesByRole'] == estimates,
                    'candidate roles changed during qualification')
        wheel.write_bytes(raw)
        (support / 'install.txt').write_bytes((dist / 'install.txt').read_bytes())
    probe(support / 'experience.pyz')
    browser = support / 'browser'
    browser.mkdir()
    for name in ('browser.mjs', 'package.json', 'package-lock.json'):
        (browser / name).write_bytes((ROOT / 'tools/static_api' / name).read_bytes())
    (support / 'experience_linux.py').write_bytes((ROOT / 'tools/experience/linux_host.py').read_bytes())
    print('Prepared isolated launcher and measurements', source, digest(wheel.read_bytes()))


if __name__ == '__main__':
    folder = Path(os.environ['RUNNER_TEMP']) / 'packaged-support'
    prepare(folder, json.loads((folder / 'selection.json').read_text('utf-8')), os.environ['GITHUB_SHA'])
