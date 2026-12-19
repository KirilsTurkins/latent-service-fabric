"""Resolve compact projects against a verified installation, never an ambient SDK."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
import os
from pathlib import Path
import tempfile

from . import bundle, compact_languages, compact_methods, compact_tests, paths, project, snapshot, transaction_binding
from .common import DevError, MAX_DOCUMENT, decode, digest, encode, require
from .compact_model import LEGACY, LOCK, MANIFEST, MAX_LOCK, MAX_MANIFEST, Pins, Spec


@dataclass(frozen=True)
class Template:
    pins: Pins
    recipe: dict
    files: dict[str, bytes]
    libraries: object = None

    @classmethod
    def load(cls, slot: Path, inventory: dict, spec: Spec, **origin) -> Template:
        """inventory comes from bundle.authenticate or the reviewed install record."""
        language, template = spec.language, spec.preset
        if spec.profile == 'site':
            from . import site_tools
            return site_tools.template(slot, inventory, spec, origin)
        root = slot / 'templates' / language / template
        prefix = f'templates/{language}/{template}/'
        entries = {item['path']: item for item in inventory['files']}
        require(prefix + 'template.json' in entries, 'template missing, install matching language and profile')
        selected = entries[prefix + 'template.json']
        raw = paths.read(root, 'template.json', MAX_DOCUMENT)
        require(len(raw) == selected['size'] and digest(raw) == selected['sha256'],
                'template changed, repair the verified installation')
        manifest = decode(raw)
        recipe, record, files = project.template_inputs(root, manifest, selected['sha256'])
        require(recipe['language'] == language and recipe['hostAbi'] == spec.abi
                and recipe['template']['revision'] == inventory['sourceCommit']
                and recipe['build']['inventory']['sha256'] == entries['guest-tools.json']['sha256']
                and recipe['inputRoots'] == ['app', 'tests'] and recipe['build']['workingDirectory'] == 'app',
                'template, recipe and toolkit do not match')
        for row in record['files']:
            item = entries.get(prefix + row['path'])
            if item is None and project.shared_source(row['path']):
                item = entries.get(f'templates/{language}/_sdk/' + row['sha256'][7:])
            require(item and not item['executable'] and (item['size'], item['sha256']) == (row['size'], row['sha256']),
                    'template input missing from verified toolkit inventory')
        if spec.draft:
            from .order_draft import select
            recipe = select({**recipe, 'transactionProfile': {'draftId': spec.draft}}, files)
            recipe.pop('transactionProfile')
        return cls(Pins.selected(spec, inventory, selected['sha256'], **origin), recipe, files)

    @classmethod
    def cached(cls, state: Path, spec: Spec, pins: Pins) -> Template:
        slot = state / 'bundles' / pins.bundle[7:]
        require(slot.is_dir(), f'{spec.language} {pins.version} is missing, run lsf restore')
        inventory = bundle.cached(slot)
        require(digest(encode(inventory)) == pins.manifest and inventory['archive']['sha256'] == pins.bundle,
                'toolkit changed, restore the pinned selection')
        result = cls.load(slot, inventory, spec, release=pins.release, selection=pins.selection,
                          runtime=pins.runtime, dependencies=pins.dependencies,
                          library_bytes=pins.library_bytes, library_origin=pins.library_origin)
        require(result.pins == pins, 'toolkit does not match lsf.lock, review the project update')
        return result.with_libraries(state, spec)

    def with_libraries(self, state, spec):
        if not self.pins.dependencies:
            return self
        from .compact_graph import Graph
        return Template(self.pins, self.recipe, self.files, Graph.cached(state, spec, self.pins))

    def scaffold(self, spec: Spec) -> dict[str, bytes]:
        require((spec.language, spec.template, spec.abi) == (self.pins.language, self.pins.template, self.pins.abi),
                'template does not match the requested project')
        cases = compact_tests.render(self.files)
        if spec.template == 'counter':
            from . import compact_counter
            sources = compact_counter.starter(spec, self.files)
        elif spec.methods:
            from .compact_bindings import blank
            surface = compact_methods.declared(spec.package, spec.methods)
            sources = blank(spec, self.files, surface)
            cases = b''.join(compact_tests.example(method) for method in surface.methods)
        else:
            sources = compact_languages.starter(spec, self.files)
        return {MANIFEST: spec.render(), LOCK: self.pins.render(), spec.tests: cases,
                '.gitattributes': b'* text=auto eol=lf\n*.wasm binary\n*.jar binary\n',
                **sources}


def manifest(root: Path) -> tuple[Spec, Pins]:
    require(not any(os.path.lexists(root / item) for item in LEGACY), 'both compact and legacy projects present')
    spec = Spec.load(paths.read(root, MANIFEST, MAX_MANIFEST))
    require((root / LOCK).is_file(), 'lsf.lock missing, restore the committed file or explicitly select a toolkit')
    return spec, Pins.load(paths.read(root, LOCK, MAX_LOCK), spec)


def native_roots(root, spec, private=None):
    roots = [p for p in compact_languages.NATIVE.get(spec.language, ()) if os.path.lexists(root / p)]
    if spec.language == 'dotnet':
        for name in ('Directory.Build.props', 'Directory.Build.targets', 'Directory.Packages.props'):
            require(not os.path.lexists(root / name), f'{name}: isolate this capsule from local MSBuild hooks')
    if spec.language != 'typescript' or not os.path.lexists(root / 'tsconfig.json'):
        return roots
    # The optional editor link contains an absolute path. Only an unchanged
    # link installed for this checkout is presentation, never a build input.
    if private is not None:
        from . import compact_store, state
        home = compact_store.project_home(private, root)
        if (home / 'editor.json').is_file():
            link = state.load(home, 'editor.json').get('link')
            if link and link.get('name') == 'tsconfig.json':
                raw = paths.read(root, 'tsconfig.json', 65536)
                require(link.get('digest') == digest(raw),
                        'tsconfig.json: edited editor link, restore it before lsf editor clean')
                return roots
    return [*roots, 'tsconfig.json']


def observe(root: Path, spec: Spec, pins: Pins, private=None) -> tuple[dict, dict[str, bytes]]:
    inputs = [MANIFEST, LOCK, spec.tests, spec.source]
    if os.path.lexists(root / 'tests/data'):
        inputs.append('tests/data')
    if spec.api:
        inputs.append(spec.api)
    if spec.state_schema:
        inputs.append(spec.state_schema)
    inputs.extend(sorted({entry.source for entry in spec.resources}))
    if pins.dependencies and os.path.lexists(root / 'libraries'):
        inputs.append('libraries')
    inputs.extend(native_roots(root, spec, private))
    try:
        record, authored = snapshot.observe(root, inputs, editor_noise=True)
    except FileNotFoundError as exc:
        # Report only a declared relative path. Avoid exposing a host path or
        # a private compiler directory if a snapshot changed during capture.
        missing = Path(exc.filename) if exc.filename else None
        for name in inputs:
            path = paths.filesystem_path(root / name)
            if path == missing or missing in path.parents:
                raise DevError(f'{name}: missing project input, restore the file or update lsf.toml') from None
        raise DevError('project inputs changed while reading, inspect again') from None
    require(Spec.load(authored[MANIFEST]) == spec and Pins.load(authored[LOCK], spec) == pins,
            'project changed during selection, inspect again')
    require(manifest(root) == (spec, pins), 'project changed while reading files')
    return record, authored


def write_tree(root: Path, files: dict[str, bytes]) -> None:
    seen = set()
    for name in sorted(files):
        key = paths.alias(paths.relative(name))
        require(key not in seen and not paths.excluded(name), 'duplicate or reserved project file')
        seen.add(key)
        current = root
        for part in name.split('/')[:-1]:
            current /= part
            if not current.exists():
                paths.new_directory(current)
        paths.write_new(root / name, files[name])


def create(destination: Path, files: dict[str, bytes]) -> None:
    """Expose the complete starter in one non-replacing rename."""
    destination = paths.absolute(destination.absolute())
    require(not os.path.lexists(destination), 'destination exists, use lsf init or choose a new directory')
    paths.relative(destination.name)
    from . import author_tree
    with paths.directory(destination.parent):
        require(not any(paths.alias(entry.name) == paths.alias(destination.name)
                        for entry in destination.parent.iterdir()),
                'destination has a spelling or case conflict, choose a new directory')
        if MANIFEST in files:
            author_tree.boundary(destination)
        author_tree.visible(destination, files)
    with paths.directory(destination.parent), tempfile.TemporaryDirectory(
            dir=destination.parent, prefix='.lsf-new-') as scratch:
        staging = Path(scratch) / 'project'
        paths.new_directory(staging)
        write_tree(staging, files)
        paths.publish_directory(staging, destination, 'destination created concurrently')


def snapshot_of(files: dict) -> dict:
    entries = [{'path': name, 'size': len(raw), 'sha256': digest(raw)} for name, raw in sorted(files.items())]
    record = {'schemaVersion': 'latent.dev.snapshot.v1', 'files': entries, 'bytes': sum(r['size'] for r in entries)}
    record['identity'] = digest(encode(record))
    snapshot.validate(record)
    return record


@dataclass(frozen=True)
class View:
    spec: Spec
    pins: Pins
    descriptor: dict
    files: dict[str, bytes]
    cases: list
    authored: str
    surface: compact_methods.Surface | None = None
    locations: dict = field(default_factory=dict)
    libraries: object = None
    access: object = None
    origins: dict = field(default_factory=dict)
    entries: tuple = ()
    originals: dict = field(default_factory=dict, repr=False, compare=False)
    nullable: str = 'enable'

    @property
    def recipe(self) -> str:
        if self.spec.profile == 'site':
            from . import site_tools
            return digest(encode(site_tools.validate(self.descriptor)))
        return project.trust_identity(self.descriptor)

    @property
    def identity(self) -> str:
        if self.spec.profile == 'site':
            require(not self.files, 'a static site cannot carry guest compiler inputs')
            return digest(encode({'site': self.authored, 'tools': self.pins.manifest, 'profile': self.recipe}))
        return digest(encode({'source': self.authored, 'recipe': self.recipe,
                              'toolkit': self.pins.manifest, 'inputs': snapshot_of(self.files)['identity']}))

    def materialize(self, destination: Path) -> None:
        snapshot.materialize(destination, snapshot_of(self.files), self.files)
        paths.write_new(destination / 'latent.project.json', encode(self.descriptor))
        if self.libraries:
            self.libraries.materialize(destination)
        require(project.load(destination)[0] == self.descriptor, 'project changed during preparation')

    def export(self, destination: Path):
        """Publish the complete, replayable compiler projection or no directory at all."""
        path = paths.absolute(destination.absolute())
        paths.relative(path.name)
        require(not os.path.lexists(path), 'choose an empty export destination')
        with paths.directory(path.parent), tempfile.TemporaryDirectory(dir=path.parent) as scratch:
            staging = Path(scratch) / 'project'
            self.materialize(staging)
            paths.publish_directory(staging, path, 'export destination created concurrently')

    @contextmanager
    def private(self, state: Path):
        """Short-lived compiler inputs. A permanent project never contains a second SDK."""
        from . import compact_scratch
        with compact_scratch.private(state, self) as destination:
            self.materialize(destination)
            if os.environ.get('LSF_TIMINGS') == '1':
                # Count the actual validated snapshot and captured object set.
                # Report logical temporary bytes, never host paths or contents.
                import sys
                prepared = ((destination / 'snapshot.json').stat().st_size +
                            len(encode(self.descriptor)) + sum(map(len, self.files.values())))
                if self.libraries:
                    prepared += sum(row['size'] for row in self.libraries.index['objects'])
                print('lsf.snapshot', prepared, file=sys.stderr, flush=True)
            yield destination


def expand(spec: Spec, template: Template, authored: dict[str, bytes]) -> View:
    require(spec == Spec.load(authored[MANIFEST]) and template.pins == Pins.load(authored[LOCK], spec),
            'project or SDK changed, review before building')
    descriptor = deepcopy(template.recipe)
    files = template.files.copy()
    descriptor.update(name=spec.name, tenant=spec.tenant, service=spec.service)
    owner = decode(files['app/capsule-project.json'])
    owner.update(name=spec.name, version=spec.version, tenant=spec.tenant, service=spec.service)
    owner['limits'].update(spec.limits)
    surface = compact_methods.apply(spec, files, authored, owner)
    from . import compact_requirements as requirements
    requirements.resources(spec, authored, files, descriptor)
    requirements.world(spec, files, owner)
    files['app/capsule-project.json'] = encode(owner)
    inputs = authored
    if template.pins.dependencies:
        require(template.libraries and template.libraries.identity == template.pins.dependencies,
                'restore the exact library selection before building')
        native = compact_languages.NATIVE.get(spec.language, ())
        inputs = {k: v for k, v in authored.items() if k not in native}
        inputs.update(compact_languages.native_files(spec, files))
    if spec.template == 'counter':
        from . import compact_counter
        compact_counter.project(spec, files, inputs, descriptor, owner)
    else:
        compact_languages.project_sources(spec, files, inputs, surface)
    if spec.language == 'go':
        from . import compact_go
        compact_go.local_imports(spec, files, authored)
    nullable = 'enable'
    if spec.language == 'dotnet':
        from . import compact_dotnet
        nullable = compact_dotnet.apply(spec, files, authored)
    if spec.language == 'typescript' and 'tsconfig.json' in authored:
        from . import typescript_options
        checks = typescript_options.selected(authored['tsconfig.json'], spec.source)
        if checks:
            files['app/' + typescript_options.FILE] = encode(checks)
    if spec.access:
        requirements.adapters(spec, files)
    if template.libraries:
        template.libraries.bind(authored, files, descriptor)
    if spec.profile == 'transaction':
        key = 'app/transaction-binding.json'
        binding = decode(files[key])
        binding.update(capsule=spec.service, deployment=spec.name, binding=spec.name)
        files[key] = encode(binding)
        transaction_binding.validate(files[key], capsule=spec.service, deployment=spec.name, binding=spec.name)
        if spec.template == 'order-draft':
            marker = decode(files['app/order-draft-source.json'])
            marker['sourceDigest'] = digest(files['app/' + marker['source']])
            files['app/order-draft-source.json'] = encode(marker)
    cases = compact_tests.expand(spec, files, authored[spec.tests], surface, authored)
    inputs = {k: v for k, v in authored.items() if k != '.gitattributes'}
    from .compact_model import parse
    authored_keys = parse(authored[MANIFEST], MANIFEST)
    defaults = ('source', 'template', 'tenant', 'version', 'tests', 'api')
    origins = {k: MANIFEST if k in authored_keys else 'locked preset' for k in defaults}
    if spec.methods:
        origins['api'] = MANIFEST + ' methods'
    if 'tenant' not in authored_keys and spec.package:
        origins['tenant'] = 'application package'
    origins.update({'language': MANIFEST, 'service': 'application identity',
                    'recipe': LOCK, 'backend': 'private installation'})
    default_limits = decode(template.files['app/capsule-project.json'])['limits']
    for k in owner['limits']:
        origins['limits.' + k] = (MANIFEST if k in authored_keys.get('limits', {}) else
            'access profile' if spec.access and owner['limits'][k] != default_limits.get(k) else 'locked preset')
    return View(spec, template.pins, project.validate(descriptor), files, cases, snapshot_of(inputs)['identity'], surface,
                compact_tests.locations(authored[spec.tests]), template.libraries, origins=origins, nullable=nullable,
                entries=tuple(sorted(k for k in authored if k.startswith(spec.source + '/'))),
                originals={k: v for k, v in authored.items() if k.startswith(spec.source + '/')})


def resolve(root: Path, state: Path) -> View:
    spec, pins = manifest(root)
    kit = Template.cached(state, spec, pins)
    record, authored = observe(root, spec, pins, state)
    result = expand(spec, kit, authored)
    require(record['identity'] == result.authored, 'source changed during selection')
    if spec.access:
        from . import compact_access
        result = compact_access.selected(root, state, result)
    if spec.template in ('transactional-aggregate', 'order-draft'):
        from . import compact_effects
        return compact_effects.selected(root, state, result)
    return result


def author_diagnostics(view, directory, values):
    from . import author_locations
    return author_locations.translate(view, directory, values)
