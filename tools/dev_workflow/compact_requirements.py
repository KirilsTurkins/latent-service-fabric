"""Small application declarations, expanded only inside a verified compiler projection."""
from __future__ import annotations

from dataclasses import dataclass
import re

from . import http_fixture, local_service_fixture, paths, secret_fixture
from .common import DevError, digest, encode, identifier, members, require

LOG = ('latent:log/log@0.1.0', 'activation-log-v1', 'write', 'log')
PROFILES = {'log': LOG, 'http': http_fixture.PROVIDER, 'secrets': secret_fixture.PROVIDER,
            'call': local_service_fixture.PROVIDER}
PACKAGES = {'log': 'log', 'http': 'http-v2', 'secrets': 'secrets', 'call': 'invocation'}
LEVELS = ('trace', 'debug', 'info', 'warn', 'error')


@dataclass(frozen=True)
class Need:
    name: str
    optional: bool
    values: tuple

    @property
    def contract(self):
        return PROFILES[self.name][0]

    def value(self):
        return dict(self.values) if self.name in ('call', 'http') else list(self.values)


@dataclass(frozen=True)
class Resource:
    path: str
    source: str
    media: str


def levels(values):
    require(isinstance(values, list) and 1 <= len(values) <= len(LEVELS)
            and all(v in LEVELS for v in values) and len(values) == len(set(values)),
            'choose unique log levels from trace, debug, info, warn and error')
    return values


def http(value, port, *, status=200, body=''):
    """Only a private loopback peer handles development HTTP."""
    return http_fixture.validate({'port': port, 'exchanges': [{
        'method': value['method'], 'path': value['path'], 'requestBody': '', 'status': status, 'responseBody': body}]})


def parse(doc, *, source, tests, template):
    from tools import guest_resources as gr
    app = []
    given = doc.get('resource', [])
    require(isinstance(given, list) and len(given) <= gr.MAX_COUNT, 'use one [[resource]] table per public file')
    spellings, leaves = {}, set()
    for entry in given:
        members(entry, {'path', 'source', 'media'})
        path = paths.relative(entry['source'])
        require(not paths.excluded(path) and not path.startswith((source + '/', 'tests/', 'libraries/', 'vendor/',
                '.git/', '.lsf/')) and path not in ('lsf.toml', 'lsf.lock', tests, source) and
                not path.startswith('.') and not any(part.startswith('.') for part in path.split('/')),
                'put public files in a separate directory such as assets/')
        try:
            public = gr.name(entry['path'])
            gr.register(public, spellings, leaves)
            gr.name(path, 1024)
            app.append(Resource(public, path, gr.media(entry['media'])))
        except gr.ResourceError as exc:
            raise DevError(exc.code) from None
    access = members(doc.get('access', {}), set(), {'optional', *PROFILES})
    require(not access or template in ('greeting', 'shipping', 'word-count'),
            'use the selected transaction or runtime profile for this starter')
    optional = access.get('optional', [])
    require(isinstance(optional, list) and all(isinstance(k, str) and k in access and k in PROFILES for k in optional)
            and len(optional) == len(set(optional)), 'list only explicitly declared optional access')
    needs = []
    for key in PROFILES:
        if key not in access:
            continue
        value = access[key]
        if key == 'log':
            levels(value)
        if key == 'secrets':
            require(isinstance(value, list), 'list the dev- secret references')
            secret_fixture.validate({'references': [{'name': v} for v in value]})
        if key == 'http':
            members(value, {'destination', 'method', 'path'})
            identifier(value['destination'])
            http(value, 18080)
            require(all(p not in ('.', '..') for p in value['path'].split('/')) and '//' not in value['path'],
                    'declare one exact HTTP path without traversal')
        if key == 'call':
            members(value, {'service', 'contract', 'function'})
            identifier(value['function'])
            local_service_fixture.validate({'service': value['service'], 'contract': value['contract'],
                'project': 'callee', 'deployment': 'callee', 'recipeSha256': digest(b'')})
        needs.append(Need(key, key in optional, tuple(sorted(value.items())) if isinstance(value, dict) else tuple(value)))
    return tuple(app), tuple(needs)


def render(spec):
    from .compact_model import quoted
    lines = []
    for entry in spec.resources:
        lines.extend(['', '[[resource]]', 'path = ' + quoted(entry.path), 'source = ' + quoted(entry.source),
                      'media = ' + quoted(entry.media)])
    if spec.access:
        lines += ['', '[access]']
        optional = [need.name for need in spec.access if need.optional]
        if optional:
            lines += ['optional = ' + quoted(optional)]
        for row in spec.access:
            if row.name not in ('http', 'call'):
                lines += [row.name + ' = ' + quoted(row.value())]
        for row in spec.access:
            if row.name in ('http', 'call'):
                lines += ['', '[access.' + row.name + ']', *(k + ' = ' + quoted(v) for k, v in row.values)]
    return lines


def resources(spec, authored, files, descriptor):
    from tools import guest_resources as gr
    if not spec.resources:
        return
    rows = []
    for index, entry in enumerate(spec.resources):
        name = f'app/content/{index}'
        require(name not in files and entry.source in authored, 'missing or reserved application resource')
        files[name] = authored[entry.source]
        rows.append({'source': name, 'path': entry.path, 'mediaType': entry.media})
    raw = encode({'schemaVersion': gr.PROFILE, 'resources': rows})
    files[gr.MANIFEST] = raw
    try:
        gr.select(files)
    except gr.ResourceError as exc:
        raise DevError(exc.code) from None
    descriptor['resourceInputs'] = {'manifestDigest': digest(raw)}
    descriptor['inputRoots'].append(gr.MANIFEST)


def world(spec, files, owner):
    """Select platform interfaces from the authenticated SDK, never a dependency suggestion."""
    if not spec.access:
        return
    name = 'app/wit/world.wit'
    raw = files[name].decode()
    limits = owner['limits']
    budget = {'log': ('logBytes', 4096, 16384), 'http': ('outboundRequests', 1, 8), 'call': ('childCalls', 1, 8)}
    declarations = []
    for need in spec.access:
        package = PACKAGES[need.name]
        package_path = 'app/vendor/lsf/wit/platform/' + package + '/package.wit'
        require(package_path in files, f'{need.name} unavailable for the selected {spec.language} toolkit')
        if need.name in budget:
            key, default, maximum = budget[need.name]
            value = dict(spec.limits).get(key, default)
            require(1 <= value <= maximum, f'choose a {key} budget between 1 and {maximum} for local testing')
            limits[key] = value
        target = 'app/wit/deps/' + package + '/package.wit'
        require(files.get(target, files[package_path]) == files[package_path], 'different platform WIT package')
        files[target] = files[package_path]
        if not re.search(r'\bimport\s+' + re.escape(need.contract) + r'\s*;', raw):
            declarations.append('    import ' + need.contract + ';')
    require(raw.count('world service {') == 1, 'provide a service world for the requested capabilities')
    if any(n.name in ('call', 'http') for n in spec.access):
        # A blocking export cannot yield to the host's asynchronous HTTP
        # and child-call implementations. Preserve this in the reviewed ABI.
        raw = re.sub(r':\s*func\s*\(', ': async func(', raw)
    if declarations:
        raw = raw.replace('world service {', 'world service {\n' + '\n'.join(declarations))
    files[name] = raw.encode()


def incompatible(view):
    if (view.spec.language == 'c' and any(n.name in ('http', 'call') for n in view.spec.access)
            and b'_callback(' not in view.files['app/src/main.c']):
        return ['the synchronous C handler cannot await this operation, implement the asynchronous SDK callback']
    return []


def adapters(spec, files):
    if spec.language != 'rust':
        return
    path = 'app/src/lib.rs'
    code = files[path].decode()
    source, marker, bridge = code.rpartition('mod component {')
    require(marker and 'wit_bindgen::generate!' in bridge, 'missing Rust export adapter')
    bindings = []
    for n in spec.access:
        name = 'service' if n.name == 'call' else n.name
        bindings.append(f'"{n.contract}": latent_guest::bindings::{name}')
    default = 'wit_bindgen::generate!({path: "wit", world: "service"});'
    require(bridge.count(default) == 1, 'unexpected Rust binding profile')
    bridge = bridge.replace(default, 'wit_bindgen::generate!({path: "wit", world: "service", generate_all, with: {'
                            + ', '.join(bindings) + '}});')
    if any(n.name in ('http', 'call') for n in spec.access):
        bridge = re.sub(r'(?m)^(\s*)fn ', r'\1async fn ', bridge)
        for name in re.findall(r'(?m)^pub\s+async\s+fn\s+(\w+)\(', source):
            bridge = re.sub(r'\bsuper::' + name + r'\([^()]*\)', r'\g<0>.await', bridge)
    files[path] = (source + marker + bridge).encode()
