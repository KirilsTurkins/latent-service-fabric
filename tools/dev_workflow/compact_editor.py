"""Read-only editor planning and opt-in per-clone, data-only integrations."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from xml.sax.saxutils import quoteattr

from . import (compact_api as api, compact_edit, compact_methods as methods, compact_project as project,
               compact_store as store, paths, state)
from .common import digest, encode, require

RECEIPT = 'editor.json'
TASKS = ('build', 'test', 'run', 'stop', 'status', 'doctor')
SCALAR = {'string': 'string', 'u32': 'number', 'bool': 'boolean', 'u64': 'bigint',
          'list<u8>': 'Uint8Array', 'option<list<u8>>': 'Uint8Array | undefined'}


def register(commands):
    edit = commands.add_parser('editor', help='preview private editor information or refresh it')
    edit.add_argument('action', nargs='?', default='refresh', choices=('refresh', 'check', 'clean'))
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
        prefix = 'app/vendor/lsf/sdk/c-guest/include/'
        files.update({'include/' + k[len(prefix):]: raw for k, raw in view.files.items() if k.startswith(prefix)})
        files['include/probe.h'] = b'''#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
typedef struct { uint8_t *ptr; size_t len; } probe_string_t;
void probe_string_free(probe_string_t *s);
'''
    units = [directory / view.spec.source / name[len('app/src/'):] for name in sorted(view.files)
             if name.startswith('app/src/') and name.endswith('.c')]
    commands = [{'directory': str(directory), 'file': str(path),
                 'arguments': ['clang', '-std=c17', '-I', str(includes), '-fsyntax-only', str(path)]} for path in units]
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
    files['tsconfig.json'] = document({'compilerOptions': {
        'strict': True, 'noEmit': True, 'module': 'ESNext', 'moduleResolution': 'Bundler',
        'types': [], 'target': 'ES2022', 'lib': ['ES2022'], 'paths': mapping},
        'include': [(directory / view.spec.source).as_posix() + '/**/*.ts']})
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
    settings.update({'java.project.sourcePaths': [view.spec.source, str(folder / 'java')],
                     'java.project.referencedLibraries': [], 'java.import.gradle.enabled': False,
                     'java.import.maven.enabled': False, 'java.configuration.updateBuildConfiguration': 'disabled'})
    files['sourcepath.txt'] = (os.pathsep.join((str(source), str(folder / 'java'))) + '\n').encode()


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
    project_file = ('<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup><TargetFramework>net10.0</TargetFramework>'
                    '<Nullable>enable</Nullable></PropertyGroup>\n  <ItemGroup><Compile Include=' +
                    quoteattr(include) + ' /></ItemGroup>\n</Project>\n')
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


EDITORS = {'rust': rust_files, 'c': c_files, 'java': java_files, 'typescript': typescript_files,
           'dotnet': dotnet_files, 'go': go_files}


def projection(view, directory, folder, *, tasks=False):
    require('${' not in str(directory) + str(folder), 'choose an editor path without variable references')
    settings, files = {}, {}
    pointer = EDITORS[view.spec.language](view, directory, folder, settings, files)
    settings['files.exclude'] = {'**/.lsf-new-*': True}
    workspace = {'folders': [{'name': view.spec.name, 'path': str(directory)}], 'settings': settings}
    if tasks:
        workspace['tasks'] = {'version': '2.0.0', 'tasks': [
            {'label': 'LSF ' + name, 'type': 'process', 'command': 'lsf', 'args': [name],
             'options': {'cwd': str(directory)}, 'problemMatcher': []} for name in TASKS]}
    files['application.code-workspace'] = document(workspace)
    files['api.wit'] = view.files['app/wit/world.wit']
    return files, pointer


def same(directory, name, identity):
    try:
        return digest(compact_edit.inspect_path(directory, name) or b'') == identity
    except FileNotFoundError:
        return False


def dispatch(args, view, directory, root):
    require(not (args.action == 'check' and args.apply), 'editor check is read-only')
    home = store.project_home(root, directory, create=args.apply)
    folder = home / 'editor'
    record = state.load(home, RECEIPT) if (home / RECEIPT).is_file() else {}
    files, link = projection(view, directory, folder, tasks=args.tasks or record.get('tasks', False))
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
            require(project.observe(directory, view.spec, view.pins)[0]['identity'] == view.authored,
                    'project changed, preview again')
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
                         'inputs': digest(encode([view.pins.manifest, view.pins.dependencies, view.spec.api]))})
    return {'files': pending, 'applied': args.apply, 'editor': str(folder / 'application.code-workspace'),
            'language': view.spec.language, 'nativeToolsExecuted': False,
            'passed': args.action != 'check' or not pending,
            'next': ('lsf editor --apply' if pending and not args.apply else 'lsf inspect' if args.action == 'clean'
                     else 'open the private application.code-workspace in a trusted editor')}
