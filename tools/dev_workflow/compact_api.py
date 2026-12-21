"""Inspect, compare, name and extend an application's public contract."""
from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import re
import subprocess

from . import (compact_bindings as bindings, compact_edit, compact_methods as methods, compact_model as model,
               compact_project as project, compact_store as store, compact_tests, paths)
from .common import DevError, decode, encode, require


def register(commands):
    api = commands.add_parser('api', help='inspect or extend the application interface')
    actions = api.add_subparsers(dest='api_action', required=True)
    for name in ('inspect', 'diff', 'name', 'add', 'export', 'use', 'inline'):
        item = actions.add_parser(name)
        if name in ('name', 'add'):
            item.add_argument('--package', required=name == 'name', metavar='ORG:NAME[@VERSION]')
        if name == 'add':
            item.add_argument('method', nargs='?')
            item.add_argument('--arg', action='append', metavar='NAME:TYPE', default=[])
            item.add_argument('--returns', choices=methods.TYPES, default='string')
        if name == 'export':
            item.add_argument('path', nargs='?', default='api.wit')
            item.add_argument('--use', action='store_true', help='also switch to the new WIT source')
        if name == 'use':
            item.add_argument('path')
        if name == 'diff':
            item.add_argument('--against', type=Path, required=True, help='previous application WIT or project directory')
        if name in ('inspect', 'diff'):
            item.add_argument('--wit', action='store_true')
            item.add_argument('--exact', action='store_true', help='include the resolved contract and digests')
        else:
            item.add_argument('--apply', action='store_true')


def request(view):
    owner = decode(view.files['app/capsule-project.json'])
    return {'world': owner['world'],
            'sources': [{'path': path[4:], 'content': raw.decode()} for path, raw in sorted(view.files.items())
                        if path.startswith('app/wit/') and path.endswith('.wit')]}


def inspect_world(installation, selected, previous=None):
    binary = store.frontend_tool(installation, 'latent-portable-test-host')
    raw = encode({'selected': selected, 'previous': previous})
    require(len(raw) <= 4194304, 'WIT request exceeds 4 MiB')
    try:
        # Never pass ambient wrappers, proxies, loader overrides or credentials.
        result = subprocess.run([str(binary), '--inspect-wit'], cwd=binary.parent, input=raw,
                                env={k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'TEMP', 'TMP') if k in os.environ},
                                timeout=25, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        raise DevError('WIT inspection unavailable, verify the installed frontend') from None
    require(result.returncode == 0, 'invalid or unsupported WIT, check package versions, world and dependencies')
    value = decode(result.stdout, 8388608)
    require(value.get('schemaVersion') == 'latent.dev.surface.v1' and value['lock']['world'] == selected['world'],
            'unexpected contract inspector result')
    return value


def validate(view, installation):
    if not view.surface or not installation.get('frontendManifest'):
        return
    value = inspect_world(installation, request(view))
    require(value['imports'] == methods.imports(view.files['app/wit/world.wit'].decode())
            and value['exports'] == [view.surface.contract], 'world imports or exports differ from the selected profile')
    interfaces = value['contracts']['contracts'][0]['interfaces']
    require(len(interfaces) == 1 and sorted(f['name'] for f in interfaces[0]['functions']) ==
            sorted(m.name for m in view.surface.methods), 'generated operation set differs from the selected world')


def current(view):
    require(view.spec.template == 'greeting', 'this preset needs its complete SDK-owned interface')
    return view.surface or methods.from_wit(view.files['app/wit/world.wit'], view.files['app/wit/world.wit'])


def summary(view, *, wit=False):
    raw = view.files['app/wit/world.wit']
    result = {'service': view.spec.service, 'contract': request(view)['world'], 'runtimeImports': methods.imports(raw.decode()),
              'origin': view.spec.api or ('lsf.toml' if view.spec.methods else 'preset'),
              'operations': sorted({c['function'] for c in view.cases})}
    if view.spec.template == 'greeting':
        surface = current(view)
        result['operations'] = [m.name for m in surface.methods]
        result['signatures'] = [m.signature + ' or error(string)' for m in surface.methods]
    if view.surface:
        symbol = {'c': methods.snake, 'rust': methods.snake, 'go': methods.pascal, 'dotnet': methods.pascal,
                  'java': methods.camel, 'typescript': methods.camel}[view.spec.language]
        result['handlers'] = {m.name: symbol(m.name) for m in view.surface.methods}
    if wit:
        result['wit'] = raw.decode()
    return result


def value_type(shape):
    if shape is None:
        return '()'
    if isinstance(shape, str):
        return shape.lower()
    kind, nested = next(iter(shape.items()))
    if kind == 'Result':
        return value_type(nested['ok']) + ' or error(' + value_type(nested['error']) + ')'
    if kind in ('List', 'Option'):
        return kind.lower() + '<' + value_type(nested) + '>'
    if kind in ('Record', 'Variant', 'Enum', 'Flags'):
        return nested
    raise DevError('unsupported API type ' + kind + ', review the complete WIT')


def signature(operation):
    def describe(arg):
        return arg['name'] + ': ' + value_type(arg['value_type'])

    args = ', '.join(map(describe, operation['parameters']))
    results = [value_type(v['value_type']) for v in operation['results']]
    result = results[0] if len(results) == 1 else '(' + ', '.join(results) + ')'
    prefix = 'async ' if operation['asynchronous'] else ''
    return f"{prefix}{operation['name']}({args}) -> {result}"


def describe(checked):
    world = checked['contracts']['contracts']
    functions = [f for c in world for i in c['interfaces'] for f in i['functions']]
    return {'exports': checked['exports'], 'runtimeImports': checked['imports'],
            'operations': [f['name'] for f in functions], 'signatures': list(map(signature, functions))}


def compare(args, view, installation, root):
    result = summary(view, wit=args.wit)
    previous = None
    if args.api_action == 'diff':
        path = args.against.absolute()
        if path.is_dir():
            previous = request(project.resolve(path, root))
        else:
            wit = paths.read(path.parent, path.name, 65536)
            preset = view.files['app/wit/world.wit']
            previous = request(view)
            old = methods.from_wit(wit, preset)
            previous['world'] = old.world
            for record in previous['sources']:
                if record['path'] == 'wit/world.wit':
                    record['content'] = old.document('world service' + preset.decode().split('world service', 1)[1]).decode()
    if args.exact or previous or installation.get('frontendManifest'):
        checked = inspect_world(installation, request(view), previous)
        result.update(describe(checked))
        if previous:
            result.update(comparison=checked['comparison'], previousContract=previous['world'],
                          consumers=[c['id'] for c in view.cases])
        if args.exact:
            result['resolved'] = checked
    return result


def manifest(raw, old, updated):
    """Edit only simple scalar lines. Decline an ambiguous, multi-line authored form."""
    text = raw.decode()
    additions = []
    for key in ('tenant', 'api', 'package', 'methods'):
        before, after = getattr(old, key), getattr(updated, key)
        if before == after:
            continue
        replacement = key + ' = ' + model.quoted(after) if after else ''
        if not before or key not in model.parse(raw, model.MANIFEST):
            additions.append(replacement)
            continue
        pattern = rf'(?m)^([ \t]*){key}[ \t]*=[ \t]*(?:"[^"\n]*"|\'[^\'\n]*\'|\[[^\n]*\])([ \t]*(?:#.*)?)$'
        text, count = re.subn(pattern, lambda m: m[1] + replacement + m[2], text)
        require(count == 1, f'lsf.toml: edit {key} explicitly to preserve the existing formatting')
    if additions:
        text = '\n'.join(additions) + '\n' + text
    require(model.Spec.load(text.encode()) == updated, 'ambiguous manifest update, edit lsf.toml explicitly')
    return text.encode()


def explicit_cases(raw, name):
    text = raw.decode()
    rows = model.parse(raw, model.CASES)['case']
    headers = list(re.finditer(r'(?m)^\s*\[\[\s*case\s*\]\][ \t]*(?:#.*)?$', text))
    require(len(headers) == len(rows), 'use [[case]] blocks to add an operation automatically')
    for match, row in reversed(list(zip(headers, rows))):
        if 'operation' not in row:
            text = text[:match.end()] + '\noperation = ' + model.quoted(name) + text[match.end():]
    return text.encode()


def package(value):
    return value if '@' in value else value + '@1.0.0'


def blank(args, name):
    identity = package(args.package or 'app:' + name)
    method = methods.Method.parse((args.operation or 'echo') + '(text: string) -> string')
    return model.Spec(name, args.lang, tenant=identity.split(':')[0], source=args.source, package=identity,
                      methods=(method.signature,))


def add(args, terminal):
    if not args.method and terminal.interactive:
        args.method = input('Method name  ').strip()
        while True:
            param = input('Argument name:type or Enter to finish  ').strip()
            if not param:
                break
            args.arg.append(param)
        args.returns = input('Result type [string]  ').strip() or 'string'
    require(args.method, 'choose a method, for example lsf api add echo --arg text:string')
    return methods.Method.parse(args.method + '(' + ', '.join(args.arg) + ') -> ' + args.returns)


def change(args, terminal, view, installation, directory, root):
    action = args.api_action
    spec, pins = view.spec, view.pins
    before, authored = project.observe(directory, spec, pins, root)
    require(view.authored == before['identity'], 'source changed, inspect again')
    kit = store.select(root, spec, pins)
    surface = current(view)
    sources, updated = authored.copy(), spec
    if action in ('use', 'export'):
        path = paths.relative(args.path)
        require(path.endswith('.wit') and not paths.excluded(path)
                and not path.startswith((spec.source + '/', 'tests/', 'vendor/')), 'choose a dedicated application WIT file')
        if action == 'export':
            require(compact_edit.inspect_path(directory, path) is None, 'WIT destination exists, choose another name')
            sources[path] = surface.document()
        else:
            sources[path] = paths.read(directory, path, 65536)
            authored[path] = sources[path]
        if action == 'use' or args.use:
            custom = methods.from_wit(sources[path], kit.files['app/wit/world.wit'])
            updated = replace(spec, methods=(), tenant=custom.path.split(':')[0], package=None, api=path)
    else:
        require(not spec.api or action == 'inline', 'edit the custom WIT or explicitly use lsf api inline')
        if action == 'inline':
            require(spec.api, 'no custom interface to inline')
            sources.pop(spec.api)
        selected = surface.package
        signatures = [m.signature for m in surface.methods]
        if action == 'name' or action == 'add' and args.package:
            selected = package(args.package)
        if action == 'add':
            method = add(args, terminal)
            signatures.append(method.signature)
            methods.declared(selected, signatures)
            name, code = bindings.insert(spec, authored, method)
            sources[name] = code
            cases = explicit_cases(authored[model.CASES], surface.methods[0].name)
            sources[model.CASES] = cases + b'\n' + compact_tests.example(method)
        updated = replace(spec, methods=tuple(signatures), tenant=selected.split(':')[0], package=selected, api=None)
    sources[model.MANIFEST] = manifest(authored[model.MANIFEST], spec, updated)
    candidate = project.expand(updated, kit, sources)
    validate(candidate, installation)
    changes = {k: (authored.get(k), v) for k, v in sources.items() if authored.get(k) != v}
    result = dict(summary(candidate), files=sorted(changes), applied=bool(args.apply))
    if installation.get('frontendManifest'):
        result['comparison'] = inspect_world(installation, request(candidate), request(view))['comparison']
    if args.apply:
        require(project.observe(directory, spec, pins, root)[0] == before, 'source changed, preview again')
        if action == 'use':
            require(paths.read(directory, path, 65536) == sources[path], 'WIT changed during review')
        compact_edit.apply(directory, store.project_home(root, directory, create=True), changes, action='api-' + action)
    result['next'] = 'lsf test' if args.apply else 'review the signatures and repeat with --apply'
    return result


def dispatch(args, terminal, view, installation, directory, root):
    if args.api_action in ('inspect', 'diff'):
        return compare(args, view, installation, root)
    return change(args, terminal, view, installation, directory, root)
