"""Static applications, short route declarations and bounded public asset selection."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import tempfile

from tools import static_site
from tools.build_snapshot import SnapshotError
from . import compact_model as model, paths
from .common import DevError, digest, encode, require

METHODS = ('GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS')
CONTRACT = 'latent:web/application@0.1.0'
API_PROFILE = 'buffered-v1'
STATIC = 'static-site-v1'
MAX_ROUTES = 16
INPUT = 'site'


def canonical_path(name):
    try:
        return static_site.public_path(name)
    except SnapshotError as exc:
        raise DevError('invalid public path, use a literal path outside /_lsf') from exc


@dataclass(frozen=True)
class Site:
    name: str
    version: str
    output: str
    entry: str
    fallback: str
    index: str
    error: str | None
    styles: tuple[str, ...]
    routes: tuple[tuple[str, str, str], ...]
    fixture: bool

    @property
    def spec(self):
        if not self.routes:
            return model.Spec(self.package, 'typescript', 'site', version=self.version)
        return model.Spec(self.name + '-api', 'typescript', version=self.version)

    @property
    def package(self):
        return self.name + '-site'

    @classmethod
    def parse(cls, raw):
        doc = model.parse(raw, model.MANIFEST)
        model.fields(doc, ('name', 'site'), ('format', 'version', 'route', 'language'))
        require(doc.get('language', None if doc.get('route') else 'typescript') == 'typescript' and type(doc.get('format', 1)) is int
                and doc.get('format', 1) == 1, 'select the TypeScript web toolkit and format 1')
        name = model.label(doc['name'])
        model.label(name + '-site')
        spec = model.Spec.resolve({'name': name, 'language': 'typescript',
                                   **({'version': doc['version']} if 'version' in doc else {})})
        table = doc['site']
        model.fields(table, ('output',), ('entry', 'fallback', 'index', 'notFound', 'styleHashes', 'fixture',
                                         'crossOrigin'), name='[site]')
        output = paths.relative(table['output'])
        require(not paths.excluded(output) and not any(p.startswith('.') for p in output.split('/'))
                and output.split('/')[0] not in ('api', 'tests', 'lsf.lock', 'lsf.toml'),
                'select a dedicated public output directory outside the API')
        entry = canonical_path(table.get('entry', '/index.html'))
        error = canonical_path(table['notFound']) if 'notFound' in table else None
        fallback = table.get('fallback', 'none')
        index = table.get('index', 'disabled')
        require(fallback in ('none', 'spa') and index in ('disabled', 'redirect'), 'unsupported static routing mode')
        styles = table.get('styleHashes', [])
        require(type(styles) is list and len(styles) <= static_site.MAX_STYLE_HASHES
                and all(isinstance(s, str) and re.fullmatch('sha256:[a-f0-9]{64}', s) for s in styles)
                and len(set(styles)) == len(styles), 'supply distinct reviewed style hashes')
        require(table.get('crossOrigin', 'deny') == 'deny',
                'cross-origin access needs a separate HTTPS publication and exact origin policy')
        rows = doc.get('route', [])
        require(isinstance(rows, list) and len(rows) <= MAX_ROUTES, 'choose at most 16 API routes')
        routes = []
        for row in rows:
            model.fields(row, ('method', 'path', 'handler'), name='[[route]]')
            path = canonical_path(row['path'])
            require(path.startswith('/api/') and re.fullmatch(r'/api(?:/[a-zA-Z0-9_-]+)+', path),
                    'use an exact API path such as /api/status')
            method = row['method']
            require(method in METHODS, 'unsupported API method')
            require(not any(m == method and p.lower() == path.lower() for m, p, _ in routes),
                    'duplicate or shadowed API route')
            routes.append((method, path, model.label(row['handler'], 'handler')))
        fixture = table.get('fixture')
        require(fixture is None or fixture == 'status' and routes, 'choose the local status fixture for a declared API')
        return cls(name, spec.version, output, entry, fallback, index, error, tuple(sorted(styles)),
                   tuple(sorted(routes)), fixture is not None)

    def plan(self):
        access = ['GET /health on the private status fixture'] if self.fixture else []
        roles = [{'method': m, 'path': p, 'handler': 'api/' + h + '.ts', 'access': access,
                  'profile': API_PROFILE, 'fallback': '404 or 405'} for m, p, h in self.routes]
        roles += [{'method': method, 'path': '/', 'handler': self.output, 'access': [], 'profile': STATIC,
                   'fallback': self.fallback} for method in ('GET', 'HEAD')]
        return {'routes': roles, 'exposure': 'loopback only', 'crossOrigin': 'deny',
                'apiGuard': '/api' if self.routes else None, 'fixture': self.fixture}


def discover(parent, requested):
    if requested:
        candidates = [paths.relative(requested)]
    else:
        candidates = [value for value in ('dist', 'build', 'site', 'public', 'out')
                      if (parent / value / 'index.html').is_file()]
        dist = parent / 'dist'
        if os.path.lexists(dist):
            with paths.directory(dist):
                for i, folder in enumerate(dist.iterdir()):
                    require(i < 512, 'large dist directory, select --site explicitly')
                    if (folder / 'browser/index.html').is_file():
                        candidates.append(f'dist/{folder.name}/browser')
    require(len(candidates) == 1, 'select one existing build output with --site, LSF never runs the build')
    with paths.directory(parent / candidates[0]):
        return candidates[0]


def validate_name(name):
    name = paths.relative(name)
    try:
        static_site.public_file(name)
        static_site.public_path('/' + name)
    except SnapshotError as exc:
        raise DevError('remove private or unsupported assets from the public directory') from exc
    parts = name.lower().split('/')
    require(parts[0] != 'api' and not paths.excluded(name) and not any(
        p.startswith(('private.', 'secret-', 'secrets.', 'token.', 'id_rsa', 'password.', 'config.local.'))
        or p in ('lsf.toml', 'lsf.lock', 'package.json', 'package-lock.json', 'auth.json', 'service-account.json')
        for p in parts), 'remove private files or API paths from public output')
    return name


def assets(directory):
    result, observed, size = {}, set(), 0
    stack, count = [directory], 0
    while stack:
        folder = stack.pop()
        with paths.directory(folder):
            for entry in folder.iterdir():
                count += 1
                require(count <= 1024, 'public directory has too many entries')
                name = paths.relative(entry.relative_to(directory).as_posix())
                require(paths.alias(name) not in observed, 'duplicate public path')
                observed.add(paths.alias(name))
                info = entry.lstat()
                require(not static_site.is_reparse(entry) and not stat.S_ISLNK(info.st_mode), 'public links are not allowed')
                if stat.S_ISDIR(info.st_mode):
                    require(not entry.name.startswith('.') and not paths.excluded(name), 'private public directory')
                    stack.append(entry)
                    continue
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'select regular, unlinked public files')
                validate_name(name)
                raw = paths.read(directory, name, static_site.MAX_ASSET_BYTES)
                size += len(raw)
                require(len(result) < static_site.MAX_ASSETS and size <= static_site.MAX_TREE_BYTES,
                        'public output exceeds the static asset count or size limit')
                result[name] = raw
    return dict(sorted(result.items()))


def identity(site, files):
    return digest(encode([site.package, settings(site), source(files)]))


def source(files):
    return {name: digest(raw) for name, raw in sorted(files.items())}


def settings(site):
    return {'formatVersion': 1, 'profile': 'static-site-input-v1', 'name': site.package, 'version': site.version,
            'entryDocument': site.entry, 'directoryIndex': {'mode': site.index, 'document': site.entry},
            'fallback': {'mode': 'none'} if site.fallback == 'none' else {'mode': 'spa', 'document': site.entry},
            'styleHashes': list(site.styles), 'excluded': [],
            **({'errorDocument': {'profile': 'html-not-found-v1', 'document': site.error}} if site.error else {})}


def capture(site, files, tools, output):
    """Use the maintained capture validator, separating private observations from public assets."""
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        base = Path(temp)
        rows = []
        (base / 'capture').mkdir()
        for name, raw in sorted(files.items()):
            validate_name(name)
            path = 'site/' + name
            (base / path).parent.mkdir(parents=True, exist_ok=True)
            with (base / path).open('xb') as output_file:
                output_file.write(raw)
            rows.append({'source': path, 'path': '/' + name})
        observations = []
        for key, data in [('source', source(files)), ('build', settings(site)), ('toolchain', tools)]:
            name = 'capture/' + key + '.json'
            raw = encode(data)
            paths.write_new(base / name, raw)
            observations.append({'kind': key, 'source': name, 'digest': digest(raw)})
        try:
            return static_site.capture(base, {**settings(site), 'assets': rows, 'observations': observations}, output)
        except SnapshotError as exc:
            raise DevError(f'invalid public assets ({exc})') from exc
