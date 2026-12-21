"""Translate application Go packages only inside a verified compiler view."""
from __future__ import annotations

import re

from .common import require
from .compact_methods import pascal


MODULE = re.compile(rb'(?m)^module[ \t]+([a-zA-Z0-9._~/-]+)[ \t]*\r?$')
SDK = 'lsf.dev/sdk'
IMPORT = re.compile(r'(?m)^([ \t]*(?:import\s+)?(?:(?:[a-zA-Z_]\w*|\.)[ \t]+)?")([^"\r\n]+)(")')
WIT_TYPES = 'go.bytecodealliance.org/pkg/wit/types'
EXAMPLES = {
    'word-count': ('Count', '"one two"', 2),
    'shipping': ('Quote', '2, false', 650),
}


def module(raw):
    matches = MODULE.findall(raw or b'')
    require(len(matches) == 1, 'go.mod: declare one named module')
    name = matches[0].decode()
    require(len(name) <= 256 and not name.startswith(('wit_component', SDK, 'go.bytecodealliance.org/')) and
            all(part and not part.startswith('.') and not part.endswith('.') for part in name.split('/')),
            'go.mod: choose a portable, non-reserved application module')
    return name


def same_requirements(raw, expected):
    module(raw)
    def rows(value):
        return [line.strip() for line in MODULE.sub(b'', value).splitlines()
                if line.strip() and not line.lstrip().startswith(b'//')]
    return rows(raw) == rows(expected)


def standard(kind, text):
    # Convert the two fixed SDK examples only when their result wrappers
    # are unambiguous. Never discard unknown logic from a migrated program.
    operation, arguments, value = EXAMPLES[kind]
    public = text.replace('package export_examples_' + kind.replace('-', '_') + '_api', 'package handler')
    public = public.replace('wit "' + WIT_TYPES + '"', '"errors"')
    public = public.replace('wit.Result[uint32, string]', '(uint32, error)')
    public = re.sub(r'return wit\.Err\[uint32, string\]\(("[^\n]+")\)', r'return 0, errors.New(\1)', public)
    public = re.sub(r'(?m)return wit\.Ok\[uint32, string\]\((.+)\)$', r'return \1, nil', public)
    require('wit.' not in public and 'package handler' in public and 'errors.New(' in public,
            'src/main.go: keep the original until custom Go result conversions have been reviewed')
    test = f"""package handler

import "testing"

func Test{operation}(t *testing.T) {{
	got, err := {operation}({arguments})
	if err != nil || got != {value} {{
		t.Fatalf("got %v, %v", got, err)
	}}
}}
"""
    return {'src/handler/handler.go': public.encode(), 'src/handler/handler_test.go': test.encode()}


def aliases(kind, *, public):
    table = {'wit_component/examples_' + kind.replace('-', '_') + '_api': SDK + '/api'}
    for part in ('intents', 'state', 'ownership', 'random'):
        table['wit_component/lsf/' + part] = SDK + '/' + part
    return table if public else {v: k for k, v in table.items()}


def imports(source, replacements):
    """Match import declarations, keeping literal application messages intact."""
    block = False
    result = []
    for line in source.splitlines(keepends=True):
        if re.match(r'^\s*import\s*\(', line):
            block = True
        elif block and line.lstrip().startswith(')'):
            block = False
        elif block or re.match(r'^\s*import\s+', line):
            def translate(match):
                return match[1] + replacements(match[2]) + match[3]
            line = IMPORT.sub(translate, line)
        result.append(line)
    return ''.join(result)


def transaction(kind, text, *, public):
    private = 'export_examples_' + kind.replace('-', '_') + '_api'
    before, after = (private, 'application') if public else ('application', private)
    text = re.sub(r'(?m)^package\s+' + before + r'\b', 'package ' + after, text, count=1)
    mapping = aliases(kind, public=public)
    return imports(text, lambda path: mapping.get(path, path))


def handler(sources, surface):
    """Select one ordinary package for all entry points, excluding tests."""
    targets, packages = {}, {}
    for path, raw in sources.items():
        directory, _, filename = path.rpartition('/')
        name = re.search(rb'(?m)^package[ \t]+([a-zA-Z_]\w*)\b', raw)
        require(name and name[1] not in (b'main', b'_') and not name[1].startswith(b'export_'),
                f'{path}: use a named Go package outside the generated export')
        if filename.endswith('_test.go'):
            continue
        require(packages.setdefault(directory, name[1]) == name[1], f'{path}: mixed Go packages')
        for method in surface.methods:
            symbol = pascal(method.name)
            found = re.findall(rb'(?m)^func\s+' + symbol.encode() + rb'\s*\(', raw)
            if found:
                require(len(found) == 1 and symbol not in targets, f'{path}: ambiguous Go operation {symbol}')
                targets[symbol] = directory
    for method in surface.methods:
        symbol = pascal(method.name)
        require(symbol in targets, f'provide func {symbol} in a package below the source directory')
    require(len(set(targets.values())) == 1, 'keep exported Go operations in one application package')
    target = next(iter(targets.values()))
    require(re.fullmatch(r'src/(?:[A-Za-z0-9_][A-Za-z0-9_-]*/)*[A-Za-z0-9_][A-Za-z0-9_-]*', target),
            'place the Go handler in its own named subdirectory')
    return target


def project(spec, sources, surface, preset):
    from . import compact_bindings, compact_methods
    if spec.profile == 'standard':
        require('src/main.go' not in sources, 'application shadows the generated entrypoint')
        surface = surface or compact_methods.from_wit(preset, preset)
        target = handler(sources, surface)
        sources['src/main.go'] = compact_bindings.go(surface, target)
    else:
        for path, raw in tuple(sources.items()):
            sources[path] = transaction(spec.template, raw.decode(), public=False).encode()
        expected = b'package export_examples_' + spec.template.replace('-', '_').encode() + b'_api'
        require(expected in sources.get('src/main.go', b''), 'src/main.go: use package application')


def local_imports(spec, files, authored):
    name = module(authored.get('go.mod'))
    prefix = f'{name}/{spec.source}/'
    for k in authored:
        if not k.startswith(spec.source + '/') or not k.endswith('.go'):
            continue
        path = 'app/src/' + k[len(spec.source) + 1:]
        text = files[path].decode()
        def rewrite(imported):
            if imported.startswith(prefix):
                return 'wit_component/src/' + imported[len(prefix):]
            return imported
        files[path] = imports(text, rewrite).encode()


def editor(files, kind):
    """Use the same generated package bytes under the public SDK imports."""
    mapping = aliases(kind, public=True)
    for path in list(files):
        if not path.startswith('prepared/module/'):
            continue
        raw = files[path]
        if path.endswith('/go.mod'):
            files[path] = raw.replace(b'module wit_component\n', b'module lsf.dev/sdk\n')
        elif path.endswith('.go'):
            package, _, name = path.removeprefix('prepared/module/').rpartition('/')
            def public(imported):
                return mapping.get(imported, imported.replace('wit_component/', SDK + '/', 1))
            dest = mapping.get('wit_component/' + package, SDK + '/' + package)
            target = 'prepared/module/' + dest.removeprefix(SDK + '/') + '/' + name if package else path
            if target != path:
                require(target not in files, 'generated Go package collision')
                del files[path]
            files[target] = imports(raw.decode(), public).encode()
