"""Capture an ordinary outside Go module beneath the published SMTP workload."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

from tools.sdk_resolution_cost import timed_resolve
from tools.go_application_dependencies import module_path, resolve
from tools.go_dependency_authoring import review
from tools.go_native_authoring import create_lock, edit
from tools.rust_capsule_project import ROOT, digest


def entry_source(module: str) -> bytes:
    imported = json.dumps(module_path(module))
    return (f'package export_examples_go_standard_network_api\n\nimport mail {imported}\n\n'
            'func Run(which uint32, input string) string { return mail.Run(which, input) }\n').encode()


def capture(project: Path, candidate: Path, module: str, original: dict[str, bytes], go: Path, *, reviewed_downloads=None):
    entry = entry_source(module)
    (project / 'src/main.go').write_bytes(entry)
    # The source contains only standard and published Go APIs. Its package
    # name need not match the module path. The file stays byte-for-byte intact.
    with tempfile.TemporaryDirectory(prefix='outside-go-mail-') as name:
        library = Path(name).resolve()
        if library.is_relative_to(ROOT) or library.is_relative_to(project):
            raise ValueError('outside-Go-SMTP-source-must-be-external')
        header = b'module wit_component\n'
        if not original['go.mod'].startswith(header):
            raise ValueError('outside-Go-SMTP-original-module')
        (library / 'go.mod').write_bytes(f'module {module}\n'.encode() + original['go.mod'][len(header):])
        (library / 'mail.go').write_bytes(original['main.go'])
        edit(project, 'add', identity=module, version='v0.0.0', local=library, go=go)
        create_lock(project, go=go, reviewed_downloads=reviewed_downloads)
        captured, elapsed = timed_resolve(resolve, project, candidate, go=go, reviewed_downloads=reviewed_downloads)
        review(project, candidate, digest(candidate.read_bytes()))
        modules = [a for a in captured['artifacts'] if a['metadata'].get('module') == module
                   and a['metadata'].get('assetType') == 'local-module']
        if len(modules) != 1:
            raise ValueError('outside-Go-SMTP-reviewed-local-module')
        files = {f['path']: f['digest'] for f in modules[0]['files']}
        if files != {n: digest((library / n).read_bytes()) for n in ('go.mod', 'mail.go')}:
            raise ValueError('outside-Go-SMTP-captured-source')
    if library.exists():
        raise ValueError('outside-Go-SMTP-input-retained-before-build')
    outside = {'module': module, 'version': 'v0.0.0', 'artifact': modules[0]['id'],
               'sourceDigest': files['mail.go'], 'moduleManifestDigest': files['go.mod'],
               'entrySourceDigest': digest(entry), 'originalDirectoryRemovedBeforeBuild': True}
    return captured, outside, elapsed
