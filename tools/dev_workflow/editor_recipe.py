"""Entrypoint run only by the authenticated guest Python, in an isolated offline process."""

# The modules below belong to the selected compiler payload. They do not
# come from the user's Python installation or the desktop controller.
SOURCE = r"""
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

tools, scratch, source, data = map(Path, sys.argv[1:5])
language = sys.argv[5]
sys.path.insert(0, str(tools / 'recipe'))

if language == 'go':
    from tools.dev_managed_tools import unpack
    from tools.go_guest.sdk import install
    staged = unpack(tools / 'sdk', scratch / 'managed', lambda: None,
                    include=lambda name: name.startswith(('go/bin/', 'generator/bin/', 'go-cache/')))
    app = source / 'app'
    world = json.loads((app / 'capsule-project.json').read_bytes())['world']
    environment = dict(os.environ, PATH=str(staged / 'go/bin') + os.pathsep + os.defpath,
                       GOWORK='off', GOPROXY='off', GOENV='off', GOTOOLCHAIN='local',
                       GOCACHE=str(scratch / 'go-cache'), GOMODCACHE=str(scratch / 'go-mod'))
    target = data / 'module'
    subprocess.run([staged / 'generator/bin/componentize-go', '--ignore-toml-files', '-d', app / 'wit',
                    '-w', world, 'bindings', '--generate-stubs', '--format', '-o', target],
                   cwd=scratch, env=environment, timeout=90, check=True)
    sdk = app / 'vendor/lsf/sdk/go-guest'
    install(sdk, target)
    shutil.copyfile(sdk / 'runtime-deps/go.mod', target / 'go.mod')
    module = 'go.bytecodealliance.org/pkg'
    version = next(l.split()[-1] for l in (target / 'go.mod').read_text().splitlines() if module in l)
    archive, = [p for p in (staged / 'go-cache').rglob(version + '.zip') if module in p.as_posix()]
    with zipfile.ZipFile(archive) as package:
        for name in package.namelist():
            part = name.removeprefix(module + '@' + version + '/')
            if part == name or Path(part).is_absolute() or '..' in Path(part).parts:
                raise ValueError('unexpected Go module path')
            if not (part.endswith('.go') or part == 'go.mod'):
                continue
            path = data / 'runtime' / part
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as f:
                f.write(package.read(name))
else:
    from tools.guest_authoring_install import verified_project
    from tools.guest_editor import Workspace
    payload, inputs, descriptor = verified_project(source, language,
        exclude_when_captured=('node_modules',) if language == 'typescript' else ())
    workspace = Workspace(payload, inputs, scratch, data, source / '.latent/editor' / language)
    adapter = importlib.import_module('tools.' + language + '_guest.editor')
    entry, diagnostics = adapter.prepare(workspace)
    # Compilation diagnostics in the sandbox refer to private paths. Only
    # lsf build translates and presents them. An editor can still use the
    # successfully generated inputs when the handler itself has an error.
    if not (data / entry).is_file():
        raise ValueError('missing generated editor configuration')
    workspace.verify()
"""
