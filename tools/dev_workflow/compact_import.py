"""Read beta captures and assets without re-resolving or executing a project."""
from __future__ import annotations

from dataclasses import replace
import json
import os
import re
import stat
import tomllib

from tools import application_dependencies as capture, guest_resources
from tools.application_dependency_store import DependencyError
from . import (captured_inputs, compact_graph as graph, compact_languages, compact_requirements,
               dependencies, library_native, paths, project, resource_inputs, snapshot)
from .common import DevError, MAX_DOCUMENT, decode, digest, require


def descriptor(directory):
    raw = project.validate(decode(paths.read(directory, 'latent.project.json', MAX_DOCUMENT)))
    basic = {k: v for k, v in raw.items() if k not in ('resourceInputs', 'dependencyInputs')}
    basic['inputRoots'] = ['app', 'tests']
    derived = resource_inputs.bind(directory, dependencies.bind(directory, basic))
    require(raw == basic or raw == derived,
            'latent.project.json: reconcile the selected input roots and review their trust bindings')
    return basic, project.validate(derived)


def inventory(directory):
    """Include excluded and untracked paths. Only the root Git metadata stays out."""
    pending, files, aliases = [''], set(), set()
    while pending:
        parent = pending.pop()
        child = directory / parent
        with paths.directory(child), os.scandir(paths.filesystem_path(child)) as entries:
            for entry in entries:
                if not parent and entry.name == '.git':
                    continue
                path = paths.relative((parent + '/' if parent else '') + entry.name)
                key = paths.alias(path)
                require(len(aliases) < 65536 and key not in aliases and not paths.excluded(path),
                        f'{path}: duplicate, excluded or excessive input, separate it from the project')
                aliases.add(key)
                # Windows DirEntry.stat omits the hard-link count.
                info = os.stat(entry.path, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                else:
                    paths.regular(info)
                    files.add(path)
    return files


def notes(directory, found):
    """Keep author and third-party notices outside compiler inputs."""
    retained = {}
    for name in sorted(found):
        if not (re.fullmatch(r'(?:README|NOTICE|LICENSE|COPYING|CHANGELOG|THIRD_PARTY_NOTICES)(?:\.(?:md|txt))?', name)
                or re.fullmatch(r'LICENSES/[a-zA-Z0-9._+-]+\.(?:md|txt)', name)):
            continue
        require(len(retained) < 128, 'review the large documentation tree separately')
        raw = paths.read(directory, name, 1048576)
        require(b'\0' not in raw and sum(map(len, retained.values())) + len(raw) <= 8388608,
                f'{name}: review binary or oversized documentation first')
        retained[name] = raw
    return retained


def assets(directory, spec, derived, previous):
    if 'resourceInputs' not in derived:
        return spec, {}, {}, []
    resource_inputs.verify(directory, derived)
    raw = paths.read(directory, guest_resources.MANIFEST, guest_resources.MAX_DOCUMENT)
    require(digest(raw) == derived['resourceInputs']['manifestDigest'], 'resource selection changed')
    declarations = guest_resources.declarations({guest_resources.MANIFEST: raw})
    sources, authored, rows = {guest_resources.MANIFEST: raw}, {}, []
    for row in declarations:
        source = paths.relative(row['source'])
        require(source not in previous and source.startswith(('app/assets/', 'app/content/', 'assets/', 'public/')),
                f'{source}: move public resources into a separate assets directory first')
        target = source.removeprefix('app/')
        value = paths.read(directory, source, guest_resources.MAX_FILE)
        require(target not in authored or sources.get(source) == value, f'{source}: conflicting asset name')
        sources[source] = authored[target] = value
        rows.append(compact_requirements.Resource(row['path'], target, row['mediaType']))
    require(rows, 'capsule-resources.json: review the empty resource set')
    return replace(spec, resources=tuple(rows)), sources, authored, rows


def public_inputs(spec, base, selected, manifest):
    """Only import native layouts the installed adapter can reconstruct."""
    lang = spec.language
    base = base.copy()
    native = compact_languages.native_files(spec, base)
    compact_languages.native_view(spec, base, native)
    direct = set()
    source = selected.copy()
    if lang == 'rust':
        raw = selected['app/Cargo.toml']
        require(raw.count(b'[lib]') == 1, 'app/Cargo.toml: identify the native library target')
        if library_native.RUST_MARKER not in raw:
            source['app/Cargo.toml'] = raw.replace(b'[lib]', library_native.RUST_MARKER + b'[lib]')
    if lang == 'dotnet':
        draft = native['Capsule.csproj']
        original = {m[0] for m in library_native.cs_refs(base['app/Capsule.csproj'])}
        for match in library_native.cs_refs(selected['app/Capsule.csproj']):
            if match[0] in original:
                continue
            row = re.fullmatch(rb'<PackageReference Include="([A-Za-z0-9._-]+)" Version="\[?([A-Za-z0-9.+-]+)\]?"\s*/>',
                               match[0])
            require(row, 'app/Capsule.csproj: review the package reference')
            name = row[1].decode()
            direct.add(name)
            draft = library_native.edit_csproj(draft, 'add', name, row[2].decode())
        native['Capsule.csproj'] = draft
    public = library_native.publish(spec, native, source, {'action': 'resolve'})
    private = library_native.prepare(lang, base, public, source)
    if lang in ('rust', 'dotnet'):
        key = 'app/Cargo.toml' if lang == 'rust' else 'app/Capsule.csproj'
        # Cargo can move author sections when adding a dependency. The
        # original private file is retained byte for byte inside the pack.
        def compare(value):
            if lang == 'rust':
                return json.dumps(tomllib.loads(value.decode()), sort_keys=True)
            return value.rstrip()
        require(key in private and compare(source[key]) == compare(private[key]),
                f'{key}: custom build configuration, keep the original and review the SDK target')
    if lang == 'rust':
        doc = tomllib.loads(public['Cargo.toml'].decode())
        for field in ('dependencies', 'dev-dependencies', 'build-dependencies'):
            direct.update(doc.get(field, {}))
    if lang == 'typescript':
        doc = json.loads(public['package.json'])
        for field in ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies'):
            direct.update(doc.get(field, {}))
    if lang == 'go':
        direct.update(re.findall(r'(?m)^[ \t]*(?:require\s+)?([^\s]+)\s+v[^\s]+[ \t]*$', public['go.mod'].decode()))
    if lang in ('c', 'java'):
        direct.update(row['id'] for row in manifest['artifacts'] if row['role'] == 'application')
    require(len(direct) <= 1024, 'review the large native dependency selection')
    for item in direct:
        capture.label(item)
    return public, sorted(direct)


def captured(directory, spec, kit, derived, found, publish):
    """Derive a transfer identity in memory. Persist it only on an explicit apply."""
    if 'dependencyInputs' not in derived:
        return kit, set(), {}, 0
    require(spec.profile == 'standard', 'review transaction dependencies with the existing toolchain')
    try:
        checked = capture.verify_inputs(directory, spec.language)
        require(checked is not None, 'latent.dependencies.json: capture disappeared')
        selected = {name: paths.read(directory, name, capture.MAX_LOCK)
                    for name in sorted(graph.names(spec.language) & found)}
        require(set(checked.manifest['nativeLocks']) <= selected.keys(), 'review the custom native lock paths')
        require(selected[capture.MANIFEST] == checked.manifest_bytes and selected[capture.LOCK] == checked.lock_bytes
                and derived['dependencyInputs']['applicationManifest'] == digest(checked.manifest_bytes)
                and derived['dependencyInputs']['applicationLock'] == digest(checked.lock_bytes),
                'latent.dependencies.lock.json: project changed during verification')
        for row in checked.lock['nativeLocks']:
            require(digest(selected[row['path']]) == row['digest'], f'{row["path"]}: native lock changed')
        for item in checked.manifest['artifacts']:
            path = item['source'].get('path', '')
            require(not re.match(r'^([\\/]|[A-Za-z]:)', path),
                    'latent.dependencies.json: replace machine-local absolute fetch paths before importing')
        public, direct = public_inputs(spec, kit.files, selected, checked.manifest)
        local = snapshot.observe(directory, ['libraries'])[1] if (directory / 'libraries').exists() else {}
        inputs = {r['digest'] for a in checked.lock['artifacts'] for r in a['files']}
        for name, value in local.items():
            require(digest(value) in inputs, f'{name}: local source differs from the capture, review its contents')
        # A previous fetch says nothing about permission to share a capture.
        origin = 'local' if local else 'private'
        index, texts, rows = graph.layout(spec, kit.pins, public, selected, local, direct=direct, origin=origin)
        offset = len(graph.MAGIC) + 4 + len(index) + sum(map(len, texts.values()))
        size = offset + sum(row['size'] for row in rows)
        require(size <= graph.MAX_BYTES, 'library-transfer-too-large')
        pins = replace(kit.pins, dependencies=digest(index), library_bytes=str(size), library_origin=origin)
        archive = graph.Graph(directory, decode(index, graph.INDEX_MAX, maximum_items=500000), selected, public,
                              offset, size)
        objects = {captured_inputs.object_path(r['digest']) for r in rows}
        require(objects <= found, 'dependency-inputs: missing captured bytes')
        if publish is not None:
            archive = graph.receive(publish, spec, pins, pins.dependencies,
                                    graph.serialize(index, texts, rows, checked.store))
        names = selected.keys() | objects | local.keys()
        total = sum(row['size'] for row in rows) + sum(map(len, local.values()))
        total += len(selected[capture.MANIFEST]) + len(selected[capture.LOCK])
        return replace(kit, pins=pins, libraries=archive), names, {**public, **local}, total
    except (DependencyError, KeyError, ValueError, UnicodeError, IndexError, TypeError) as error:
        raise DevError('latent.dependencies.json: incompatible capture or native declarations, '
                       f'keep the existing project ({type(error).__name__})') from None
