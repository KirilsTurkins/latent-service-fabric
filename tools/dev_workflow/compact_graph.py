"""A frozen library selection, independent of workspaces, credentials and activation.

One authenticated root covers the native declarations, the compiler's native
view, the captured graph and every selected object. The transfer is a linear
sequence of bytes. No archive member can choose a destination or expand.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import tempfile

from tools import application_dependencies as capture
from tools.application_dependency_store import DependencyError, Store

from . import captured_inputs, compact_languages, dependencies, paths, state
from .common import DevError, digest, encode, members, require, sha

from .library_wire import CHUNK, INDEX_MAX, MAGIC, MAX_BYTES, filename, header, read_exact

GENERATED = {'rust': ('cargo-resolved.lock.json',), 'java': ('java-dependencies.json', 'java-resolved.lock.json'),
             'typescript': ('npm-resolved.lock.json',), 'dotnet': ('nuget-resolved.lock.json', 'global.json'),
             'go': ('go-resolved.lock.json',), 'c': ()}


def names(language):
    return {capture.MANIFEST, capture.LOCK, *('app/' + n for n in
            (*GENERATED[language], *compact_languages.NATIVE.get(language, ())))}


def local_identity(files):
    return digest(encode({name: digest(raw) for name, raw in files.items() if name.startswith('libraries/')}))


def fields(language, records):
    allowed = names(language)
    public = compact_languages.NATIVE.get(language, ())
    require(isinstance(records, list) and 2 <= len(records) <= 24, 'library-index-file-count')
    seen = set()
    for r in records:
        members(r, {'path', 'digest', 'size'})
        name = paths.relative(r['path'])
        require(name not in seen and (name in allowed or
                (name.startswith('native/') and name[7:] in public)), 'library-invalid-file')
        sha(r['digest'])
        require(type(r['size']) is int and 0 <= r['size'] <= capture.MAX_LOCK, 'library-file-size')
        seen.add(name)
    require({capture.MANIFEST, capture.LOCK} <= seen, 'library-missing-manifest')
    require(sum(r['size'] for r in records) <= 48 * 1024**2, 'library-files-limit')


def layout(spec, pins, native, files, local, *, direct, origin):
    """The preview and wire format have exactly one content identity."""
    public = {'native/' + k: v for k, v in native.items()}
    texts = dict(files, **public)
    records = [{'path': k, 'size': len(v), 'digest': digest(v)} for k, v in sorted(texts.items())]
    fields(spec.language, records)
    lock = dependencies.capture_document(files[capture.LOCK])
    rows = captured_inputs.references(lock)
    index = encode({'version': 1, 'language': spec.language, 'manifest': pins.manifest, 'preset': pins.preset,
                    'files': records, 'local': local_identity(local), 'direct': sorted(direct),
                    'origin': origin, 'objects': rows})
    require(len(index) <= INDEX_MAX and sum(r['size'] for r in rows) <= capture.MAX_CLOSURE_BYTES,
            'library-selection-too-large')
    return index, texts, rows


def serialize(index, texts, rows, objects):
    yield MAGIC
    yield len(index).to_bytes(4, 'big')
    yield index
    for name in sorted(texts):
        yield texts[name]
    for row in rows:
        yield objects.get(row['digest'], row['size'])


def create(destination, spec, pins, native, files, local, objects, *, direct, origin):
    """Only callable on a candidate previously verified by the language owner."""
    index, texts, rows = layout(spec, pins, native, files, local, direct=direct, origin=origin)
    with destination.open('xb') as stream:
        for part in serialize(index, texts, rows, objects):
            stream.write(part)
        stream.flush()
        os.fsync(stream.fileno())
    return digest(index)


@dataclass(frozen=True)
class Graph:
    path: Path
    index: dict
    files: dict
    native: dict
    offset: int
    size: int

    @property
    def identity(self):
        return digest(encode(self.index))

    @classmethod
    def open(cls, source, spec, pins, expected, *, verify=True):
        with paths.opened(source.parent, source.name) as fd, os.fdopen(os.dup(fd), 'rb') as stream:
            size, index = header(stream, expected)
            require(index['language'] == spec.language and index['manifest'] == pins.manifest
                    and index['preset'] == pins.preset, 'library-toolkit-mismatch')
            require(index['origin'] in ('local', 'public', 'private') and isinstance(index['direct'], list)
                    and len(index['direct']) <= 1024, 'library-metadata-invalid')
            for item in index['direct']:
                capture.label(item)
            sha(index['local'])
            fields(spec.language, index['files'])
            native, files = {}, {}
            for row in index['files']:
                value = read_exact(stream, row['size'])
                require(digest(value) == row['digest'], 'library-native-bytes-changed')
                name = row['path']
                if name.startswith('native/'):
                    native[name[7:]] = value
                else:
                    files[name] = value
            if spec.language == 'typescript':
                from . import typescript_options
                typescript_options.check_packages(native)
            manifest = dependencies.capture_document(files[capture.MANIFEST])
            lock = dependencies.capture_document(files[capture.LOCK])
            capture.validate_manifest(manifest, spec.language)
            require(lock.get('manifestDigest') == digest(files[capture.MANIFEST])
                    and lock.get('language') == spec.language and lock.get('selection') == manifest['selection']
                    and all(item.startswith('app/') and item in files for item in manifest['nativeLocks']),
                    'library-declaration-drift')
            observed = captured_inputs.references(lock)
            require(observed == index['objects'] and sum(r['size'] for r in observed) <= capture.MAX_CLOSURE_BYTES,
                    'library-objects-differ-from-lock')
            offset = stream.tell()
            require(offset + sum(r['size'] for r in observed) == size, 'library-transfer-membership')
            graph = cls(source, index, files, native, offset, size)
            if verify:
                graph.copy_objects(stream)
            return graph

    @classmethod
    def cached(cls, root, spec, pins):
        slot = root / filename(pins.dependencies)
        require(slot.exists(), 'libraries missing, use lsf library restore --from PACK or --registry POLICY')
        selected = cls.open(slot, spec, pins, pins.dependencies)
        require(not pins.library_bytes or (str(selected.size), selected.index['origin']) ==
                (pins.library_bytes, pins.library_origin), 'library-transfer-plan-drift')
        return selected

    def copy_objects(self, stream, store=None):
        for row in self.index['objects']:
            raw = read_exact(stream, row['size'])
            require(digest(raw) == row['digest'], 'library-object-changed')
            if store is not None:
                # This directory is private, empty and never published. The
                # enclosing transfer supplies durability once for the pack.
                target = store.path(row['digest'])
                target.parent.mkdir(mode=0o700, exist_ok=True)
                with paths.directory(target.parent), target.open('xb') as output:
                    require(output.write(raw) == len(raw), 'library-cache-write-mismatch')
        require(not stream.read(1), 'library-transfer-trailing-bytes')

    def materialize(self, destination):
        with paths.opened(self.path.parent, self.path.name) as fd, os.fdopen(os.dup(fd), 'rb') as stream:
            stream.seek(self.offset)
            self.copy_objects(stream, Store(destination / dependencies.OBJECTS))
        try:
            checked = capture.verify_inputs(destination, self.index['language'])
            require(checked is not None and checked.lock_bytes == self.files[capture.LOCK],
                    'library-projection-unverified')
        except DependencyError as error:
            raise DevError(str(error)) from None

    def bind(self, authored, files, descriptor):
        lang = self.index['language']
        actual = {n: authored[n] for n in compact_languages.NATIVE.get(lang, ()) if n in authored}
        require(self.native == actual and self.index['local'] == local_identity(authored),
                'library inputs changed, use lsf library resolve then lsf library review')
        manifest = dependencies.capture_document(self.files[capture.MANIFEST])
        lock = dependencies.capture_document(self.files[capture.LOCK])
        binding = dependencies.validate({'applicationManifest': digest(self.files[capture.MANIFEST]),
                  'applicationLock': digest(self.files[capture.LOCK]), 'selection': manifest['selection'],
                  'executableInputs': lock['executableInputs']})
        descriptor['dependencyInputs'] = binding
        descriptor['inputRoots'].extend(['latent.project.json', capture.MANIFEST, capture.LOCK])
        if self.index['objects']:
            descriptor['inputRoots'].append(dependencies.OBJECTS)
        files.update(self.files)

    def summary(self):
        lock = dependencies.capture_document(self.files[capture.LOCK])
        packages = []
        resources = []
        for row in lock['artifacts']:
            meta = row['metadata']
            if meta.get('sdkCompilerInput') or meta.get('sdkRuntimeInput') or meta.get('rootManifest'):
                continue
            if row['role'] == 'resource':
                resources.append(row['id'])
                continue
            if str(meta.get('assetType', '')).startswith('original-'):
                continue
            label = meta.get('package') or meta.get('module') or meta.get('name') or row['id']
            packages.append({'name': label, 'version': meta.get('version') or meta.get('effectiveVersion'),
                             'id': row['id'], 'license': meta.get('license'), 'role': row['role']})
        return {'origin': self.index['origin'], 'direct': self.index['direct'], 'packages': packages,
                'resources': resources, 'executables': lock['executableInputs'], 'bytes': self.size,
                'objects': len(self.index['objects']), 'transformations': len(lock['transformations']),
                'selection': {k: v for k, v in lock['selection'].items() if k in
                              ('target', 'runtimeProfile', 'features', 'tags', 'conditions', 'targetFramework')}}


def receive(root, spec, pins, expected, chunks):
    """Verify all bytes and replay all capture invariants before publishing."""
    from .compact_project import write_tree
    name = filename(expected)
    dest = root / name
    with tempfile.TemporaryDirectory(dir=root, prefix='library-') as scratch:
        staged = Path(scratch) / name
        count = 0
        with staged.open('xb') as stream:
            for chunk in chunks:
                count += len(chunk)
                require(count <= MAX_BYTES, 'library-transfer-too-large')
                stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())
        graph = Graph.open(staged, spec, pins, expected, verify=False)
        check = Path(scratch) / 'verify'
        paths.new_directory(check)
        write_tree(check, graph.files)
        graph.materialize(check)
        if expected == pins.dependencies:
            require((str(graph.size), graph.index['origin']) == (pins.library_bytes, pins.library_origin),
                    'library-transfer-plan-drift')
        # Serialize only publication. A second cold importer can verify its
        # own stream independently without interrupting or trusting the first.
        with state.lock(root, name + '.lock', timeout=1):
            if not os.path.lexists(dest):
                paths.rename_new(staged, dest, 'library-installed-concurrently')
                return Graph(dest, graph.index, graph.files, graph.native, graph.offset, graph.size)
        return Graph.open(dest, spec, pins, expected)


def chunks(source):
    with paths.opened(source.parent, source.name) as fd:
        require(os.fstat(fd).st_size <= MAX_BYTES, 'library-transfer-too-large')
        while raw := os.read(fd, CHUNK):
            yield raw
