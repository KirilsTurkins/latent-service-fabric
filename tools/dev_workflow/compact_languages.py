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
          'dotnet': ('Capsule.csproj',), 'typescript': ('package.json', 'package-lock.json')}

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

C_GLUE = '''
bool exports_examples_greeting_api_greet(probe_string_t *name, probe_string_t *value,
                                         probe_string_t *error) {
    lsf_reply reply = {false, false, value, error};
    greet(*name, &reply);
    probe_string_free(name);
    lsf_require(reply.done);
    return reply.ok;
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


def typescript(code: str, template: str, *, public: bool) -> str:
    """Only rewrite module specifiers in import declarations, never handler text."""
    modules = {'@lsf/contract': f'../generated/interfaces/examples-{template}-api.js'}
    for part in ('runtime/text', 'capabilities/state', 'capabilities/result', 'capabilities/intents'):
        modules['@lsf/' + part.split('/')[-1]] = '../vendor/lsf/sdk/typescript-guest/' + part + '.js'
    if public:
        modules = {v: k for k, v in modules.items()}

    def replace(match):
        spec = match[2]
        require(not spec.startswith('@lsf/') or spec in modules, f'unknown SDK module {spec[:80]}')
        return match[1] + modules.get(spec, spec) + match[3]

    return re.sub(r"""(?m)^(\s*import\s+[^;\n]+?\s+from\s+['"])([^'"\n]+)(['"])""", replace, code)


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
        if spec.template == 'greeting':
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
    elif lang == 'typescript':
        code = typescript(code, kind, public=True)
    sources[main] = code.encode()
    return {**native_files(spec, files),
            **{spec.source + '/' + name.removeprefix('src/'): raw for name, raw in sources.items()}}


def java_bridge(kind, sources):
    """The compiler continues to see its authenticated dev.latent.app entry."""
    signatures = {
        'greeting': ('String', 'greet', 'String name', 'name'),
        'word-count': ('Long', 'count', 'String text', 'text'),
        'shipping': ('Long', 'quote', 'Long items, Boolean express', 'items, express'),
    }
    result, method, parameters, args = signatures[kind]
    candidates = []
    for path, raw in sources.items():
        text = raw.decode()
        if not re.search(r'\bpublic\s+Result\s*<[^>]+>\s+' + method + r'\s*\(', text):
            continue
        name = re.search(r'(?m)^\s*public\s+(?:final\s+)?class\s+([A-Za-z_]\w*)\b', text)
        package = re.search(r'(?m)^\s*package\s+([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\s*;', text)
        require(name and package and path.endswith('/' + name[1] + '.java'), 'invalid Java package or handler class')
        require(not package[1].startswith(('dev.latent.', 'java.')), 'reserved Java SDK package')
        candidates.append(package[1] + '.' + name[1])
    require(len(candidates) == 1, f'expected one public Java handler for {method}')
    return f'''package dev.latent.app;
import dev.latent.generated.Bindings;
import dev.latent.guest.Result;

public final class Capsule implements Bindings.Exports {{
    public Result<{result}, String> {method}({parameters}) {{
        return new {candidates[0]}().{method}({args});
    }}
}}
'''.encode()


def native_view(spec: Spec, files: dict, authored: dict) -> None:
    expected = native_files(spec, files)
    for name in NATIVE.get(spec.language, ()):
        require(authored.get(name) == expected.get(name),
                f'{name}: changed native inputs require dependency review')
    if spec.language != 'rust':
        return
    original = tomllib.loads(files['app/Cargo.toml'].decode())['package']
    for name in ('app/Cargo.toml', 'app/Cargo.lock'):
        text = files[name].decode()
        old = 'name = "{}"\nversion = "{}"'.format(original['name'], original['version'])
        require(text.count(old) == 1, 'Rust package lock is ambiguous')
        files[name] = text.replace(old, f'name = "{spec.name}"\nversion = "{spec.version}"').encode()


def project_sources(spec: Spec, files: dict[str, bytes], authored: dict[str, bytes]) -> None:
    lang, kind = spec.language, spec.template
    native_view(spec, files, authored)
    sources = {'src/' + k.removeprefix(spec.source + '/'): v for k, v in authored.items()
               if k.startswith(spec.source + '/')}
    require(sources and all(path.endswith(EXTENSIONS[lang]) for path in sources),
            f'{spec.source}: unexpected source type, declare resources separately')
    entry = ENTRY[lang]
    base = files['app/' + entry]
    for path in list(files):
        if path.startswith('app/src/'):
            del files[path]
    if lang == 'java' and kind in STANDARD:
        require(entry not in sources, 'application shadows the generated Java bridge')
        sources[entry] = java_bridge(kind, sources)
    elif lang == 'go' and kind == 'greeting':
        require(entry not in sources and 'src/greeting/greeting.go' in sources, 'missing or shadowed Go handler')
        sources[entry] = base
    else:
        require(entry in sources, f'{entry}: missing handler')
        code = sources[entry].decode()
        if lang == 'rust' and kind in STANDARD:
            code += '\n' + rust_parts(base)[1]
        elif lang == 'c' and kind == 'greeting':
            require(code.count('#include "lsf/handler.h"') == 1, 'src/main.c: include lsf/handler.h')
            code = code.replace('#include "lsf/handler.h"', C_HEADER + '\n#line 2 "src/main.c"\n') + C_GLUE
        elif lang == 'c' and kind in STANDARD:
            operation = 'quote' if kind == 'shipping' else 'count'
            code = f'#define {operation} exports_examples_{kind.replace("-", "_")}_api_{operation}\n' + code
        elif lang == 'typescript':
            code = typescript(code, kind, public=False)
        elif lang == 'dotnet' and spec.profile == 'standard':
            namespace = re.search(r'namespace ServiceWorld\.wit\.Exports\.[^;]+;', base.decode())
            require(namespace and 'namespace App;' in code and 'public class Handler' in code,
                    'src/Main.cs: expected App.Handler')
            code = (code.replace('namespace App;', namespace[0], 1)
                    .replace('public class Handler', 'public class ApiExportsImpl : IApiExports', 1))
        sources[entry] = code.encode()
    files.update({'app/' + path: raw for path, raw in sources.items()})
