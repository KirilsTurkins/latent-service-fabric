"""Small application signatures and the single, explicit WIT projection.

This is the authoring subset the six adapters can all implement. The packaged
Rust WIT resolver is authoritative for contracts and compatibility.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .common import require

TYPES = {'string': str, 'u32': int, 'bool': bool}
EXAMPLES = {'string': 'Hello', 'u32': 42, 'bool': True}
NAME = r'[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)*'
VERSION = r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}'
PACKAGE = rf'({NAME}):({NAME})@({VERSION})'
RESERVED = frozenset("""
 abstract alias and api as async await base bool box break byte case catch char class const constructor
 continue crate default defer delegate do double dyn else enum err error export extends extern false final
 finally float fn for foreach func function gettype go goto if impl implements import in int interface
 internal is let long loop match mod move mut namespace native new nil null object operator out override
 package params private protected pub public range record ref reply require result return rune self
 short signed sizeof static string struct super switch this throw throws trait true try type typedef
 typeof u32 undefined union unsafe unsigned use using var virtual void volatile where while world yield
""".split())


def snake(value):
    return value.replace('-', '_')


def pascal(value):
    return ''.join(w.capitalize() for w in value.split('-'))


def camel(value):
    text = pascal(value)
    return text[0].lower() + text[1:]


def symbol(value):
    require(isinstance(value, str) and len(value) <= 48 and re.fullmatch(NAME, value)
            and value not in RESERVED and not value.startswith('lsf-'),
            'choose a portable lower-case operation or argument name without a reserved word')
    return value


def kind(value):
    require(isinstance(value, str) and value in TYPES, 'supported types are string, u32 and bool')
    return value


@dataclass(frozen=True)
class Method:
    name: str
    args: tuple[tuple[str, str], ...]
    result: str

    @classmethod
    def parse(cls, signature):
        require(isinstance(signature, str) and len(signature) <= 768, 'expected a short method signature')
        match = re.fullmatch(rf'({NAME})\s*\(([^()]*)\)\s*->\s*({NAME})', signature.strip())
        require(match, 'use a signature such as echo(text: string) -> string')
        params = []
        for field in match[2].split(',') if match[2].strip() else ():
            name, sep, value = field.partition(':')
            require(sep, 'expected argument name:type')
            params.append((symbol(name.strip()), kind(value.strip())))
        require(len(params) <= 12 and len({camel(n) for n, _ in params}) == len(params),
                'duplicate argument or more than 12 parameters')
        return cls(symbol(match[1]), tuple(params), kind(match[3]))

    @property
    def parameters(self):
        return ', '.join(f'{name}: {t}' for name, t in self.args)

    @property
    def signature(self):
        return f'{self.name}({self.parameters}) -> {self.result}'

    @property
    def wit(self):
        return f'    {self.name}: func({self.parameters}) -> result<{self.result}, string>;'

    @property
    def types(self):
        return tuple(TYPES[k] for _, k in self.args), TYPES[self.result]

    def example(self):
        return [EXAMPLES[k] for _, k in self.args], EXAMPLES[self.result]


@dataclass(frozen=True)
class Surface:
    package: str
    methods: tuple[Method, ...]

    @property
    def path(self):
        return self.package.partition('@')[0]

    @property
    def world(self):
        return self.path + '/service@' + self.package.partition('@')[2]

    @property
    def contract(self):
        return self.world.replace('/service@', '/api@')

    @property
    def module(self):
        return snake(self.path).replace(':', '_')

    def operation(self, name):
        found = [m for m in self.methods if m.name == name]
        require(len(found) == 1, 'unknown operation, see lsf api inspect')
        return found[0]

    def document(self, suffix='world service {\n    export api;\n}\n'):
        methods = '\n'.join(m.wit for m in self.methods)
        return f'package {self.package};\n\ninterface api {{\n{methods}\n}}\n\n{suffix}'.encode()


def declared(package, methods):
    require(isinstance(package, str) and len(package) <= 112, 'use a versioned package like shop:billing@1.0.0')
    match = re.fullmatch(PACKAGE, package)
    require(match and all(len(p) <= 48 and p not in RESERVED for p in match.groups()[:2])
            and match[1] not in ('latent', 'wasi'), 'choose a non-reserved versioned application package')
    require(1 <= len(methods) <= 32, 'declare 1 to 32 methods')
    parsed = tuple(Method.parse(signature) for signature in methods)
    require(len({camel(x.name) for x in parsed}) == len(parsed), 'duplicate method or generated name collision')
    return Surface(package, parsed)


def imports(text):
    return sorted(set(re.findall(r'(?m)^\s*import\s+([^;]+);', text)))


def from_wit(raw: bytes, preset: bytes) -> Surface:
    """Refuse constructs we cannot lower. Never remove an import to fit a recipe."""
    require(len(raw) <= 65536, 'application WIT too large')
    source = re.sub(r'//[^\n]*', '', raw.decode())
    match = re.fullmatch(r'\s*package\s+([^\s;]+)\s*;\s*interface\s+api\s*\{([^{}]*)\}\s*(.+)', source, re.S)
    require(match, 'expected a versioned package, interface api and one service world')
    suffix = preset.decode().split('world service', 1)[1]
    require(''.join(match[3].split()) in ('worldservice{exportapi;}', 'worldservice' + ''.join(suffix.split())),
            'unsupported world, expected service exporting api with the locked runtime imports')
    methods = []
    interface = match[2]
    if 'async func' in preset.decode():
        interface = re.sub(r'async\s+func', 'func', interface)
    items = interface.strip().split(';')
    require(not items[-1], 'each function needs a trailing semicolon')
    for item in items[:-1]:
        fn = re.fullmatch(rf'\s*({NAME})\s*:\s*func\s*\(([^()]*)\)\s*->\s*result\s*<\s*({NAME})\s*,\s*string\s*>\s*', item)
        require(fn, 'unsupported method, use func(...) -> result<type, string>')
        methods.append(f'{fn[1]}({fn[2]}) -> {fn[3]}')
    return declared(match[1], methods)


def apply(spec, files, authored, owner):
    key = 'app/wit/world.wit'
    preset = files[key]
    if spec.template != 'greeting':
        require(not spec.api or authored[spec.api] == preset, 'this profile needs the exact locked interface')
        return None
    if spec.api:
        surface = from_wit(authored[spec.api], preset)
    elif spec.methods:
        surface = declared(spec.package, spec.methods)
    else:
        return None
    require(surface.path.split(':')[0] == spec.tenant, 'API namespace must match the project tenant')
    suffix = 'world service' + preset.decode().split('world service', 1)[1]
    # Preserve the exact WIT when the author supplied the complete selected world.
    if spec.api and imports(authored[spec.api].decode()) == imports(preset.decode()):
        files[key] = authored[spec.api]
    else:
        files[key] = surface.document(suffix)
    owner['world'] = surface.world
    return surface
