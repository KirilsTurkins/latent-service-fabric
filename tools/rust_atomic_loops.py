"""Bounded front-end pass for atomic waits and scalar loops on the owned thread profile.

Recognize complete leaf modules, never expressions found by substring search.
Each turn follows a completed comparison or failed exchange on a taken back edge.
Inputs, load ordering, successful exit, and the original source CAS stay intact.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import tomllib

from tools.build_snapshot import canonical, digest
from tools.dev_workflow.common import require

KEY = 'runtimeAtomicLoops'
LIMIT = 64
TYPES = {'AtomicBool': 'bool', **{'Atomic' + t.capitalize(): t for t in
                                 ('u8', 'u16', 'u32', 'usize', 'i8', 'i16', 'i32', 'isize')}}
# No body temporaries, user calls, implicit drops, pointer mutation, or live
# read-modify-write sequence may straddle a compiler-inserted checkpoint.
TURN = (b' #[cfg(all(target_arch = "wasm32", target_os = "unknown", '
        b'not(target_feature = "atomics")))] ::std::hint::spin_loop(); ')
TOKEN = re.compile(rb'//[^\r\n]*|\s+|[a-zA-Z_][a-zA-Z_0-9]*|[0-9][0-9_]*|::|==|!=|<=|>=|->|\.\.|.', re.S)


class Unsupported(ValueError):
    """Anything outside the grammar keeps its original bytes."""


def module(source):
    if len(source) > 65536 or not any(word in source for word in (b'while', b'for', b'loop')) or not source.isascii():
        return None
    tokens = [(match[0].decode('ascii'), match.end()) for match in TOKEN.finditer(source)
              if not match[0].isspace() and not match[0].startswith(b'//')]
    pos = 0

    def take(*choices):
        nonlocal pos
        if pos == len(tokens) or (choices and tokens[pos][0] not in choices):
            raise Unsupported
        pos += 1
        return tokens[pos - 1][0]

    def maybe(value):
        if pos < len(tokens) and tokens[pos][0] == value:
            take(value)
            return True
        return False

    def identifier():
        name = take()
        if not name.isidentifier():
            raise Unsupported
        return name

    def atomic():
        maybe('::')
        for token in ('std', '::', 'sync', '::', 'atomic', '::'):
            take(token)

    def ordering(*choices):
        if 'Ordering' not in imports or tokens[pos][0] != 'Ordering':
            atomic()
        take('Ordering')
        take('::')
        return take(*choices)

    def condition(value, kind, other, *, exit_test=False):
        negated = maybe('!')
        take(value)
        take('.')
        if maybe('load'):
            take('(')
            order = ordering('Relaxed', 'Acquire', 'SeqCst')
            take(')')
            if other is not None:
                take('==', '!=', '<', '>', '<=', '>=')
                take(other)
            elif kind != 'AtomicBool':
                raise Unsupported
            if negated and kind != 'AtomicBool':
                raise Unsupported
            return {'order': order}
        # A swap is contended only when it returned the value it wrote.
        # Opposite polarity would run the turn after acquiring the lock.
        if other is not None:
            raise Unsupported
        if maybe('swap'):
            if kind != 'AtomicBool' or exit_test:
                raise Unsupported
            take('(')
            busy = take('false' if negated else 'true')
            take(',')
            order = ordering('Acquire', 'AcqRel', 'SeqCst')
            maybe(',')
            take(')')
            return {'method': 'swap', 'order': order, 'busy': busy}
        if negated:
            raise Unsupported
        method = take('compare_exchange', 'compare_exchange_weak')
        take('(')
        low, high = ('false', 'true') if kind == 'AtomicBool' else ('0', '1')
        expected = take(low, high)
        take(',')
        busy = take(low if expected == high else high)
        take(',')
        order = ordering('Acquire', 'AcqRel', 'SeqCst')
        take(',')
        failure = ordering('Relaxed', 'Acquire', 'SeqCst')
        maybe(',')
        for token in (')', '.', 'is_ok' if exit_test else 'is_err', '(', ')'):
            take(token)
        return {'method': method, 'order': order, 'failureOrder': failure, 'busy': busy}

    def exit_loop(value, kind, other):
        # A break or return skips the inserted statement entirely. Do not
        # suspend after acquiring the lock, or inside a temporary's lifetime.
        take('{')
        take('if')
        site = condition(value, kind, other, exit_test=True)
        take('{')
        action = take('break', 'return')
        maybe(';')
        take('}')
        if len(points) == LIMIT:
            raise Unsupported
        points.append({'offset': tokens[pos - 1][1], 'type': kind, 'exit': action, **site})
        take('}')

    def body(value, kind, site):
        take('{')
        points.append({'offset': tokens[pos - 1][1], 'type': kind, **site})
        if len(points) > LIMIT:
            raise Unsupported
        # Test-and-test-and-set avoids repeated writes to an occupied lock.
        # The inner loop can run forever independently of the outer one.
        if 'busy' in site and maybe('while'):
            if kind != 'AtomicBool':
                raise Unsupported
            if maybe('!') != (site['busy'] == 'false'):
                raise Unsupported
            for token in (value, '.', 'load', '('):
                take(token)
            order = ordering('Relaxed', 'Acquire', 'SeqCst')
            take(')')
            body(value, kind, {'method': 'load', 'order': order})
        take('}')

    def fold():
        # A local scalar accumulator over a read-only primitive slice or
        # integer range. No arbitrary Iterator, trait dispatch or closures.
        state = identifier()
        take(':')
        scalar = take('u32', 'u64', 'usize')
        take(',')
        data = identifier()
        take(':')
        view = maybe('&')
        if view:
            take('[')
            element = take('u8', 'u16', 'u32', 'u64', 'usize')
            take(']')
        else:
            element = take(scalar)
        maybe(',')
        for token in (')', '->', scalar, '{', 'for'):
            take(token)
        if view:
            take('&')
        item = identifier()
        if len({item, state, data}) != 3:
            raise Unsupported
        take('in')
        if not view:
            take('0')
            take('..')
        take(data)
        take('{')

        def operand():
            if maybe(item):
                if element != scalar or tokens[pos][0] == 'as':
                    take('as')
                    take(scalar)
            elif not re.fullmatch('[0-9][0-9_]{0,38}', take()):
                raise Unsupported

        operations = 0
        while tokens[pos][0] != '}':
            take(state)
            if maybe('='):
                take(state)
                take('.')
                take('wrapping_mul', 'wrapping_add', 'wrapping_sub')
                take('(')
                operand()
                take(')')
            else:
                take('^', '&', '|')
                take('=')
                operand()
            take(';')
            operations += 1
            if operations > 16:
                raise Unsupported
        if not operations or len(points) == LIMIT:
            raise Unsupported
        # The last assignment has finished. No operation on an element is
        # interrupted, and an empty slice incurs no scheduler call.
        points.append({'offset': tokens[pos - 1][1], 'type': scalar, 'element': element,
                       'method': 'slice' if view else 'range', 'operations': operations})
        take('}')
        take(state)
        take('}')

    imports = set()
    points = []
    try:
        while maybe('use'):
            atomic()
            group = maybe('{')
            imports.add(take(*TYPES, 'Ordering'))
            if group:
                while maybe(','):
                    if tokens[pos][0] == '}':
                        break
                    imports.add(take(*TYPES, 'Ordering'))
                take('}')
            take(';')
        while pos < len(tokens):
            if maybe('pub') and maybe('('):
                take('crate', 'super')
                take(')')
            take('fn')
            identifier()
            take('(')
            if maybe('mut'):
                fold()
                continue
            value = identifier()
            take(':')
            take('&')
            if pos < len(tokens) and tokens[pos][0] not in imports:
                atomic()
            kind = take(*TYPES)
            other = None
            if maybe(',') and tokens[pos][0] != ')':
                other = identifier()
                take(':')
                take(TYPES[kind])
                maybe(',')
            take(')')
            take('{')
            if maybe('loop'):
                exit_loop(value, kind, other)
            else:
                take('while')
                body(value, kind, condition(value, kind, other))
            take('}')
    except (Unsupported, IndexError):
        return None
    if not points:
        return None
    result = source
    for point in reversed(points):
        offset = point['offset']
        result = result[:offset] + TURN + result[offset:]
    return result, points


def candidate(row):
    return (row.get('role') == 'application' and row.get('format') == 'directory'
            and row.get('metadata', {}).get('ecosystem') == 'cargo')


def standard_library(spec, files):
    """Keep the generated absolute ::std path on ordinary Cargo library targets."""
    package = spec.get('package', {})
    library = spec.get('lib', {})
    if (package.get('edition') not in ('2018', '2021', '2024')
            or library.get('path', 'src/lib.rs') != 'src/lib.rs' or 'src/lib.rs' not in files
            or library.get('proc-macro') or library.get('proc_macro')
            or library.get('name', package.get('name')) == 'std'
            or package.get('build') or 'build.rs' in files):
        return False
    # Cargo passes a dependency's local name via --extern even when it
    # differs from the package name. Target-specific aliases count too.
    for table in (spec, *spec.get('target', {}).values()):
        if 'std' in table.get('dependencies', {}):
            return False
    return True


def lower(row, files):
    if not candidate(row):
        return {}, None
    spec = tomllib.loads(files['Cargo.toml'].decode('utf-8'))
    if not standard_library(spec, files):
        return {}, None
    sources = {path: raw for path, raw in files.items() if path.endswith('.rs') and path.startswith('src/')}
    if any(re.search(rb'\b(?:unsafe|no_std|no_core|include|include_str|include_bytes|global_allocator|extern)\b'
                     rb'|\b(?:mod|as)\s+(?:r#)?std\b', raw)
           for raw in sources.values()):
        return {}, None
    changes = {}
    sites = {}
    for path in sorted(sources):
        result = module(sources[path])
        if result is None:
            continue
        changes[path], sites[path] = result
        if sum(map(len, sites.values())) > LIMIT:
            return {}, None
    if not changes:
        return {}, None
    if row['metadata'].get('vendorChecksum') is not None:
        require('.cargo-checksum.json' in files, 'rust-atomic-loops-vendor-input')
        checksum = json.loads(files['.cargo-checksum.json'])
        require(checksum['package'] == row['metadata']['vendorChecksum']['package']
                and checksum['files'] == {path: digest(raw)[7:] for path, raw in files.items()
                                          if path != '.cargo-checksum.json'}, 'rust-atomic-loops-vendor-input')
        for path, raw in changes.items():
            checksum['files'][path] = digest(raw)[7:]
        changes['.cargo-checksum.json'] = canonical(checksum) + b'\n'
    elif '.cargo-checksum.json' in files:
        return {}, None
    return changes, {'version': 1, 'sites': sites, 'recipe': digest(Path(__file__).read_bytes())}


def verify(verified, selected):
    rows = {row['id']: row for row in verified.lock['artifacts']}
    for transform in verified.lock['transformations']:
        if KEY not in transform['selection']:
            continue
        row = rows[transform['artifact']]
        require(selected and candidate(row), 'rust-atomic-loops-profile')
        original = json.loads(verified.store.get(**row['original']))
        files = {item['path']: verified.store.get(item['digest'], item['size']) for item in original}
        changes, material = lower(row, files)
        require(material is not None and material == transform['selection'][KEY], 'rust-atomic-loops-recipe')
        actual = {item['path']: item['digest'] for item in row['files']}
        if '.cargo-checksum.json' in changes and actual['Cargo.toml'] != digest(files['Cargo.toml']):
            checksum = json.loads(changes['.cargo-checksum.json'])
            checksum['files']['Cargo.toml'] = actual['Cargo.toml'][7:]
            changes['.cargo-checksum.json'] = canonical(checksum) + b'\n'
        expected = {**files, **changes}
        require(set(changes) <= {item['path'] for item in transform['changes']} <= {*changes, 'Cargo.toml'}
                and actual.keys() == expected.keys()
                and all(actual[path] == digest(raw) for path, raw in expected.items() if path != 'Cargo.toml'),
                'rust-atomic-loops-output')
