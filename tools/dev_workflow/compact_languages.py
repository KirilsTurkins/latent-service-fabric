"""Application source layouts and projections to the maintained compiler recipes."""
from __future__ import annotations

import re
import tomllib

from .common import require
from .compact_model import Spec, STANDARD

JAVA = 'src/dev/latent/app/Capsule.java'
ENTRY = {'java': JAVA, 'go': 'src/main.go', 'typescript': 'src/main.ts',
         'c': 'src/main.c', 'rust': 'src/lib.rs', 'dotnet': 'src/Main.cs'}
EXTENSIONS = {'rust': ('.rs',), 'c': ('.h', '.c'), 'java': ('.java',),
              'dotnet': ('.cs',), 'go': ('.go',), 'typescript': ('.ts', '.js', '.mts', '.mjs')}
NATIVE = {'rust': ('Cargo.toml', 'Cargo.lock'), 'go': ('go.mod', 'go.sum'),
          'dotnet': ('Capsule.csproj', 'packages.lock.json'), 'typescript': ('package.json', 'package-lock.json')}

# The author owns the logic. The SDK owns the C ABI, UTF-8 input lifetime and
# exact result buffer. A view can be borrowed only until reply() returns.
C_GREETING = '''#include "lsf/handler.h"

void greet(lsf_text name, lsf_reply *reply) {
    name = lsf_trim(name);
    if (!name.len) return lsf_error(reply, "Please enter a name.");
    if (name.len > 100) return lsf_error(reply, "Use a name of at most 100 bytes.");
    lsf_join(reply, "Hello, ", name, "!");
}
'''

C_HEADER = '''#include "lsf/text.h"

typedef probe_string_t lsf_text;
typedef struct { bool done, ok; lsf_text *value, *error; } lsf_reply;

static inline lsf_text lsf_trim(lsf_text text) {
    size_t first = text.len, end = 0, offset = 0;
    while (offset < text.len) {
        size_t start = offset;
        if (!lsf_text_whitespace(lsf_text_next(&text, &offset))) {
            if (first == text.len) first = start;
            end = offset;
        }
    }
    return (lsf_text){end ? text.ptr + first : text.ptr, end ? end - first : 0};
}

static inline void lsf_error(lsf_reply *reply, const char *why) {
    lsf_require(!reply->done);
    lsf_text_error(reply->error, why);
    reply->done = true;
}

static inline void lsf_join(lsf_reply *reply, const char *a, lsf_text text, const char *b) {
    lsf_require(!reply->done);
    const size_t left = strlen(a), right = strlen(b);
    if (left > 65536 || right > 65536 || text.len > 65536 || left + text.len + right > 65536) {
        lsf_error(reply, "Response is too large.");
        return;
    }
    const size_t length = left + text.len + right;
    lsf_scope_t scope;
    lsf_scope_init(&scope, length ? length : 1);
    uint8_t *bytes = lsf_scope_alloc(&scope, length ? length : 1, 1);
    if (!bytes) {
        lsf_scope_close(&scope);
        lsf_error(reply, "Unable to allocate response.");
        return;
    }
    memcpy(bytes, a, left);
    if (text.len) memcpy(bytes + left, text.ptr, text.len);
    memcpy(bytes + left + text.len, b, right);
    *reply->value = (lsf_text){bytes, length};
    lsf_string_return(&scope, reply->value);
    lsf_scope_close(&scope);
    reply->done = reply->ok = true;
}
'''

CS_PROJECT = b'''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>enable</Nullable>
  </PropertyGroup>
</Project>
'''


def source(raw: bytes) -> str:
    """Drop documentation extraction markers, keeping the example itself."""
    return re.sub(r'(?m)^// lsf-example-(?:begin|end): [^\n]*\n?', '', raw.decode()).strip() + '\n'


TS_DECLARATION = re.compile(r"""(?m)^([ \t]*(?:import|export)\s+(?:[^;'"]+?\bfrom\s+)?['"])([^'"\n]+)(['"])""")


def typescript(code: str, template: str, *, public: bool, package=None, depth=1, local=False, resources=False) -> str:
    """Only rewrite module specifiers in import declarations, never handler text."""
    package = package or 'examples-' + template
    modules = {'@lsf/contract': f'../generated/interfaces/{package}-api.js'}
    for part in ('runtime/text', 'capabilities/state', 'capabilities/result', 'capabilities/intents',
                 'capabilities/http', 'capabilities/secrets', 'capabilities/service'):
        modules['@lsf/' + part.split('/')[-1]] = '../vendor/lsf/sdk/typescript-guest/' + part + '.js'
    if resources and not public:
        modules['@lsf/resources'] = './lsf-resources.js'
    if public:
        modules = {v: k for k, v in modules.items()}
    elif depth > 1:
        modules = {key: '../' * (depth - 1) + value.removeprefix('./') for key, value in modules.items()}

    def replace(match):
        spec = match[2]
        if spec == '@lsf/local' and local:
            return match[0]
        require(not spec.startswith('@lsf/') or spec in modules, f'unknown SDK module {spec[:80]}')
        return match[1] + modules.get(spec, spec) + match[3]

    return TS_DECLARATION.sub(replace, code)


def packaged_module(spec, authored=None):
    """Lower small declared assets to pure literals for the synchronous guest."""
    import json
    from .common import DevError
    require(spec.resources, 'declare [[resource]] before importing @lsf/resources')
    require(authored is None or sum(len(authored[r.source]) for r in spec.resources) <= 65536,
            '@lsf/resources supports up to 64 KiB, use the packaged filesystem profile for larger data')
    strings, binary = {}, {}
    for entry in spec.resources:
        data = authored[entry.source] if authored is not None else b''
        key = json.dumps(entry.path)
        binary[key] = 'new Uint8Array([' + ','.join(map(str, data)) + '])'
        if entry.media.startswith('text/') or entry.media == 'application/json':
            try:
                strings[key] = json.dumps(data.decode('utf-8'), ensure_ascii=True)
            except UnicodeError:
                raise DevError(entry.source + ': use UTF-8 text or declare a binary media type') from None
    lines = []
    for name, result, values in [('readBytes', 'Uint8Array', binary), ('readText', 'string', strings)]:
        names = ' | '.join(sorted(values)) or 'never'
        signature = f'export function {name}(path: {names}): {result}'
        if authored is None:
            lines.append(signature + ';')
            continue
        lines.append(signature + ' {')
        for path, data in sorted(values.items()):
            lines.append(f'  if (path === {path}) return {data};')
        lines.extend(['  throw new Error("unknown packaged resource");', '}'])
    return ('\n'.join(lines) + '\n').encode()


def rust_parts(raw: bytes):
    code = source(raw)
    match = re.search(r'(?ms)^#\[cfg\(target_arch = "wasm32"\)\]\nmod component \{.*?^\}\n', code)
    require(match is not None, 'incompatible Rust component adapter')
    return code[:match.start()].rstrip() + '\n' + code[match.end():], match[0]


def native_files(spec: Spec, files: dict[str, bytes]):
    if spec.language == 'rust':
        # The user's host crate has no dependencies in the greeting. Cargo can
        # run its tests without resolving the private Wasm workspace.
        package = f'name = "{spec.name}"\nversion = "{spec.version}"\n'
        return {
            'Cargo.toml': ('[package]\n' + package + 'edition = "2021"\npublish = false\n\n[workspace]\n').encode(),
            'Cargo.lock': ('# This file is automatically @generated by Cargo.\n'
                           '# It is not intended for manual editing.\nversion = 4\n\n[[package]]\n' + package).encode(),
        }
    if spec.language == 'dotnet':
        return {'Capsule.csproj': CS_PROJECT}
    if spec.language == 'go':
        module = files['app/go.mod'].decode().splitlines()
        module[0] = f'module {spec.name}'
        if spec.template in (*STANDARD, 'counter'):
            return {'go.mod': ('\n'.join(module[:3]) + '\n').encode()}
        return {'go.mod': ('\n'.join(module) + '\n').encode(), 'go.sum': files['app/go.sum']}
    return {}


def starter(spec: Spec, files: dict[str, bytes]) -> dict[str, bytes]:
    """Project-owned files only. SDK content is never copied into this mapping."""
    lang, kind = spec.language, spec.template
    code = source(files['app/' + ENTRY[lang]])
    sources = {}
    main = ENTRY[lang]
    if lang == 'rust' and kind in STANDARD:
        code = rust_parts(files['app/' + main])[0]
    elif lang == 'c' and kind == 'greeting':
        code = C_GREETING
    elif lang == 'c' and kind in STANDARD:
        code = re.sub(r'bool exports_examples_\w+_api_', 'bool ', code)
    elif lang == 'java' and kind in STANDARD:
        main = 'src/app/Handler.java'
        code = (code.replace('package dev.latent.app;', 'package app;')
                .replace('import dev.latent.generated.Bindings;\n', '')
                .replace('class Capsule implements Bindings.Exports', 'class Handler'))
    elif lang == 'dotnet' and spec.profile == 'standard':
        code = re.sub(r'namespace ServiceWorld\.wit\.Exports\.[^;]+;', 'namespace App;', code)
        code = code.replace('public class ApiExportsImpl : IApiExports', 'public class Handler')
    elif lang == 'go' and kind == 'greeting':
        # Preserve the existing idiomatic pure-Go package and native tests.
        main = 'src/greeting/greeting.go'
        code = source(files['app/' + main])
        sources['src/greeting/greeting_test.go'] = files['app/src/greeting/greeting_test.go']
    elif lang == 'go':
        from . import compact_go
        if kind in compact_go.EXAMPLES:
            return {**native_files(spec, files), **compact_go.standard(kind, code)}
        code = compact_go.transaction(kind, code, public=True)
    elif lang == 'typescript':
        code = typescript(code, kind, public=True)
    sources[main] = code.encode()
    return {**native_files(spec, files),
            **{spec.source + '/' + name.removeprefix('src/'): raw for name, raw in sources.items()}}


def java_target(method, sources, result, parameters):
    candidates = []
    for path, raw in sources.items():
        text = raw.decode()
        signatures = re.findall(r'\bpublic\s+Result\s*<\s*([\w.]+)\s*,\s*String\s*>\s+' + method + r'\s*\(([^()]*)\)', text)
        if not signatures:
            continue
        def types(signature):
            return [re.sub(r'^\s*final\s+', '', p).strip().split()[0] for p in signature.split(',') if p.strip()]
        require(len(signatures) == 1 and signatures[0][0] == result and types(signatures[0][1]) == types(parameters),
                f'{path}: expected public Result<{result}, String> {method}({parameters})')
        name = re.search(r'(?m)^\s*public\s+(?:final\s+)?class\s+([A-Za-z_]\w*)\b', text)
        package = re.search(r'(?m)^\s*package\s+([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\s*;', text)
        require(name and package and path.endswith('/' + name[1] + '.java'), 'invalid Java package or handler class')
        require(not package[1].startswith(('dev.latent.', 'java.')), 'reserved Java SDK package')
        candidates.append(package[1] + '.' + name[1])
    require(len(candidates) == 1, f'expected one public Java handler for {method}')
    return candidates[0]


def java_bridge(kind, sources):
    """The compiler continues to see its authenticated dev.latent.app entry."""
    signatures = {
        'greeting': ('String', 'greet', 'String name', 'name'),
        'word-count': ('Long', 'count', 'String text', 'text'),
        'shipping': ('Long', 'quote', 'Long items, Boolean express', 'items, express'),
    }
    result, method, parameters, args = signatures[kind]
    target = java_target(method, sources, result, parameters)
    return f'''package dev.latent.app;
import dev.latent.generated.Bindings;
import dev.latent.guest.Result;

public final class Capsule implements Bindings.Exports {{
    public Result<{result}, String> {method}({parameters}) {{
        return new {target}().{method}({args});
    }}
}}
'''.encode()


def native_matches(spec, name, actual, expected):
    if actual == expected:
        return True
    if spec.language == 'go' and name == 'go.mod':
        from . import compact_go
        return compact_go.same_requirements(actual, expected)
    if spec.language == 'dotnet' and name == 'Capsule.csproj':
        from . import compact_dotnet
        compact_dotnet.settings(actual, packages=False)
        return True
    return False


def native_view(spec: Spec, files: dict, authored: dict) -> None:
    expected = native_files(spec, files)
    for name in NATIVE.get(spec.language, ()):
        require(native_matches(spec, name, authored.get(name), expected.get(name)),
                f'{name}: changed native inputs require dependency review')
    if spec.language != 'rust':
        return
    original = tomllib.loads(files['app/Cargo.toml'].decode())['package']
    for name in ('app/Cargo.toml', 'app/Cargo.lock'):
        text = files[name].decode()
        old = 'name = "{}"\nversion = "{}"'.format(original['name'], original['version'])
        require(text.count(old) == 1, 'Rust package lock is ambiguous')
        files[name] = text.replace(old, f'name = "{spec.name}"\nversion = "{spec.version}"').encode()


def project_sources(spec: Spec, files: dict[str, bytes], authored: dict[str, bytes], surface=None) -> None:
    lang, kind = spec.language, spec.template
    native_view(spec, files, authored)
    sources = {'src/' + k.removeprefix(spec.source + '/'): v for k, v in authored.items()
               if k.startswith(spec.source + '/')}
    require(sources and all(path.endswith(EXTENSIONS[lang]) for path in sources),
            f'{spec.source}: unexpected source type, declare resources separately')
    if lang == 'c':
        for name in sources:
            require(not name.casefold().startswith('src/lsf/') and name.split('/')[-1].casefold() not in
                    ('probe.h', 'probe_aliases.h', 'string.h', 'stdint.h', 'stdbool.h', 'stdlib.h'),
                    f'{name}: reserved compiler or SDK header')
    if lang == 'java':
        classes = set()
        for path, raw in sources.items():
            package = re.search(r'(?m)^\s*package\s+([\w.]+)\s*;', raw.decode())
            require(package, f'{path}: provide an application package')
            if kind in STANDARD:
                require(not package[1].startswith(('dev.latent.', 'java.')), f'{path}: reserved Java SDK package')
            key = package[1] + '.' + path.split('/')[-1][:-5]
            require(key not in classes, f'{path}: duplicate Java class {key}')
            classes.add(key)
    entry = ENTRY[lang]
    base = files['app/' + entry]
    for path in list(files):
        if path.startswith('app/src/'):
            del files[path]
    if lang == 'typescript':
        if any(m[2] == '@lsf/resources' for raw in sources.values() if b'@lsf/resources' in raw
               for m in TS_DECLARATION.finditer(raw.decode())):
            require(not any(path.casefold().startswith('src/lsf-resources.') for path in sources),
                    'src/lsf-resources is reserved for the generated resource reader')
            files['app/src/lsf-resources.ts'] = packaged_module(spec, authored)
        for path, raw in list(sources.items()):
            require(not {'node_modules', '@lsf'}.intersection(path.casefold().split('/')),
                    f'{path}: reserved SDK module')
            if path != entry:
                sources[path] = typescript(raw.decode(), kind, public=False,
                    package=surface.path.replace(':', '-') if surface else None, depth=path.count('/'),
                    local=any(n.name == 'call' for n in spec.access), resources=bool(spec.resources)).encode()
    if lang == 'dotnet' and spec.profile == 'standard':
        from . import compact_bindings, compact_methods
        package = surface.path if surface else 'examples:' + kind
        if surface:
            methods = surface.methods
        else:
            signatures = {'greeting': 'greet(name: string) -> string', 'word-count': 'count(text: string) -> u32',
                          'shipping': 'quote(items: u32, express: bool) -> u32', 'task-delay': 'run(mode: string) -> string'}
            methods = (compact_methods.Method.parse(signatures[kind]),)
        compact_bindings.dotnet_entry(sources, package, methods)
    elif lang == 'go':
        from . import compact_go
        compact_go.project(spec, sources, surface, files['app/wit/world.wit'])
    elif surface:
        from . import compact_bindings
        compact_bindings.project(spec, sources, surface)
    elif lang == 'java' and kind in STANDARD:
        require(entry not in sources, 'application shadows the generated Java bridge')
        sources[entry] = java_bridge(kind, sources)
    else:
        require(entry in sources, f'{entry}: missing handler')
        code = sources[entry].decode()
        if lang == 'rust' and kind in STANDARD:
            code += '\n' + rust_parts(base)[1]
        elif lang == 'c' and kind == 'greeting':
            from . import compact_bindings, compact_methods
            preset = files['app/wit/world.wit']
            if '#include "lsf/handler.h"' in code:
                code = compact_bindings.c(compact_methods.from_wit(preset, preset), code)
            else:
                require('bool exports_examples_greeting_api_greet(' in code or
                        'exports_examples_greeting_api_greet_callback(' in code, 'src/main.c: include lsf/handler.h')
        elif lang == 'c' and kind in STANDARD:
            operation = 'quote' if kind == 'shipping' else 'count'
            code = f'#define {operation} exports_examples_{kind.replace("-", "_")}_api_{operation}\n' + code
        elif lang == 'typescript':
            code = typescript(code, kind, public=False, local=any(n.name == 'call' for n in spec.access),
                              resources=bool(spec.resources))
        sources[entry] = code.encode()
    files.update({'app/' + path: raw for path, raw in sources.items()})
