"""Assemble the dependency-free lsf console command from verified setup bytes."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
from pathlib import Path
import zipfile

from tools.dev_workflow import bundle, candidate_release as release, paths
from tools.dev_workflow.common import digest, encode, require


def write(directory: Path, starter: Path, approved: dict, *, estimates: dict,
          developer_run: int, native_run: int, candidate=False, linux_pin=None) -> Path:
    version = approved['developer']['version']
    commit = approved['developer']['sourceCommit']
    require(approved['runtime']['version'] == version and approved['runtime']['sourceCommit'] == commit,
            'installer-policy-identity')
    wheel = release.wheel_name(version)
    dist = wheel.removesuffix('-py3-none-any.whl') + '.dist-info/'
    package = 'latent_service_fabric/'
    data = paths.read(starter.parent, starter.name, release.MAX_STARTER)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        require(commit.encode() in archive.read('__main__.py'), 'different-installer-source')
        # All runtime code comes from the same signed starter. A checkout can
        # transport it but cannot silently supply an alternative launcher.
        code = archive.read('tools/lsf_launcher.py')
        license_text = archive.read('LICENSE')
        notice = archive.read('NOTICE')
    if linux_pin is None:
        from tools.prepare_dev_packaged_probe import VERIFIERS
        linux_pin = VERIFIERS['linux']
    metadata = {'linuxVerifier': linux_pin, 'version': version, 'sourceCommit': commit, 'starter': digest(data),
                'mode': 'candidate' if candidate else 'release', 'bytesByRole': estimates,
                'developerRun': developer_run, 'nativeRun': native_run, 'policies': approved}
    files = {
        package + '__init__.py': b'',
        package + '__main__.py': b'from .launcher import main\nraise SystemExit(main())\n',
        package + 'launcher.py': code,
        package + release.STARTER: data,
        package + 'install.json': encode(metadata),
        dist + 'licenses/LICENSE': license_text,
        dist + 'licenses/NOTICE': notice,
        dist + 'entry_points.txt': b'[console_scripts]\nlsf = latent_service_fabric.launcher:main\n',
        dist + 'WHEEL': b'Wheel-Version: 1.0\nGenerator: lsf\nRoot-Is-Purelib: true\nTag: py3-none-any\n',
        dist + 'METADATA': ('Metadata-Version: 2.4\nName: latent-service-fabric\nVersion: ' + wheel.split('-')[1]
                            + '\nRequires-Python: >=3.13\nLicense-Expression: Elastic-2.0\n'
                            'License-File: licenses/LICENSE\nLicense-File: licenses/NOTICE\n'
                            'Summary: Verified LSF developer launcher\n\n').encode(),
    }
    manifest = io.StringIO()
    table = csv.writer(manifest, lineterminator='\n')
    for name, raw in sorted(files.items()):
        pin = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')
        table.writerow([name, 'sha256=' + pin, len(raw)])
    table.writerow([dist + 'RECORD', '', ''])
    files[dist + 'RECORD'] = manifest.getvalue().encode()
    # Store, do not re-compress. The selection must reproduce across OS and
    # zlib builds from the same original signed application and metadata.
    result = io.BytesIO()
    with zipfile.ZipFile(result, 'w') as archive:
        for name, raw in sorted(files.items()):
            item = zipfile.ZipInfo(name, (2026, 12, 18, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, raw)
    target = directory / wheel
    paths.write_new(target, result.getvalue())
    return target


def requirements(selection: dict) -> bytes:
    version = selection['version']
    wheel = release.wheel_name(version)
    record, = (r for r in selection['bundles']['setup']['files'] if r['asset'] == wheel)
    return ('--no-index\n--only-binary=:all:\n--require-hashes\n'
            f'https://github.com/{bundle.REPOSITORY}/releases/download/{version}/{wheel} '
            f'--hash=sha256:{record["sha256"]}\n').encode()
