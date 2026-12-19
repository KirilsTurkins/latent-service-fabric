"""Project the same declared operations into each compiler's private entrypoint."""
from __future__ import annotations

import re

from . import compact_languages as language
from .common import require
from .compact_methods import camel, pascal, snake

TYPES = {
    'rust': {'string': 'String', 'u32': 'u32', 'bool': 'bool'},
    'c': {'string': 'lsf_text', 'u32': 'uint32_t', 'bool': 'bool'},
    'java': {'string': 'String', 'u32': 'Long', 'bool': 'Boolean'},
    'go': {'string': 'string', 'u32': 'uint32', 'bool': 'bool'},
    'dotnet': {'string': 'string', 'u32': 'uint', 'bool': 'bool'},
    'typescript': {'string': 'string', 'u32': 'number', 'bool': 'boolean'},
}
ENTRY = {**language.ENTRY, 'java': 'src/app/Handler.java', 'go': 'src/greeting/greeting.go'}


def parts(lang, method):
    names, parameters = [], []
    for arg, ty in method.args:
        name = snake(arg) if lang in ('rust', 'c') else camel(arg)
        names.append(name)
        kind = TYPES[lang][ty]
        if lang == 'rust':
            parameters.append(f'{name}: {kind}')
        elif lang == 'go':
            parameters.append(f'{name} {kind}')
        elif lang == 'typescript':
            parameters.append(name)
        else:
            parameters.append(f'{kind} {name}')
    return ', '.join(parameters), ', '.join(names), TYPES[lang][method.result]


def sample(lang, method):
    for name, ty in method.args:
        if ty == method.result:
            return snake(name) if lang in ('rust', 'c') else camel(name)
    return {'string': '"Hello".to_owned()' if lang == 'rust' else '"Hello"',
            'u32': '42L' if lang == 'java' else '42', 'bool': 'true'}[method.result]


def stub(lang, method):
    params, _, result = parts(lang, method)
    value = sample(lang, method)
    name = method.name
    if lang == 'c':
        unused = ''.join(f'    (void){snake(n)};\n' for n, _ in method.args if snake(n) != value)
        if method.result == 'string':
            body = ('lsf_join(reply, "Hello", (lsf_text){0}, "");' if value.startswith('"') else
                    f'lsf_join(reply, "", {value}, "");')
        else:
            body = f'lsf_{method.result}(reply, {value});'
        return f'void {snake(name)}({params + ", " if params else ""}lsf_reply *reply) {{\n{unused}    {body}\n}}\n'
    if lang == 'rust':
        return f'pub fn {snake(name)}({params}) -> Result<{result}, String> {{\n    Ok({value})\n}}\n'
    if lang == 'java':
        return (f'    public Result<{result}, String> {camel(name)}({params}) {{\n'
                f'        return Result.ok({value});\n    }}\n')
    if lang == 'typescript':
        return f'  {camel(name)}({params}) {{\n    return {value};\n  }},\n'
    if lang == 'go':
        return f'func {pascal(name)}({params}) ({result}, error) {{\n\treturn {value}, nil\n}}\n'
    return (f'    public static Result<{result}, string> {pascal(name)}({params})\n    {{\n'
            f'        return Result<{result}, string>.Ok({value});\n    }}\n')


def entry(spec):
    return spec.source + '/' + ENTRY[spec.language].removeprefix('src/')


def blank(spec, files, surface):
    prefix, suffix = {
        'rust': ('', ''),
        'java': ('package app;\nimport dev.latent.guest.Result;\n\npublic final class Handler {\n', '}\n'),
        'typescript': ("import type * as Contract from '@lsf/contract';\n\nexport const api: typeof Contract = {\n", '};\n'),
        'c': ('#include "lsf/handler.h"\n\n', ''),
        'go': ('package greeting\n\n', ''),
        'dotnet': ('using ServiceWorld;\nnamespace App;\n\npublic class Handler\n{\n', '}\n'),
    }[spec.language]
    code = prefix + '\n'.join(stub(spec.language, m) for m in surface.methods) + suffix
    return {**language.native_files(spec, files), entry(spec): code.encode()}


def insert(spec, authored, method):
    path = entry(spec)
    lang = spec.language
    require(path in authored, 'handler has moved, add the signature by hand')
    code = authored[path].decode()
    public = {'java': camel, 'go': pascal, 'dotnet': pascal, 'typescript': camel}.get(lang, snake)(method.name)
    require(not re.search(r'\b' + public + r'\s*\(', code), f'{path}: a symbol for {public} already exists')
    snippet = stub(lang, method)
    if lang in ('java', 'dotnet', 'typescript'):
        closing = '};' if lang == 'typescript' else '}'
        prefix, found, after = code.rpartition(closing)
        require(found and not after.strip() and (lang != 'typescript' or prefix.rstrip().endswith((',', '{'))),
                f'{path}: cannot locate an unambiguous insertion point, implement {public} by hand')
        code = prefix + '\n' + snippet + closing + after
    else:
        code += '\n' + snippet
    return path, code.encode()


def rust(surface):
    blocks = []
    for method in surface.methods:
        params, args, result = parts('rust', method)
        name = snake(method.name)
        blocks.append(f'        fn {name}({params}) -> Result<{result}, String> {{ super::{name}({args}) }}')
    path = '::'.join(snake(part) for part in surface.path.split(':'))
    return ('''\n#[cfg(target_arch = "wasm32")]
mod component {
    wit_bindgen::generate!({path: "wit", world: "service"});
    struct Capsule;
''' + f'    impl exports::{path}::api::Guest for Capsule {{\n' + '\n'.join(blocks) +
            '\n    }\n    export!(Capsule);\n}\n')


def java(surface, sources):
    blocks = []
    for method in surface.methods:
        params, args, result = parts('java', method)
        name = camel(method.name)
        target = language.java_target(name, sources, result, params)
        blocks.append(f'    public Result<{result}, String> {name}({params}) {{\n'
                      f'        return new {target}().{name}({args});\n    }}\n')
    return ('''package dev.latent.app;
import dev.latent.generated.Bindings;
import dev.latent.guest.Result;

public final class Capsule implements Bindings.Exports {
''' + ''.join(blocks) + '}\n').encode()


def go(surface, target):
    blocks = []
    for method in surface.methods:
        params, args, result = parts('go', method)
        name = pascal(method.name)
        blocks.append(f'''func {name}({params}) wit.Result[{result}, string] {{
    lsfOutput, lsfError := handler.{name}({args})
    if lsfError != nil {{
        return wit.Err[{result}, string](lsfError.Error())
    }}
    return wit.Ok[{result}, string](lsfOutput)
}}
''')
    return (f'package export_{surface.module}_api\n\n' + f'''import (
    handler "wit_component/{target}"
    wit "go.bytecodealliance.org/pkg/wit/types"
)

''' + '\n'.join(blocks)).encode()


def c(surface, code):
    require(code.count('#include "lsf/handler.h"') == 1, 'src/main.c: include lsf/handler.h')
    header = language.C_HEADER.replace('lsf_text *value, *error;', 'lsf_text *value, *error; void *scalar; unsigned int width;')
    for kind in ('u32', 'bool'):
        t = TYPES['c'][kind]
        header += f'''
static inline void lsf_{kind}(lsf_reply *reply, {t} value) {{
    lsf_require(!reply->done && reply->scalar && reply->width == sizeof({t}));
    *({t} *)reply->scalar = value;
    reply->ok = reply->done = true;
}}
'''
    header = header.replace('!reply->done);\n    const size_t', '!reply->done && reply->value);\n    const size_t')
    # These are SDK conveniences. A handler need not use every result type.
    header = ('#define LSF_INLINE static inline __attribute__((unused))\n'
              + header.replace('static inline ', 'LSF_INLINE ') + '\n#undef LSF_INLINE\n')
    include = '#include "lsf/handler.h"'
    resume = code[:code.index(include)].count('\n') + 2
    code = code.replace(include, header + f'\n#line {resume} "src/main.c"')
    for method in surface.methods:
        name = snake(method.name)
        params, args, cleanup = [], [], []
        for i, (_, ty) in enumerate(method.args):
            arg = f'lsf_arg{i}'
            if ty == 'string':
                params.append('probe_string_t *' + arg)
                args.append('*' + arg)
                cleanup.append(f'    probe_string_free({arg});\n')
            else:
                params.append(TYPES['c'][ty] + ' ' + arg)
                args.append(arg)
        text = method.result == 'string'
        params.extend([('probe_string_t' if text else TYPES['c'][method.result]) + ' *lsf_output',
                       'probe_string_t *lsf_failure'])
        args.append('&lsf_response')
        code += (f'\nbool exports_{surface.module}_api_{name}({", ".join(params)}) {{\n'
                 '    lsf_reply lsf_response = {false, false, ' +
                 ('lsf_output, lsf_failure, NULL, 0' if text else 'NULL, lsf_failure, lsf_output, sizeof(*lsf_output)') + '};\n'
                 f'    {name}({", ".join(args)});\n' + ''.join(cleanup) +
                 '    lsf_require(lsf_response.done);\n    return lsf_response.ok;\n}\n')
    return code


def project(spec, sources, surface):
    lang = spec.language
    key = language.ENTRY[lang]
    if lang == 'java':
        require(key not in sources, 'application shadows the generated entrypoint')
        sources[key] = java(surface, sources)
        return
    require(key in sources, f'{key}: missing handler')
    code = sources[key].decode()
    if lang == 'rust':
        code += rust(surface)
    elif lang == 'c':
        code = c(surface, code)
    elif lang == 'typescript':
        code = language.typescript(code, spec.template, public=False, package=surface.path.replace(':', '-'),
                                  local=any(n.name == 'call' for n in spec.access), resources=bool(spec.resources))
    sources[key] = code.encode()


def dotnet_entry(sources, package, methods):
    """Keep author namespaces and line numbers. Only the SDK entry sees generated export types."""
    namespace = '.'.join(camel(part) for part in package.split(':'))
    generated = ['using ServiceWorld;', f'namespace ServiceWorld.wit.Exports.{namespace};',
                 'public class ApiExportsImpl : IApiExports', '{']
    for method in methods:
        name = pascal(method.name)
        params, args, result = parts('dotnet', method)
        targets = []
        for path, raw in sources.items():
            text = raw.decode()
            require('class ApiExportsImpl' not in text and 'namespace ServiceWorld' not in text,
                    f'{path}: reserved generated class or namespace')
            declarations = re.findall(r'public\s+static\s+Result\s*<\s*(\w+)\s*,\s*string\s*>\s+'
                                      + name + r'\s*\(([^()]*)\)', text)
            if not declarations:
                continue
            expected = [TYPES['dotnet'][t] for _, t in method.args]
            actual = [p.strip().split()[0] for p in declarations[0][1].split(',') if p.strip()]
            require(len(declarations) == 1 and declarations[0][0] == result and expected == actual,
                    f'{path}: expected public static Result<{result}, string> {name}({params})')
            scope = re.findall(r'(?m)^\s*namespace\s+([A-Za-z_][\w.]*)\s*[;{]', text)
            classes = re.findall(r'(?m)^\s*public\s+(?:(?:sealed|static|partial)\s+)?class\s+([A-Za-z_]\w*)', text)
            require(len(scope) == len(classes) == 1, f'{path}: choose one public handler class with a namespace')
            targets.append(f'global::{scope[0]}.{classes[0]}.{name}')
        require(len(targets) == 1, f'expected a single C# method for {name}')
        generated.append(f'    public static Result<{result}, string> {name}({params}) => {targets[0]}({args});')
    generated.append('}')
    entry = 'src/LsfEntry.cs' if 'src/Main.cs' in sources else 'src/Main.cs'
    require(entry not in sources, 'src/LsfEntry.cs is reserved by the SDK')
    sources[entry] = ('\n'.join(generated) + '\n').encode()
