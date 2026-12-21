"""Resolver transport for the frontend. Never run the application or its hooks."""
from __future__ import annotations

import base64
from dataclasses import replace
import os
from pathlib import Path
import re
import tempfile

from tools import application_dependencies as capture

from . import (bundle, compact_graph as graph, compact_languages, compact_model as model, compact_project as project,
               dependencies, library_native as native, paths, process, recipe_owner, tool_install, tool_inventory)
from .common import DevError, MAX_SNAPSHOT, decode, digest, encode, members, require, sha

# An isolated, trusted Python starts the verified recipe in the same process
# after loading an inherited seccomp filter. Descendants get no Internet
# sockets, even if a transitive native declaration tries to fetch a package.
OFFLINE = r"""
import ctypes as c, errno, os, runpy, sys
lib = c.CDLL("libseccomp.so.2")
class Arg(c.Structure):
    _fields_ = [('arg', c.c_uint), ('op', c.c_int), ('a', c.c_uint64), ('b', c.c_uint64)]
lib.seccomp_init.restype = c.c_void_p
lib.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Arg)]
context = c.c_void_p(lib.seccomp_init(0x7fff0000))
if not context:
    sys.exit(107)
def deny(call, args=None):
    n = lib.seccomp_syscall_resolve_name(call.encode())
    if n < 0 or lib.seccomp_rule_add_array(context, 0x50000 | errno.EPERM, n, int(args is not None), args):
        sys.exit(107)
deny('socket', c.byref(Arg(0, 1, 1, 0)))  # SCMP_CMP_NE, AF_UNIX
deny('io_uring_setup')
if lib.seccomp_load(context):
    sys.exit(107)
lib.seccomp_release(context)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def check(request, lang):
    members(request, {'action', 'name', 'version', 'path', 'license', 'online', 'features', 'tags'})
    action = request['action']
    require(action in ('resolve', 'add', 'remove', 'update') and type(request['online']) is bool,
            'invalid-library-operation')
    if action != 'resolve':
        capture.label(request['name'])
        require(not request['name'].startswith('-'), 'invalid-library-name')
    for key in ('version', 'license'):
        value = request[key]
        require(value is None or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.+-]{0,127}', value),
                'invalid-library-version-or-license')
    for option, owner in (('features', 'rust'), ('tags', 'go')):
        items = request[option]
        require(isinstance(items, list) and (not items or owner == lang) and len(items) <= 64
                and all(re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_./-]{0,96}', item) for item in items),
                'library-option-does-not-match-language')
    if request['path']:
        native.app_path(request['path'])
        require(action in ('add', 'update') and lang != 'dotnet', 'library-path-unsupported')
    if action in ('add', 'update'):
        require(request['path'] or request['version'], 'specify-an-exact-version-or-local-path')
        require(lang != 'c' or request['path'], 'c-library-directory-required')
        require(lang not in ('go', 'rust') or request['version'], 'specify-an-exact-version')
        require(request['path'] or request['online'] or lang == 'rust', 'use-online-for-remote-resolution')


def edit(lang, request, working):
    identity = request['name']
    action = request['action']
    if action == 'resolve':
        return None, []
    if action == 'remove':
        return action, (['--id', identity] if lang == 'c' else [identity])
    target = working / request['path'] if request['path'] else None
    version = request['version']
    if lang == 'c':
        require(target.is_dir() and request['license'], 'c-library-directory-and-license-required')
        sources = sorted(p.relative_to(target).as_posix() for p in target.rglob('*.c'))
        artifact = {'id': identity, 'role': 'application', 'format': 'directory',
                    'mount': 'dependencies/' + paths.relative(identity), 'source': {'path': '../' + request['path']},
                    'dependencies': [], 'metadata': {'includeDirectories': ['.'], 'cSources': sources,
                                                      'license': request['license']}}
        paths.write_new(working / 'artifact.json', encode(artifact))
        return action, ['--artifact', working / 'artifact.json'] + (['--id', identity] if action == 'update' else [])
    if lang == 'java':
        if target:
            return (('add-local', ['--id', identity, '--jar', target]) if action == 'add' else
                    ('update', [identity, '--jar', target]))
        if action == 'add':
            return 'add', [identity + ':' + version]
    result = [identity]
    if version and not (target and lang == 'typescript'):
        result.extend(['--version', version])
    if target:
        result.extend(['--path', target])
    if lang == 'rust':
        for feature in request['features']:
            result.extend(['--feature', feature])
    return action, result


def settings(lang, tools, descriptor, work, request, env):
    runtime, extra = [], []
    if lang == 'rust':
        runtime = ['--cargo', tools / 'sdk/rust/bin/cargo'] if request['online'] else ['--offline-sdk']
    elif lang != 'c':
        owner = recipe_owner.loader(tools, descriptor, work)
        managed = owner.unpack(tools / 'sdk', work / 'tools', lambda: None)
        if lang == 'go':
            runtime = ['--go', managed / 'go/bin/go']
            if not request['online']:
                extra.append('--offline-sdk')
            for tag in request['tags']:
                extra.extend(['--tag', tag])
        elif lang == 'typescript':
            extra = ['--node', managed / 'node/bin/node', '--npm', managed / 'node/lib/node_modules/npm/bin/npm-cli.js']
        elif lang == 'java':
            env['JAVA_HOME'] = str(managed / 'jdk')
            env['PATH'] = str(managed / 'jdk/bin') + os.pathsep + os.defpath
            extra = ['--gradle', managed / 'gradle/bin/gradle']
        elif lang == 'dotnet':
            extra = ['--dotnet', managed / 'dotnet/dotnet', '--tools', managed / 'tools', '--update-lock']
    return runtime, extra


def author(tools, descriptor, work, request):
    lang = descriptor['language']
    application = work / 'source'
    sdk = tools / 'sdk'
    env = process.environment(work)
    env.update(TMPDIR=str(work), TEMP=str(work), TMP=str(work))
    runtime, extra = settings(lang, tools, descriptor, work, request, env)
    command = [sdk / 'bin/python', '-I', '-B']
    if not request['online']:
        command.extend(['-c', OFFLINE])
    command.append(tools / f'recipe/tools/{lang}_capsule.py')

    def run(action, *args):
        result = process.run([str(x) for x in (*command, action, application, *args)], work,
                             env=env, maximum=2 * 1024**2, timeout=600)
        require(result.returncode != 107, 'offline-library-resolution-requires-libseccomp')
        if result.returncode:
            reason = ''
            try:
                status = decode(result.stdout or result.stderr, 2 * 1024**2)
                if isinstance(status, dict) and re.fullmatch('[a-z][a-z0-9-]{0,60}', str(status.get('reason'))):
                    reason = '-' + status['reason']
            except DevError:
                pass
            raise DevError('library-' + lang + '-' + action + '-failed' + reason)

    op, arguments = edit(lang, request, work)
    if op:
        run(op, *arguments, *runtime)
    if lang in ('rust', 'typescript', 'go'):
        run('lock', *runtime, *extra, *(['--keep-direct'] if lang == 'go' else []))
    candidate = work / 'candidate.json'
    run('resolve', '--candidate', candidate, *runtime, *extra)
    # This accepts into the *disposable copy* so the normal verifier can check
    # every transformation. Only an explicit desktop review changes a project.
    run('review-lock', '--candidate', candidate, '--expect', digest(paths.read(work, 'candidate.json', capture.MAX_LOCK)))
    return native.freeze(application, lang, work)


def decoded(entries):
    require(isinstance(entries, dict) and len(entries) <= 2048, 'library-input-count')
    files = {}
    size = 0
    for name, value in entries.items():
        paths.relative(name)
        require(not paths.excluded(name) and isinstance(value, str), 'library-excluded-input')
        raw = base64.b64decode(value, validate=True)
        size += len(raw)
        require(len(raw) <= 16 * 1024**2 and size <= MAX_SNAPSHOT, 'library-input-size')
        files[name] = raw
    return files


def prepare(tools, inventory, args, work, destination):
    members(args, {'request', 'files', 'previous', 'direct'})
    authored = decoded(args['files'])
    spec = model.Spec.load(authored[model.MANIFEST])
    lang = spec.language
    pins = model.Pins.load(authored[model.LOCK], spec)
    check(args['request'], lang)
    previous = decoded(args['previous'])
    require(set(previous) <= graph.names(lang), 'library-unexpected-previous-input')
    require(digest(encode(inventory)) == pins.manifest, 'library-toolkit-selection-changed')
    kit = project.Template.load(tools, inventory, spec, release=pins.release, selection=pins.selection, runtime=pins.runtime)
    require(kit.pins == replace(pins, dependencies='', library_bytes='', library_origin=''), 'library-template-not-authenticated')
    local = {n: v for n, v in authored.items() if n.startswith('libraries/')}
    for name in local:
        require(not any(p.casefold() in ('.npmrc', '.cargo', 'gradle.properties', 'nuget.config', '.netrc',
                                        '.env', '.ssh', '.git', '.aws') for p in name.split('/')),
                'library-configuration-not-portable')
    public = {k: authored[k] for k in compact_languages.NATIVE.get(lang, ()) if k in authored}
    source = {k: v for k, v in authored.items() if k not in public and k not in local}
    source.update(compact_languages.native_files(spec, kit.files))
    source[model.LOCK] = kit.pins.render()
    view = project.expand(spec, kit, source)
    payload = dict(view.files)
    payload.update(native.prepare(lang, payload, public, previous))
    if lang == 'c' and capture.MANIFEST in previous:
        data = dependencies.capture_document(previous[capture.MANIFEST])
        capture.validate_manifest(data, lang)
        for row in data['artifacts']:
            path = row['source'].get('path', '')
            require(path.startswith('../libraries/'), 'unsupported-c-application-library')
            native.app_path(path[3:])
        payload[capture.MANIFEST] = previous[capture.MANIFEST]
    payload['latent.project.json'] = encode(view.descriptor)
    project.write_tree(work, local)
    paths.new_directory(work / 'source')
    project.write_tree(work / 'source', payload)
    identity = tool_inventory.check(tools, view.descriptor, 'linux-x86_64')
    require(identity is not None, 'library-inventory-required')
    request = args['request']
    files, objects = author(tools, view.descriptor, work, request)
    require(tool_inventory.check(tools, view.descriptor, 'linux-x86_64') == identity, 'library-recipe-changed')
    selected = native.publish(spec, public, files, request)
    direct = set(args['direct'])
    require(len(direct) <= 1024, 'library-direct-limit')
    if request['action'] == 'remove':
        direct.discard(request['name'])
    elif request['action'] in ('add', 'update'):
        direct.add(request['name'])
    for item in direct:
        capture.label(item)
    return graph.create(destination, spec, pins, selected, files, local, objects, direct=direct,
                        origin='local' if local else 'public')


def transfer_identity(fd):
    observed = os.fstat(fd)
    return digest(encode([observed.st_dev, observed.st_ino, observed.st_size, observed.st_mtime_ns]))


def read_transfer(root, dest, arguments):
    if 'part' in arguments:
        members(arguments, {'part', 'transfer'})
        offset = arguments['part']
        with paths.opened(root, dest.name) as fd:
            require(type(offset) is int and 0 <= offset < os.fstat(fd).st_size <= graph.MAX_BYTES,
                    'library-chunk-index')
            require(sha(arguments['transfer']) == transfer_identity(fd),
                    'library-transfer-replaced')
            os.lseek(fd, offset, os.SEEK_SET)
            return {'part': offset, 'data': base64.b64encode(os.read(fd, graph.CHUNK)).decode()}
    if 'discard' in arguments:
        members(arguments, {'discard'})
        with paths.opened(root, dest.name) as fd:
            require(sha(arguments['discard']) == transfer_identity(fd),
                    'library-transfer-replaced')
        dest.unlink()
        return {'removed': True}
    raise DevError('select a transfer part or discard')


def serve(root: Path, arguments):
    """The calling helper holds the host lock. At most one bounded result survives."""
    dest = root / 'pending-libraries.lsf'
    if 'part' in arguments or 'discard' in arguments:
        return read_transfer(root, dest, arguments)
    selected, identity = tool_install.inspect(root)
    tools = Path(selected['directory'])
    inventory = bundle.cached(tools)
    require(digest(encode(inventory)) == identity, 'library-inventory-changed')
    with tempfile.TemporaryDirectory(dir=root, prefix='resolve-') as name:
        work = Path(name)
        result = work / 'graph.lsf'
        key = prepare(tools, inventory, arguments, work, result)
        require(tool_install.inspect(root) == (selected, identity), 'library-host-changed')
        with result.open('rb') as stream:
            transfer = transfer_identity(stream.fileno())
        os.replace(result, dest)
    return {'size': dest.stat().st_size, 'key': key, 'transfer': transfer}
