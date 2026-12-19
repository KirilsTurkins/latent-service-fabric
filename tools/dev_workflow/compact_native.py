"""Opt-in native unit tests, distinct from Wasm acceptance and deployment."""
from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile

from . import (build, compact_languages, compact_model, compact_project, compact_store, paths, process, snapshot,
               tool_install, tool_inventory)
from .common import decode, members, require


def decision(view, installation):
    supported = (view.spec.language == 'rust' and view.spec.template == 'greeting' or
                 view.spec.language == 'go' and view.spec.profile == 'standard')
    require(supported and not view.pins.dependencies,
            'native tests require a standalone Rust or Go handler with no external dependencies')
    return compact_store.Decision('native',
        'Run this exact source and its unit tests as native code under the Linux workspace account, outside Wasm',
        {'source': compact_project.snapshot_of(view.files)['identity'], 'recipe': view.recipe,
         'compiler': view.pins.manifest, 'backend': installation['backend'], 'helper': installation['helper'],
         'remote': installation.get('sshDigest')})


def request(view, accepted):
    return {'environment': 'native', 'consent': True,
            'expectedProject': {'recipe': accepted['recipe'], 'source': accepted['source']},
            'approvedSource': compact_project.snapshot_of(view.files)['identity']}


def rust(sdk, directory, cache, env, owner):
    zig = owner.unpack_zig(sdk / 'zig.tar.xz', cache / 'zig', lambda: None)
    rust_bin = sdk / 'rust/bin'
    env.update(CARGO_HOME=str(cache / 'cargo'), CARGO_TARGET_DIR=str(cache / 'target'), CARGO_NET_OFFLINE='true',
               RUSTC=str(rust_bin / 'rustc'), RUSTDOC=str(rust_bin / 'rustdoc'),
               CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=str(owner.linker(zig, cache)),
               PATH=str(rust_bin) + os.pathsep + os.defpath)
    return [str(rust_bin / 'cargo'), 'test', '--locked', '--offline', '--lib', '--', '--test-threads=1']


def go(sdk, directory, cache, env, owner):
    staged = owner.unpack(sdk, cache / 'toolkit', lambda: None, include=lambda name: name.startswith('go/'))
    env.update(GOENV='off', GOWORK='off', GOTOOLCHAIN='local', GOPROXY='off', GOSUMDB='off', GOFLAGS='',
               CGO_ENABLED='0', GO111MODULE='on', GOPATH=str(cache / 'gopath'), GOMODCACHE=str(cache / 'modules'),
               GOCACHE=str(cache / 'cache'), GOROOT=str(staged / 'go'), PATH=str(staged / 'go/bin') + os.pathsep + os.defpath)
    return [str(staged / 'go/bin/go'), 'test', '-v', '-count=1', '-mod=readonly', './src/...']


def report(language, result):
    text = result.stdout.decode('utf-8', 'replace')
    if language == 'rust':
        matches = re.findall(r'(?m)^test ([A-Za-z0-9_:]+) \.\.\. (ok|FAILED|ignored)', text)
    else:
        matches = [(name, status) for status, name in re.findall(r'(?m)^--- (PASS|FAIL|SKIP): ([A-Za-z0-9_]+) ', text)]
    require(len(matches) <= 1024, 'too many native test results')
    tests = [{'id': name[:128], 'status': 'passed' if outcome in ('ok', 'PASS') else 'failed'}
             for name, outcome in matches]
    passed = result.returncode == 0 and bool(tests) and all(t['status'] == 'passed' for t in tests)
    return {'environment': 'native', 'passed': passed, 'tests': tests,
            'next': 'lsf test' if passed else 'check your native tests and run lsf test --native again'}


def run(root: Path, saved: dict, arguments: dict):
    members(arguments, {'environment', 'consent', 'approvedSource'})
    descriptor = saved['descriptor']
    language = descriptor['language']
    require(arguments['consent'] is True and root.name.startswith('test-') and language in ('go', 'rust'),
            'explicit disposable native test required')
    source, receipt = build.accepted(root, saved)
    record, contents = snapshot.observe(source, descriptor['inputRoots'], tuple(descriptor['exclude']))
    require(arguments['approvedSource'] == receipt['source'] == record['identity'], 'native test source changed')
    tools = Path(tool_install.selected_root(root, descriptor))
    inventory = tool_inventory.check(tools, descriptor, 'linux-x86_64')
    require(inventory is not None, 'verified native test toolchain required')
    package = decode(contents['app/capsule-project.json'])
    spec = compact_model.Spec(compact_model.label(descriptor['name']), language, version=package['version'])
    spec.render()
    files = compact_languages.native_files(spec, contents)
    if language == 'go':
        files['go.mod'] = b'module wit_component\n\n' + files['go.mod'].split(b'\n\n', 1)[1]
    for name in contents:
        if language == 'rust' and name.startswith('app/src/') and name.endswith('.rs'):
            files[name[4:]] = contents[name]
        if language == 'go' and name.startswith('app/src/') and name != 'app/src/main.go' and name.endswith('.go'):
            files[name[4:]] = contents[name]
    require('src/lib.rs' in files if language == 'rust' else any(k.endswith('_test.go') for k in files),
            'missing unit test package')
    with tempfile.TemporaryDirectory(dir=root, prefix='native-') as scratch:
        cache = Path(scratch)
        directory = cache / 'application'
        paths.new_directory(directory)
        compact_project.write_tree(directory, files)
        env = process.environment(cache)
        env.update(TMPDIR=str(cache), TMP=str(cache), TEMP=str(cache))
        from .recipe_owner import loader
        owner = loader(tools, descriptor, cache)
        command = (rust if language == 'rust' else go)(tools / 'sdk', directory, cache, env, owner)
        result = process.run(command, directory, timeout=180, env=env, maximum=1048576)
        require(tool_inventory.check(tools, descriptor, 'linux-x86_64') == inventory,
                'native test installation changed')
        return report(language, result)
