"""Compose native declarations with private WebAssembly build inputs."""
from __future__ import annotations

import json
from pathlib import Path
import re
import tomllib

from tools import application_dependencies as capture
from tools.application_dependency_store import Store

from . import compact_graph as graph, compact_languages, dependencies, paths
from .common import digest, encode, require

HERE = b'../../libraries/'
LOCAL = b'libraries/'
RUST_MARKER = b'# LSF private target inputs\n'


def app_path(value):
    name = paths.relative(value)
    require(name.startswith('libraries/') and not paths.excluded(name), 'use-a-relative-path-under-libraries')
    return name


def locations(raw, lang, *, public):
    """Relocate just path tokens in Cargo, npm and Go declarations."""
    prefix, result = (HERE, LOCAL) if public else (LOCAL, HERE)
    if lang == 'typescript':
        return raw.replace(b'file:' + prefix, b'file:' + result).replace(b'"' + prefix, b'"' + result)
    if lang == 'rust':
        return re.sub(rb'''(\bpath\s*=\s*["'])(?:\./)?''' + re.escape(prefix), rb'\1' + result, raw)
    if lang == 'go':
        return raw.replace(b'=> ' + (b'' if public else b'./') + prefix,
                           b'=> ' + (b'./' if public else b'') + result)
    return raw


def cs_refs(raw):
    scrubbed = re.sub(rb'<!--.*?-->', lambda m: b' ' * len(m[0]), raw, flags=re.S)
    matches = list(re.finditer(rb'<PackageReference\s+[^<>]+?/>', scrubbed))
    require(b'<!' not in scrubbed and len(matches) == len(re.findall(rb'<PackageReference\b', scrubbed)),
            'use-exact-unconditional-package-references')
    return matches


def edit_csproj(raw, action, name, version):
    """Preserve comments, other XML, formatting and project-specific settings."""
    require(re.fullmatch(r'[A-Za-z0-9._-]+', name) and
            (action == 'remove' or re.fullmatch(r'[A-Za-z0-9.+-]+', version or '')),
            'invalid-nuget-name-or-version')
    element = f'<PackageReference Include="{name}" Version="[{version}]" />'.encode()
    existing = [m for m in cs_refs(raw)
                if re.search(rb'\bInclude\s*=\s*"' + re.escape(name.encode()) + b'"', m[0], re.I)]
    if action == 'add':
        require(not existing and raw.count(b'</Project>') == 1, 'nuget-project-or-name-conflict')
        return raw.replace(b'</Project>', b'  <ItemGroup>\n    ' + element + b'\n  </ItemGroup>\n</Project>')
    require(len(existing) == 1, 'nuget-require-one-matching-declaration')
    row = existing[0]
    if action == 'update':
        element, replacements = re.subn(rb'\bVersion\s*=\s*"[^"]+"', f'Version="[{version}]"'.encode(), row[0])
        require(replacements == 1, 'nuget-requires-one-exact-version')
    return raw[:row.start()] + (element if action == 'update' else b'') + raw[row.end():]


def prepare(language, base, native, previous):
    """Compose the private native view without trusting a checkout's SDK."""
    result = {}
    if language == 'rust':
        manifest = native['Cargo.toml']
        doc = tomllib.loads(manifest.decode())
        require(not doc.get('workspace') and not set(doc) & {'patch', 'replace', 'lib', 'profile', 'target'}
                and not doc['package'].get('build') and RUST_MARKER not in manifest, 'cargo-reserved-build-selection')
        for section in ('dependencies', 'dev-dependencies', 'build-dependencies'):
            for value in doc.get(section, {}).values():
                if isinstance(value, dict) and 'path' in value:
                    app_path(value['path'].removeprefix('./'))
        require(doc['package']['name'] == tomllib.loads(base['app/Cargo.toml'].decode())['package']['name'],
                'cargo-and-project-name-differ')
        result['Cargo.toml'] = (locations(manifest, language, public=False).rstrip() + b'\n\n' + RUST_MARKER +
                                b'[lib]' + base['app/Cargo.toml'].split(b'[lib]', 1)[1])
        if 'app/Cargo.lock' in previous:
            result['Cargo.lock'] = previous['app/Cargo.lock']
    elif language == 'go':
        from . import compact_go
        raw = native['go.mod']
        compact_go.module(raw)
        for target in re.findall(rb'=>\s+(\S+)', raw):
            if target.startswith((b'.', b'/')):
                app_path(target.decode().removeprefix('./'))
        mod = re.sub(rb'^module\s+[^\r\n ]+', b'module wit_component', raw, count=1)
        if b'go.bytecodealliance.org/pkg ' not in mod:
            mod += b'\nrequire go.bytecodealliance.org/pkg v0.4.1\n'
        result['go.mod'] = locations(mod, language, public=False)
        sums = native.get('go.sum', b'').splitlines() + base['app/go.sum'].splitlines()
        result['go.sum'] = b'\n'.join(sorted(set(sums))) + b'\n'
    elif language == 'dotnet':
        from . import compact_dotnet
        draft = native['Capsule.csproj']
        compact_dotnet.settings(draft, packages=True)
        rows = [r[0] for r in cs_refs(draft)]
        require(all(re.fullmatch(rb'<PackageReference Include="[A-Za-z0-9._-]+" Version="\[?[A-Za-z0-9.+-]+\]?"\s*/>',
                                 row) for row in rows), 'invalid-compact-package-reference')
        if rows:
            result['Capsule.csproj'] = base['app/Capsule.csproj'].replace(
                b'</Project>', b'<ItemGroup>' + b'\n'.join(rows) + b'</ItemGroup></Project>')
        if 'packages.lock.json' in native:
            result['packages.lock.json'] = native['packages.lock.json']
    elif language == 'typescript':
        if 'package.json' in native:
            from . import typescript_options
            typescript_options.check_packages(native)
            doc = json.loads(native['package.json'])
            for section in ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies'):
                for value in doc.get(section, {}).values():
                    if value.startswith('file:'):
                        app_path(value[5:])
            result.update({k: locations(v, language, public=False) for k, v in native.items()})
    elif language == 'java':
        if 'app/java-dependencies.json' in previous:
            result['java-dependencies.json'] = previous['app/java-dependencies.json']
    return {'app/' + k: v for k, v in result.items()}


def public_cargo_lock(raw, spec):
    """Keep transitive packages reachable from the host crate only."""
    chunks = raw.split(b'[[package]]')
    parsed = [tomllib.loads(b.decode()) for b in chunks[1:]]
    roots = [r for r in parsed if 'source' not in r and r['name'] == spec.name and r['version'] == spec.version]
    require(len(roots) == 1, 'cargo-host-lock-ambiguous')
    root = roots[0]
    needed, queue = {id(root)}, [name for name in root.get('dependencies', [])
                                if name.split(' ')[0] not in ('latent-guest', 'wit-bindgen')]
    while queue:
        key = queue.pop().split(' ')
        for row in parsed:
            if row['name'] != key[0] or (len(key) > 1 and key[1] != row['version']) or id(row) in needed:
                continue
            needed.add(id(row))
            queue.extend(row.get('dependencies', []))
    result = [chunks[0]]
    for row, chunk in zip(parsed, chunks[1:]):
        if id(row) not in needed:
            continue
        if row is root:
            chunk = re.sub(rb'(?m)^ "(?:wit-bindgen|latent-guest)(?: [^"]+)?",\r?\n', b'', chunk)
            chunk = chunk.replace(b'dependencies = [\n]\n', b'')
        result.append(chunk)
    return b'[[package]]'.join(result).rstrip() + b'\n'


def publish(spec, native, selected, request):
    lang = spec.language
    raw = lambda name: selected['app/' + name]
    if lang == 'rust':
        full = raw('Cargo.toml')
        require(full.count(RUST_MARKER) == 1, 'cargo-edited-private-target')
        before, after = full.split(RUST_MARKER)
        after = re.sub(rb'(?ms)^\[(?:lib|target\..+?|workspace\..+?|profile\..+?)\]\n.*?(?=^\[|\Z)', b'', after)
        authored = (before.rstrip() + b'\n\n' + after.strip()).rstrip() + b'\n'
        authored = locations(authored, lang, public=True)
        return {'Cargo.toml': authored, 'Cargo.lock': public_cargo_lock(raw('Cargo.lock'), spec)}
    if lang == 'go':
        module = re.search(rb'(?m)^module\s+(\S+)', native['go.mod'])[1]
        mod = re.sub(rb'(?m)^module\s+\S+', b'module ' + module, raw('go.mod'), count=1)
        if b'go.bytecodealliance.org/pkg ' not in native['go.mod']:
            mod = re.sub(rb'(?m)^\s*(?:require )?go\.bytecodealliance\.org/pkg v0\.4\.1(?: // indirect)?\s*$', b'\n', mod)
            mod = re.sub(rb'(?ms)^require \(\s*\)\s*$', b'\n', mod)
            mod = re.sub(rb'(?m)^require \(\s*([^\r\n/][^\r\n]+)\s*\)$', rb'require \1', mod)
        sums = [r for r in raw('go.sum').splitlines() if not r.startswith(b'go.bytecodealliance.org/pkg ')
                or b'go.bytecodealliance.org/pkg ' in mod]
        return {'go.mod': locations(mod, lang, public=True).rstrip() + b'\n',
                'go.sum': b'\n'.join(sums) + (b'\n' if sums else b'')}
    if lang == 'typescript':
        return {k: locations(raw(k), lang, public=True) for k in compact_languages.NATIVE[lang]}
    if lang == 'dotnet':
        result = {**native, 'packages.lock.json': raw('packages.lock.json')}
        if request['action'] != 'resolve':
            result['Capsule.csproj'] = edit_csproj(native['Capsule.csproj'], request['action'],
                                                  request['name'], request['version'])
        return result
    return {}


def freeze(project, language, work):
    """Drop fetch-stage paths. The original byte/transform graph stays authoritative."""
    checked = capture.verify_inputs(project, language)
    require(checked is not None, 'missing-language-capture')
    files = {name: paths.read(project, name, capture.MAX_LOCK) for name in sorted(graph.names(language))
             if (project / name).is_file()}
    objects = Store(project / dependencies.OBJECTS, create=False)
    manifest = dependencies.capture_document(files[capture.MANIFEST])
    lock = dependencies.capture_document(files[capture.LOCK])
    for row in manifest['artifacts']:
        source = row['source']
        if set(source) == {'path'} and Path(source['path']).is_absolute():
            source['path'] = 'captured/' + digest(row['id'].encode())[7:]
    def redact(value):
        return json.loads(encode(value).replace(str(work).encode() + b'/', b'lsf-input/'))
    manifest = redact(manifest)
    lock = redact(lock)
    files[capture.MANIFEST] = encode(manifest)
    lock['manifestDigest'] = digest(files[capture.MANIFEST])
    for row in lock['nativeLocks']:
        name = row['path']
        if name.endswith('-resolved.lock.json') and str(work).encode() in files[name]:
            files[name] = encode(redact(dependencies.capture_document(files[name])))
            row.update(objects.put(files[name]))
    files[capture.LOCK] = encode(lock)
    require(not any(str(work).encode() in value for value in files.values()), 'native-lock-nonportable')
    return files, objects
