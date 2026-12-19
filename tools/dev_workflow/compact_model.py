"""Portable user intent and release pins. Reading either never runs a project."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import tomllib

from . import paths, project
from .common import DevError, HOST_ABI, TRANSACTION_HOST_ABI, digest, encode, require, sha

MANIFEST = 'lsf.toml'
LOCK = 'lsf.lock'
CASES = 'tests/cases.toml'
LEGACY = ('latent.project.json', 'capsule-project.json')
STANDARD = ('greeting', 'word-count', 'shipping')
TRANSACTIONS = ('transactional-aggregate', 'order-draft', 'counter')
LIMITS = ('cpuFuel', 'memoryBytes', 'wallTimeLimitMillis', 'childCalls', 'outboundRequests',
          'stateReadBytes', 'stateWriteBytes', 'blobReadBytes', 'blobWriteBytes', 'logBytes', 'effectCount')
MAX_MANIFEST = 64 * 1024
MAX_LOCK = 8192
MAX_STARTER_LOCK = 2048


def quoted(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace('\x7f', '\\u007f')


def parse(raw: bytes, name: str, maximum=MAX_MANIFEST) -> dict:
    require(0 < len(raw) <= maximum, f'{name}: file is empty or too large')
    try:
        # Limit the input above and the decoded table and array depth below.
        document = tomllib.loads(raw.decode('utf-8'))
    except (UnicodeError, RecursionError, tomllib.TOMLDecodeError, ValueError) as error:
        location = re.search(r'\(at line \d+, column \d+\)', str(error))
        raise DevError(f'{name}: invalid TOML' + (' ' + location[0] if location else '')) from None
    pending = [(document, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 12 and count <= 4096, f'{name}: document is too complex')
        if isinstance(item, dict):
            pending.extend((v, depth + 1) for v in item.values())
        elif isinstance(item, list):
            pending.extend((v, depth + 1) for v in item)
        else:
            require(type(item) in (str, int, bool), f'{name}: expected text, integer or boolean')
    return document


def fields(doc, wanted, optional=(), *, name=MANIFEST):
    require(type(doc) is dict, f'{name}: expected a table')
    missing = set(wanted) - doc.keys()
    if missing:
        raise DevError(f'{name}: missing {min(missing)}')
    unknown = doc.keys() - set(wanted) - set(optional)
    if unknown:
        field = min(unknown)
        safe = field if re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{0,40}', field) else '(invalid key)'
        raise DevError(f'{name}: unknown field {safe}')


def label(value, field='name'):
    require(isinstance(value, str) and len(value) <= 48
            and re.fullmatch('[a-z][a-z0-9]*(?:-[a-z0-9]+)*', value),
            f'{MANIFEST}: {field} needs a lowercase name, using letters, digits and single hyphens')
    return paths.relative(value)


def discover(start: Path) -> Path:
    """Stop at a repository boundary, including Git worktrees and submodules."""
    here = paths.absolute(start.absolute())
    with paths.directory(here):
        for depth, candidate in enumerate((here, *here.parents)):
            require(depth <= 64, 'project search too deep, select the project explicitly')
            legacy = any(os.path.lexists(candidate / item) for item in LEGACY)
            if os.path.lexists(candidate / MANIFEST):
                require(not legacy, 'conflicting compact and legacy descriptors, select a single project')
                if not os.path.lexists(candidate / '.git'):
                    for number, parent in enumerate(candidate.parents):
                        require(number < 64, 'project search too deep')
                        if os.path.lexists(parent / MANIFEST):
                            data = paths.read(parent, MANIFEST, MAX_MANIFEST)
                            require('workspace' not in parse(data, MANIFEST), 'nested project inside a workspace')
                            break
                        if os.path.lexists(parent / '.git'):
                            break
                return candidate
            require(not legacy, 'beta project found, use lsf migrate to create a separate compact copy')
            if os.path.lexists(candidate / '.git') or os.path.lexists(candidate / LOCK):
                break
    raise DevError('no lsf.toml here, open a project or run lsf new')


@dataclass(frozen=True)
class Spec:
    name: str
    language: str
    template: str = 'greeting'
    tenant: str = 'examples'
    version: str = '1.0.0'
    source: str = 'src'
    api: str | None = None
    limits: tuple[tuple[str, int], ...] = ()
    package: str | None = None
    methods: tuple[str, ...] = ()
    state_schema: str | None = None
    tests: str = CASES
    draft: str | None = None
    resources: tuple = ()
    access: tuple = ()

    @classmethod
    def load(cls, raw: bytes) -> Spec:
        doc = parse(raw, MANIFEST)
        try:
            return cls.resolve(doc)
        except DevError as exc:
            # Show only a key and source position, never a line containing a
            # private value accidentally pasted into the authoring file.
            candidates = re.findall(r'(?m)^([ \t]*)([a-zA-Z][a-zA-Z0-9_-]*)\s*=', raw.decode())
            keys = [key for _, key in candidates if re.search(r'\b' + re.escape(key) + r'\b', exc.code)]
            if keys:
                field = keys[-1]
                for number, line in enumerate(raw.decode().splitlines(), 1):
                    if re.match(r'\s*' + re.escape(field) + r'\s*=', line):
                        note = exc.code.removeprefix('lsf.toml: ')
                        raise DevError(f'{MANIFEST}:{number}:{line.index(field) + 1}: {note}') from None
            if exc.code.startswith(MANIFEST):
                raise
            raise DevError(f'{MANIFEST}: {exc.code}') from None

    @classmethod
    def resolve(cls, doc):
        fields(doc, ('name', 'language'), ('format', 'template', 'tenant', 'version', 'source', 'api', 'limits', 'package', 'methods', 'state', 'tests', 'draft',
                                                    'access', 'resource'))
        require(type(doc.get('format', 1)) is int and doc.get('format', 1) == 1,
                'lsf.toml: unsupported project version, check the installed LSF version')
        language = doc['language']
        require(isinstance(language, str) and language in project.LANGUAGES, 'lsf.toml: unknown guest language')
        template = doc.get('template', 'greeting')
        require(isinstance(template, str) and (template in (*STANDARD, *TRANSACTIONS) or
                language == 'dotnet' and template == 'task-delay'),
                'lsf.toml: template unavailable for this language')
        version = doc.get('version', '1.0.0')
        require(isinstance(version, str) and re.fullmatch(r'(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}', version),
                'lsf.toml: version must be major.minor.patch')
        source = paths.relative(doc.get('source', 'src'))
        require(not paths.excluded(source) and paths.alias(source.split('/')[0]) not in
                {'app', 'output', 'vendor', 'build-cache', 'tests', 'wit', 'generated', 'dependency-inputs',
                 'bin', 'obj', 'dist', 'build', 'target', 'libraries'}, 'lsf.toml: choose a dedicated source directory')
        api = doc.get('api')
        if api is not None:
            paths.relative(api)
            require(api.endswith('.wit') and not paths.excluded(api) and not api.startswith(source + '/'),
                    'lsf.toml: choose a separate application WIT file')
        methods, package = doc.get('methods', []), doc.get('package')
        if 'methods' in doc or 'package' in doc:
            from .compact_methods import declared
            require(api is None and template == 'greeting' and isinstance(methods, list),
                    'lsf.toml: choose methods with package, or an author-owned api')
            declared(package, methods)
        limits = doc.get('limits', {})
        fields(limits, (), LIMITS, name='lsf.toml [limits]')
        for key, value in limits.items():
            require(type(value) is int and 0 <= value < 2**64 and (value or key not in LIMITS[:3]),
                    f'lsf.toml: invalid {key} budget')
        tenant = label(doc.get('tenant', package.split(':')[0] if package else 'examples'), 'tenant')
        require(not package or package.startswith(tenant + ':'), 'lsf.toml: package namespace must match tenant')
        draft = doc.get('draft')
        if draft is not None:
            from .order_draft import names
            require(template == 'order-draft' and tenant == 'examples' and doc['name'] == names(language, draft)[0],
                    'select a matching order draft identity with lsf new --template order-draft --draft NAME')
        tests = paths.relative(doc.get('tests', CASES))
        require(tests.startswith('tests/') and tests.count('/') == 1 and tests.endswith('.toml')
                and not paths.excluded(tests), 'put application tests in a TOML file under tests/')
        state_schema = None
        if 'state' in doc:
            config = doc['state']
            fields(config, (), ('schema', 'operations'), name='lsf.toml [state]')
            require(template == 'counter' and config.get('operations', ['query', 'update', 'scan']) ==
                    ['query', 'update', 'scan'], 'lsf.toml: the counter supports query, update and scan')
            if 'schema' in config:
                state_schema = paths.relative(config['schema'])
                require(state_schema.endswith('.toml') and state_schema != MANIFEST and not paths.excluded(state_schema)
                        and not state_schema.startswith(source + '/'), 'choose a separate state schema file')
        from . import compact_requirements as requirements
        resources, access = requirements.parse(doc, source=source, tests=tests, template=template)
        return cls(label(doc['name']), language, template, tenant,
                   version, source, api, tuple(sorted(limits.items())), package, tuple(methods), state_schema, tests, draft,
                   resources, access)

    @property
    def service(self) -> str:
        return self.tenant + '/' + self.name

    @property
    def preset(self) -> str:
        return 'transactional-aggregate' if self.template == 'counter' else self.template

    @property
    def profile(self) -> str:
        if self.template == 'site':
            return 'site'
        return 'transaction' if self.template in TRANSACTIONS else 'standard'

    @property
    def abi(self) -> str:
        return TRANSACTION_HOST_ABI if self.profile == 'transaction' else HOST_ABI

    def render(self) -> bytes:
        default = Spec(self.name, self.language)
        data = {k: v for k, v in vars(self).items() if k not in ('limits', 'state_schema', 'access', 'resources')
                and (k in ('name', 'language') or v != getattr(default, k))}
        lines = [f'{k} = {quoted(v)}' for k, v in data.items()]
        if self.template == 'counter':
            lines += ['', '[state]', 'operations = ["query", "update", "scan"]']
            if self.state_schema:
                lines += ['schema = ' + quoted(self.state_schema)]
        if self.limits:
            lines += ['', '[limits]', *(f'{k} = {v}' for k, v in self.limits)]
        from .compact_requirements import render
        lines += render(self)
        raw = ('\n'.join(lines) + '\n').encode()
        require(Spec.load(raw) == self, 'project cannot be represented without loss')
        return raw


@dataclass(frozen=True)
class Pins:
    version: str
    source: str
    language: str
    template: str
    abi: str
    bundle: str
    manifest: str
    preset: str
    release: str = ''
    selection: str = ''
    runtime: str = ''
    dependencies: str = ''
    library_bytes: str = ''
    library_origin: str = ''

    @classmethod
    def selected(cls, spec: Spec, inventory: dict, preset: str, **origins):
        require(inventory['hostAbi'] == spec.abi, 'selected toolkit has a different host profile')
        return cls(inventory['version'], inventory['sourceCommit'], spec.language, spec.template, spec.abi,
                   inventory['archive']['sha256'], digest(encode(inventory)), sha(preset), **origins)

    @classmethod
    def load(cls, raw: bytes, spec: Spec):
        doc = parse(raw, LOCK, MAX_LOCK)
        fields(doc, ('format', 'version', 'source', 'language', 'template', 'abi', 'bundle', 'manifest', 'preset'),
               ('release', 'selection', 'runtime', 'dependencies', 'library_bytes', 'library_origin'), name=LOCK)
        require(type(doc['format']) is int and doc.pop('format') == 1 and all(type(v) is str for v in doc.values()),
                'lsf.lock: incompatible version or field, use a matching toolkit')
        pins = cls(**doc)
        require((spec.language, spec.template, spec.abi) == (pins.language, pins.template, pins.abi),
                'lsf.lock: project profile changed, review a toolkit update')
        require(re.fullmatch(r'[0-9a-f]{40}', pins.source) and re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z.+-]{0,80}', pins.version),
                'lsf.lock: invalid SDK version or source')
        require(bool(pins.release) == bool(pins.selection) and
                (not pins.release or re.fullmatch('[0-9a-f]{40}', pins.release)), 'lsf.lock: incomplete release identity')
        for value in (pins.bundle, pins.manifest, pins.preset):
            sha(value)
        for value in (pins.runtime, pins.selection, pins.dependencies):
            if value:
                sha(value)
        if pins.dependencies or pins.library_bytes or pins.library_origin:
            require(pins.dependencies and pins.library_origin in ('local', 'public', 'private')
                    and re.fullmatch(r'[1-9][0-9]{0,8}', pins.library_bytes)
                    and int(pins.library_bytes) <= 576 * 1024**2, 'lsf.lock: invalid library selection')
        return pins

    def render(self) -> bytes:
        rows = ['# Generated by LSF. Commit this file with lsf.toml.', 'format = 1']
        rows.extend(f'{key} = {quoted(value)}' for key, value in vars(self).items() if value)
        raw = ('\n'.join(rows) + '\n').encode()
        require(len(raw) <= MAX_STARTER_LOCK, 'toolkit lock exceeds the supported size')
        return raw
