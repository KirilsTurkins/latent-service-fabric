"""Application checks shared by the private language service and the compiler."""
from __future__ import annotations

import re

from .common import DevError, decode, require


FILE = 'lsf-type-checks.json'
CONFIG = 'tsconfig.json'
# Neither module selection nor emission can be overridden by a type check.
CHECKS = frozenset({
    'allowUnreachableCode', 'allowUnusedLabels', 'exactOptionalPropertyTypes',
    'forceConsistentCasingInFileNames', 'noFallthroughCasesInSwitch', 'noImplicitOverride',
    'noImplicitReturns', 'noPropertyAccessFromIndexSignature', 'noUncheckedIndexedAccess',
    'noUnusedLocals', 'noUnusedParameters', 'noUncheckedSideEffectImports',
})
FIXED = {'target': 'ES2022', 'module': 'ESNext', 'moduleResolution': 'Bundler',
         'strict': True, 'noEmit': True, 'lib': ['ES2022'], 'types': []}


def verified(options):
    require(isinstance(options, dict) and all(k in CHECKS and type(v) is bool for k, v in options.items()),
            'typescript-checks-invalid')
    return options


# Separate tokens to preserve comment-like text inside strings. Replace
# comments with whitespace so "t/*...*/rue" cannot be fused into a value.
TOKEN = re.compile(r'"(?:[^"\\\n\r]|\\.)*"|//[^\n\r]*|/\*[\s\S]*?\*/|[^\s]')


def read_config(raw):
    require(len(raw) <= 65536, 'tsconfig.json exceeds 64 KiB')
    try:
        text = TOKEN.sub(lambda m: ' ' if m[0].startswith(('//', '/*')) else m[0], raw.decode('utf-8-sig'))
        def trailing(match):
            if match[0] != ',':
                return match[0]
            if text[:match.start()].rstrip().endswith(('{', '[', ',')):
                raise ValueError('unexpected comma')
            return ''
        text = re.sub(r'"(?:[^"\\\n\r]|\\.)*"|,(?=\s*[}\]])', trailing, text)
        value = decode(text.encode(), 65536)
    except (ValueError, RecursionError):
        raise DevError('tsconfig.json: invalid JSON with comments or duplicate option') from None
    require(isinstance(value, dict), 'tsconfig.json: expected a configuration object')
    return value


def selected(raw, source):
    config = read_config(raw)
    for name in config:
        require(name in ('compilerOptions', 'include', '$schema'),
                f'tsconfig.json: {name} is outside the private build, keep a separate editor configuration')
    include = config.get('include')
    if 'include' in config:
        require(isinstance(include, list) and include and all(isinstance(p, str) and
                p.removeprefix('./') in (source, source + '/**/*', source + '/**/*.ts') for p in include),
                f'tsconfig.json: include must select the complete {source} tree')
    options = config.get('compilerOptions', {})
    require(isinstance(options, dict), 'tsconfig.json: expected a compilerOptions object')
    result = {}
    for key, value in options.items():
        field = f'tsconfig.json: compilerOptions.{key}'
        if key in FIXED:
            expected = FIXED[key]
            if isinstance(expected, str):
                ok = isinstance(value, str) and value.casefold() == expected.casefold()
            elif key == 'lib':
                ok = isinstance(value, list) and len(value) == 1 and str(value[0]).casefold() == 'es2022'
            else:
                ok = type(value) is type(expected) and value == expected
            require(ok, f'{field} conflicts with the selected guest compiler')
        else:
            require(key in CHECKS, f'{field} cannot override the guest toolchain or SDK resolution')
            require(type(value) is bool, f'{field} must be a boolean')
            result[key] = value
    return verified(result)


def check_packages(native):
    """Forbid a shadow even if esbuild would eventually tree-shake it."""
    for name in ('package.json', 'package-lock.json'):
        if name not in native:
            continue
        value = decode(native[name], 16 * 1024 * 1024, maximum_items=500000)
        require(isinstance(value, dict), f'{name}: expected an npm manifest')
        packages = value.get('packages', {}) if name == 'package-lock.json' else {'': value}
        require(isinstance(packages, dict), f'{name}: invalid package map')
        for path, item in packages.items():
            require(isinstance(item, dict), f'{name}: invalid package entry')
            keys = [path, item.get('name', '')]
            for field in ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies'):
                deps = item.get(field, {})
                require(isinstance(deps, dict), f'{name}: invalid {field}')
                keys.extend(deps)
            require(all(isinstance(key, str) and '@lsf' not in key.casefold().split('/') for key in keys),
                    f'{name}: @lsf is reserved for the selected SDK')
