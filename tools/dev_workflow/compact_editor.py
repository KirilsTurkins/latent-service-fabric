"""Read-only editor planning and opt-in per-clone, data-only integrations."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from xml.sax.saxutils import quoteattr

from . import (compact_api as api, compact_edit, compact_methods as methods, compact_project as project,
               compact_store as store, paths, state)
from .common import digest, require

RECEIPT = 'editor.json'
TASKS = ('build', 'test', 'run', 'stop', 'status', 'doctor')
SCALAR = {'string': 'string', 'u32': 'number', 'bool': 'boolean', 'u64': 'bigint',
          'list<u8>': 'Uint8Array', 'option<list<u8>>': 'Uint8Array | undefined'}


def register(commands):
    edit = commands.add_parser('editor', help='preview private editor information or refresh it')
    edit.add_argument('action', nargs='?', default='refresh', choices=('refresh', 'check', 'clean'))
    edit.add_argument('--prepare', action='store_true', help='also generate exact bindings with approved guest tools')
    edit.add_argument('--offline', action='store_true', help='refuse a remote helper')
    edit.add_argument('--apply', action='store_true', help='write the exact preview')
    edit.add_argument('--link', action='store_true', help='also add an optional local language service pointer')
    edit.add_argument('--tasks', action='store_true', help='include optional lsf tasks in the private workspace')


def document(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()


def standards(view):
    if view.spec.template == 'greeting':
        return api.current(view).methods
    other = {'word-count': 'count(text: string) -> u32', 'shipping': 'quote(items: u32, express: bool) -> u32',
             'task-delay': 'run(mode: string) -> string'}
    if view.spec.template in other:
        return (methods.Method.parse(other[view.spec.template]),)
    return ()


def ts_type(value):
    return SCALAR[value] if value in SCALAR else methods.pascal(value)


def ts_fields(params):
    return ', '.join(methods.camel(name) + ': ' + ts_type(value) for name, value in params)


def declarations(view):
    result = []
    for method in standards(view):
        name = methods.camel(method.name)
        result.append(f'export function {name}({ts_fields(method.args)}): {ts_type(method.result)};')
    if view.spec.profile == 'transaction':
        # The two pinned stateful interfaces use records, enums and async results.
        wit = view.files['app/wit/world.wit'].decode()
        def fields(text):
            return [tuple(x.strip() for x in item.split(':')) for item in text.split(',') if item.strip()]
        for name, text in re.findall(r'record\s+([\w-]+)\s*\{([^}]+)\}', wit):
            result.append(f'export interface {methods.pascal(name)} {{ {ts_fields(fields(text))} }}')
        for name, text in re.findall(r'enum\s+([\w-]+)\s*\{([^}]+)\}', wit):
            values = ' | '.join(repr(x.strip()) for x in text.split(',') if x.strip())
            result.append(f'export type {methods.pascal(name)} = {values};')
        for name, text, value in re.findall(r'([\w-]+):\s*async func\(([^)]*)\)\s*->\s*result<([\w-]+),', wit):
            result.append(f'export function {methods.camel(name)}({ts_fields(fields(text))}): Promise<{ts_type(value)}>;')
    require(result, 'no editor declarations for selected world')
    return ('\n'.join(result) + '\n').encode()


def c_files(view, directory, folder, settings, files):
    includes = folder / 'include'
    if view.spec.template == 'greeting':
        files['include/lsf/handler.h'] = b'''#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
typedef struct { uint8_t *ptr; size_t len; } lsf_text;
typedef struct lsf_reply lsf_reply;
lsf_text lsf_trim(lsf_text text);
void lsf_error(lsf_reply *reply, const char *why);
void lsf_join(lsf_reply *reply, const char *prefix, lsf_text text, const char *suffix);
void lsf_u32(lsf_reply *reply, uint32_t value);
void lsf_bool(lsf_reply *reply, bool value);
'''
    else:
        files['include/probe.h'] = b'''#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
typedef struct { uint8_t *ptr; size_t len; } probe_string_t;
void probe_string_free(probe_string_t *s);
'''
    prefix = 'app/vendor/lsf/sdk/c-guest/include/'
    files.update({'include/' + k[len(prefix):]: raw for k, raw in view.files.items() if k.startswith(prefix)})
    if 'prepared/bindings/probe.h' in files:
        files.pop('include/probe.h', None)
    roots = [includes]
    if 'prepared/bindings/probe.h' in files:
        roots.insert(0, folder / 'prepared/bindings')
    roots.extend(sorted({(folder / k).parent for k in files if k.startswith('prepared/inputs/')}))
    options = [part for path in roots for part in ('-I', str(path))]
    units = [directory / view.spec.source / name[len('app/src/'):] for name in sorted(view.files)
             if name.startswith('app/src/') and name.endswith(('.c', '.h'))
             and (directory / view.spec.source / name[len('app/src/'):]).is_file()]
    commands = [{'directory': str(directory), 'file': str(path),
                 'arguments': ['clang', '-std=c17', *options, '-fsyntax-only', str(path)]} for path in units]
    files['compile_commands.json'] = document(commands)
    settings['C_Cpp.default.compileCommands'] = str(folder / 'compile_commands.json')
    settings['clangd.arguments'] = ['--compile-commands-dir=' + str(folder)]
    return '.clangd', ('CompileFlags:\n  CompilationDatabase: ' + json.dumps(str(folder)) + '\n').encode()


def typescript_files(view, directory, folder, settings, files):
    prefix = 'app/vendor/lsf/sdk/typescript-guest/'
    files.update({'sdk/' + p[len(prefix):]: raw for p, raw in view.files.items() if p.startswith(prefix)
                  and p.endswith('.ts') and p[len(prefix):].startswith(('runtime/', 'capabilities/'))})
    files['contract.d.ts'] = declarations(view)
    mapping = {'@lsf/contract': ['./contract.d.ts'], '@lsf/text': ['./sdk/runtime/text.ts']}
    for part in ('state', 'result', 'intents', 'http', 'secrets', 'service'):
        if 'sdk/capabilities/' + part + '.ts' in files:
            mapping['@lsf/' + part] = [f'./sdk/capabilities/{part}.ts']
    if view.spec.resources and sum(len(view.files[f'app/content/{i}']) for i in range(len(view.spec.resources))) <= 65536:
        from . import compact_languages
        files['resources.d.ts'] = compact_languages.packaged_module(view.spec)
        mapping['@lsf/resources'] = ['./resources.d.ts']
    if 'app/src/lsf-local.ts' in view.files:
        header = re.search(rb'(?m)^export function [^{]+', view.files['app/src/lsf-local.ts'])
        require(header, 'local provider signature unavailable')
        files['local.d.ts'] = header[0].rstrip() + b';\n'
        mapping['@lsf/local'] = ['./local.d.ts']
    # Match the aliases that the selected compiler actually prepared. Do not
    # infer support for node:fs from the presence of a resource alone.
    for module in ('buffer', 'net', 'fs', 'events', 'stream', 'stream/promises', 'crypto', 'zlib', 'util',
                   'timers', 'timers/promises', 'path', 'path/posix', 'url', 'querystring', 'tls'):
        stem = {'path/posix': 'path-runtime', 'timers': 'timers', 'timers/promises': 'timer-promises'}.get(
            module, module.replace('/', '-') + '-runtime')
        declaration = 'prepared/generated/' + stem + '.d.ts'
        if declaration in files:
            mapping[module] = mapping['node:' + module] = ['./' + declaration]
    for name in sorted(files):
        if name.startswith('prepared/generated/interfaces/'):
            identity = re.match(rb'/\*\* @module Interface ([a-z0-9:@./-]+) ', files[name])
            if identity:
                key = identity[1].decode()
                mapping[key] = ['./' + name]
                if not key.startswith('latent:') and '/api@' in key:
                    mapping['@lsf/contract'] = ['./' + name]
        elif name.startswith('prepared/node_modules/'):
            public = name.removeprefix('prepared/node_modules/').removesuffix('.d.ts')
            mapping.setdefault(public.removesuffix('/index'), ['./' + name])
    from . import typescript_options as checks
    from .common import decode
    options = checks.verified(decode(view.files.get('app/' + checks.FILE, b'{}')))
    if view.libraries:
        options['customConditions'] = view.libraries.summary()['selection']['conditions']
    files['tsconfig.json'] = document({'compilerOptions': {
        **checks.FIXED, **options, 'paths': mapping},
        'include': [(directory / view.spec.source).as_posix() + '/**/*.ts', 'prepared/generated/**/*.d.ts']})
    settings['typescript.tsdkPrompt'] = False
    return 'tsconfig.json', document({'extends': str(folder / 'tsconfig.json')})


def java_files(view, directory, folder, settings, files):
    prefix = 'app/vendor/lsf/sdk/java-guest/runtime/'
    for path, raw in view.files.items():
        if not path.startswith(prefix + 'dev/latent/guest/') or not path.endswith('.java'):
            continue
        if view.spec.profile == 'transaction' or path.rsplit('/', 1)[1] in ('Result.java', 'Text.java'):
            files['java/' + path[len(prefix):]] = raw
    source = directory / view.spec.source
    generated = 'prepared/generated/dev/latent/generated/Bindings.java' in files
    if generated:
        for name in [name for name in files if name.startswith('java/')]:
            del files[name]
    extra = folder / ('prepared/generated' if generated else 'java')
    jars = [str(folder / n) for n in sorted(files) if n.startswith('prepared/') and n.endswith('.jar')]
    settings.update({'java.project.sourcePaths': [view.spec.source, str(extra)],
                     'java.project.referencedLibraries': jars, 'java.project.outputPath': str(folder / 'classes'),
                     'java.configuration.annotationProcessing.enabled': False, 'java.import.gradle.enabled': False,
                     'java.import.maven.enabled': False, 'java.configuration.updateBuildConfiguration': 'disabled'})
    files['sourcepath.txt'] = (os.pathsep.join((str(source), str(extra))) + '\n').encode()
    files['classpath.txt'] = (os.pathsep.join(jars) + '\n').encode()


def dotnet_files(view, directory, folder, settings, files):
    files['Result.cs'] = b'''namespace ServiceWorld;
public readonly struct Result<T, E>
{
    public static Result<T, E> Ok(T value) => default;
    public static Result<T, E> Err(E error) => default;
}
'''
    text = 'app/vendor/lsf/sdk/dotnet-guest/ownership/Text.cs'
    if text in view.files:
        files['Text.cs'] = view.files[text]
    include = (directory / view.spec.source).as_posix() + '/**/*.cs'
    require(not any(c in include[:-8] for c in '$*?;@%'), 'use a simple editor path for MSBuild')
    if 'prepared/generated/Service.cs' in files:
        files.pop('Text.cs', None)
        files.pop('Result.cs', None)
    compile_inputs = ''.join('<Compile Include=' + quoteattr(n) + ' />' for n in sorted(files) if n.endswith('.cs'))
    references = ''.join('<Reference Include=' + quoteattr(Path(n).stem) + ' HintPath=' + quoteattr(n) +
                         ' Private="false" />' for n in sorted(files) if n.endswith('.dll'))
    project_file = ('<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup><TargetFramework>net10.0</TargetFramework>'
                    f'<Nullable>{view.nullable}</Nullable><EnableDefaultCompileItems>false</EnableDefaultCompileItems>'
                    '<AllowUnsafeBlocks>true</AllowUnsafeBlocks><RunAnalyzers>false</RunAnalyzers>'
                    '<DisableImplicitNuGetFallbackFolder>true</DisableImplicitNuGetFallbackFolder>'
                    '<NuGetAudit>false</NuGetAudit></PropertyGroup>\n  <ItemGroup><Compile Include=' +
                    quoteattr(include) + ' />' + compile_inputs + references + '</ItemGroup>\n</Project>\n')
    files['NuGet.Config'] = b'<configuration><packageSources><clear /></packageSources></configuration>\n'
    files['Application.csproj'] = project_file.encode()
    settings['dotnet.defaultSolution'] = str(folder / 'Application.csproj')


def rust_files(view, directory, folder, settings, files):
    settings.update({'rust-analyzer.linkedProjects': [str(directory / 'Cargo.toml')],
                     'rust-analyzer.cargo.targetDir': str(folder / 'target'),
                     'rust-analyzer.cargo.extraArgs': ['--locked', '--offline'],
                     'rust-analyzer.cargo.buildScripts.enable': False, 'rust-analyzer.procMacro.enable': False})


def go_files(view, directory, folder, settings, files):
    settings.update({'go.toolsEnvVars': {'GOENV': 'off', 'GOWORK': 'off', 'GOTOOLCHAIN': 'local',
        'GOPROXY': 'off', 'GOSUMDB': 'off', 'GOCACHE': str(folder / 'go-cache'), 'GOMODCACHE': str(folder / 'modules')},
        'go.testFlags': ['-mod=readonly'], 'go.toolsManagement.autoUpdate': False})


    if 'prepared/module/go.mod' in files:
        from . import compact_go
        compact_go.editor(files, view.spec.template)
        app = json.dumps(str(directory), ensure_ascii=False)
        files['go.work'] = ('go 1.27.5\n\nuse (\n\t' + app + '\n\t./prepared/module\n)\n\n'
            'replace go.bytecodealliance.org/pkg => ./prepared/runtime\n').encode()
        settings['go.toolsEnvVars']['GOWORK'] = str(folder / 'go.work')
        if view.spec.profile == 'transaction' and view.spec.template != 'counter':
            settings['go.toolsEnvVars'].update(GOOS='wasip1', GOARCH='wasm', CGO_ENABLED='0')


EDITORS = {'rust': rust_files, 'c': c_files, 'java': java_files, 'typescript': typescript_files,
           'dotnet': dotnet_files, 'go': go_files}


def projection(view, directory, folder, *, tasks=False, prepared=None, backend=None, root=None):
    require('${' not in str(directory) + str(folder), 'choose an editor path without variable references')
    settings, files = {}, dict(prepared or {})
    pointer = EDITORS[view.spec.language](view, directory, folder, settings, files)
    settings['files.exclude'] = {'**/.lsf-new-*': True}
    workspace = {'folders': [{'name': view.spec.name, 'path': str(directory)}], 'settings': settings}
    if tasks:
        # A launcher supplies its absolute interpreter so cwd cannot shadow lsf.exe.
        interpreter = os.environ.get('LSF_INSTALLED_INTERPRETER')
        prefix, flags = [], ['--no-prompt']
        if interpreter:
            require(Path(interpreter).is_absolute() and '${' not in interpreter, 'invalid installed command path')
            prefix = ['-I', '-m', 'latent_service_fabric']
        if backend:
            flags += ['--backend', backend]
        if root:
            flags += ['--state-root', str(root)]
        workspace['tasks'] = {'version': '2.0.0', 'tasks': [
            {'label': 'LSF ' + name, 'type': 'process', 'command': interpreter or 'lsf', 'args': [*prefix, name, *flags],
             'options': {'cwd': str(directory)}, 'problemMatcher': []} for name in TASKS]}
    from . import composition_contract
    files['lsf-project.schema.json'] = document(composition_contract.project_schema())
    files['application.code-workspace'] = document(workspace)
    files['api.wit'] = view.files['app/wit/world.wit']
    return files, pointer


def same(directory, name, identity):
    try:
        return digest(compact_edit.inspect_path(directory, name) or b'') == identity
    except FileNotFoundError:
        return False


def dispatch(args, view, directory, root, *, installation=None, terminal=None, check=None):
    from . import editor_prepare
    require(not (args.action == 'check' and args.apply), 'editor check is read-only')
    require(not args.prepare or args.action == 'refresh', 'prepare during a refresh')
    prepare = args.prepare and view.spec.language != 'rust'
    if not check:
        def check():
            if args.action != 'clean':
                require(project.observe(directory, view.spec, view.pins, root)[0]['identity'] == view.authored,
                        'project changed, preview again')
    home = store.project_home(root, directory, create=args.apply)
    folder = home / 'editor'
    record = state.load(home, RECEIPT) if (home / RECEIPT).is_file() else {}
    backend = installation['backend'] if installation else None
    require(not args.offline or backend in ('linux', 'wsl2'), 'offline mode refuses remote backends')
    selected = editor_prepare.identity(view)
    cached, requests = {}, []
    if prepare:
        requests = [d.request(home / 'editor-stage') for d in editor_prepare.choices(view, installation, root)]
    if prepare and args.apply:
        check()
        cached = editor_prepare.run(root, directory, view, terminal, check)
    elif record.get('inputs') == selected and args.action != 'clean':
        for name, checksum in record.get('files', {}).items():
            if name.startswith('prepared/'):
                require(same(folder, name, checksum), 'editor inputs changed, review and regenerate with --prepare')
                cached[name] = paths.read(folder, name)
    stale = not cached and any(k.startswith('prepared/') for k in record.get('files', {}))
    if stale and args.action == 'refresh' and args.apply:
        require(args.prepare, 'bindings changed, preview lsf editor --prepare before refreshing')
    files, link = projection(view, directory, folder, prepared=cached, backend=backend, root=root,
                             tasks=args.tasks or record.get('tasks', False))
    require(not args.link or link, 'no local pointer required for this language')
    changes, remove = {}, []
    if os.path.lexists(folder):
        paths.private_root(folder)
    desired = files if args.action != 'clean' else {}
    prior = record.get('files', {})
    for path in sorted(set(desired) | set(prior)):
        old = compact_edit.inspect_path(folder, path) if os.path.lexists(folder) else None
        if old is not None:
            require(path in prior and prior[path] == digest(old), 'editor file changed, preserve it before refreshing')
        if path not in desired:
            if old is not None:
                remove.append(path)
        elif desired[path] != old:
            changes[path] = (old, desired[path])
    old_link = record.get('link')
    if old_link:
        require(link and old_link['name'] == link[0] and same(directory, link[0], old_link['digest']),
                'local editor pointer was removed or edited, keep the modified file')
    write_link = args.link and not old_link and args.action != 'clean'
    delete_link = old_link and args.action == 'clean'
    if write_link:
        require(compact_edit.inspect_path(directory, link[0]) is None,
                f'{link[0]} already exists, omit --link and use the private workspace')
    pending = list(changes) + remove + ([link[0]] if write_link or delete_link else [])
    if args.apply:
        with state.lock(home, 'editor.lock'):
            check()
            require((state.load(home, RECEIPT) if (home / RECEIPT).is_file() else {}) == record,
                    'editor state changed, preview again')
            store.child(home, 'editor', create=True)
            for name, values in changes.items():
                compact_edit.replace(folder, name, *values)
            for name in remove:
                require(same(folder, name, prior[name]), 'editor information changed')
                (folder / name).unlink()
            if write_link:
                paths.write_new(directory / link[0], link[1])
                old_link = {'name': link[0], 'digest': digest(link[1])}
            if delete_link:
                require(same(directory, link[0], old_link['digest']), 'edited integration, remove it manually')
                (directory / link[0]).unlink()
                old_link = None
            state.atomic(home, RECEIPT, {'files': {k: digest(v) for k, v in desired.items()}, 'link': old_link,
                         'tasks': args.action != 'clean' and (args.tasks or record.get('tasks', False)),
                         'inputs': selected})
    return {'files': pending, 'applied': args.apply, 'editor': str(folder / 'application.code-workspace'),
            'language': view.spec.language, 'nativeToolsExecuted': bool(prepare and args.apply),
            'preparedFiles': len(cached), 'decisions': requests if not args.apply else [],
            'passed': args.action != 'check' or not pending,
            'next': ('lsf editor clean --apply' if pending and not args.apply and args.action == 'clean'
                     else 'lsf editor --prepare --apply' if not args.apply and (prepare or stale)
                     else 'lsf editor --apply' if pending and not args.apply else 'lsf inspect' if args.action == 'clean'
                     else 'open the private application.code-workspace in a trusted editor')}
