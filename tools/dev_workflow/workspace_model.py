"""A flat application workspace, one member selection and one portable lock."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from . import compact_methods as methods, compact_model as model, compact_store as store, paths
from .common import digest, require
from .workspace_selector import order, selection

MAX_MEMBERS = 32
MAX_LOCK = 32 * 1024
BASE_WIT = b'world service {\n    export api;\n}\n'
COMMON = ('version', 'source', 'abi', 'release', 'selection', 'runtime')
MANIFEST = model.MANIFEST
LOCK = model.LOCK


@dataclass(frozen=True)
class Member:
    name: str
    path: str
    language: str
    template: str
    contract: str | None
    calls: str | None
    source: str = 'src'
    tests: str = model.CASES
    limits: tuple = ()
    resources: tuple = ()

    @property
    def target(self):
        return self.calls.partition('.')[0] if self.calls else None

    @property
    def preset(self):
        return self.language + '-' + self.template

    def spec(self, tenant, provider=None):
        from .compact_requirements import Need
        access = ()
        if self.calls:
            view = provider
            require(view is not None, 'resolve the provider contract first')
            func = self.calls.partition('.')[2]
            view.operation(func)
            access = (Need('call', False, tuple(sorted({'function': func, 'service': tenant + '/' + self.target,
                                                       'contract': view.contract}.items()))),)
        return model.Spec(self.name, self.language, self.template, tenant, source=self.source, tests=self.tests,
                          limits=self.limits, resources=self.resources, access=access, api='api.wit' if self.contract else None)

    @classmethod
    def parse(cls, row):
        model.fields(row, ('name', 'language'), ('path', 'template', 'provides', 'calls', 'source', 'tests',
                                                  'limits', 'resource'), name='[[member]]')
        selected = model.Spec.resolve({k: v for k, v in row.items() if k not in ('path', 'provides', 'calls')})
        name = selected.name
        directory = paths.relative(row.get('path', name))
        require(not paths.excluded(directory) and not any(p.startswith('.') for p in directory.split('/')),
                f'{name}: choose an application directory')
        require(selected.template in model.STANDARD, f'{name}: keep state in a separately owned project')
        contract = row.get('provides')
        if contract is not None:
            require(paths.relative(contract).endswith('.wit') and not paths.excluded(contract) and
                    selected.template == 'greeting', f'{name}: use a shared application WIT file')
        edge = row.get('calls')
        if edge is not None:
            require(isinstance(edge, str) and edge.count('.') == 1, f'{name}: declare calls = "member.operation"')
            model.label(edge.partition('.')[0])
            methods.symbol(edge.partition('.')[2])
        return cls(name, directory, selected.language, selected.template, contract, edge,
                   selected.source, selected.tests, selected.limits, selected.resources)


def overlaps(a, b):
    a, b = paths.alias(a), paths.alias(b)
    return a == b or a.startswith(b + '/') or b.startswith(a + '/')


def parse(raw):
    doc = model.parse(raw, MANIFEST)
    model.fields(doc, ('workspace', 'member'), ('format',))
    require(type(doc.get('format', 1)) is int and doc.get('format', 1) == 1, 'unknown workspace format')
    settings = doc['workspace']
    model.fields(settings, ('name',), ('entry', 'tenant'), name='[workspace]')
    model.label(settings['name'])
    model.label(settings.get('tenant', 'examples'), 'tenant')
    require(isinstance(doc['member'], list) and 1 <= len(doc['member']) <= MAX_MEMBERS, 'choose 1 to 32 members')
    members = {}
    files = [MANIFEST, LOCK]
    for row in doc['member']:
        chosen = Member.parse(row)
        require(chosen.name not in members, 'duplicate member ' + chosen.name)
        for name in (chosen.path, chosen.contract):
            if name:
                require(not any(overlaps(name, other) for other in files), 'overlapping member or contract ' + name)
                files.append(name)
        members[chosen.name] = chosen
    for member in members.values():
        require(all(m.name == member.name or paths.alias(m.path) != paths.alias(member.name) for m in members.values()),
                f'ambiguous member name and path for {member.name}')
    if 'entry' in settings:
        require(model.label(settings['entry']) in members, 'unknown workspace entry')
    for member in members.values():
        seen = set()
        current = member
        while current.calls:
            require(current.target in members, 'missing local provider for ' + current.name)
            require(current.name not in seen, 'workspace call cycle involving ' + current.name)
            seen.add(current.name)
            current = members[current.target]
    for item in members.values():
        if not item.calls:
            continue
        provider = members[item.target]
        require(provider.contract and not provider.calls and not item.contract, 'choose one isolated leaf provider')
        require(item.language == 'typescript' and provider.language in ('typescript', 'c') and item.template == 'greeting',
                f'{item.name} -> {provider.name}: use a TypeScript caller with a TypeScript or C provider')
    return settings, members


def structure(root, members, *, adding=None):
    """Check all boundaries before opening any member source or contacting a backend."""
    for member in members.values():
        if member.name == adding:
            continue
        directory = root / member.path
        with paths.directory(directory):
            here = directory
            while here != root:
                require(not any(os.path.lexists(here / name) for name in (MANIFEST, LOCK, '.git', *model.LEGACY)),
                        f'{member.name}: competing workspace, repository or project boundary')
                here = here.parent
        for path in (directory / member.source, directory / member.tests):
            require(path.exists(), f'{member.name}: missing {path.name}')


def contracts(root, members, tenant, overrides=None):
    result, identities = {}, {}
    for member in members.values():
        if not member.contract:
            continue
        raw = (overrides[member.contract] if overrides and member.contract in overrides else
               paths.read(root, member.contract, model.MAX_MANIFEST))
        surface = methods.from_wit(raw, BASE_WIT)
        require(surface.package.startswith(tenant + ':'), 'shared contract requires the workspace tenant')
        require(surface.contract not in identities, 'more than one source for ' + surface.contract)
        result[member.name] = (raw, surface)
        identities[surface.contract] = member.contract
    for member in members.values():
        if member.calls:
            child = result[member.target][1]
            method = member.calls.partition('.')[2]
            require(any(m.name == method for m in child.methods),
                    f'{member.name} calls {member.calls}, which {member.target} no longer exports')
    return result


def specs(members, tenant, interfaces):
    return {name: member.spec(tenant, interfaces[member.target][1] if member.target else None)
            for name, member in members.items()}


def pins(root, specs):
    result = {}
    common = None
    for spec in specs.values():
        product = spec.language + '-' + spec.template
        if product not in result:
            selected = store.select(root, spec).pins
            identity = {k: getattr(selected, k) for k in COMMON}
            common = common or identity
            require(common == identity, 'incompatible toolkits, align the explicitly selected release first')
            result[product] = selected
    return result


def lock(members, selected, interfaces):
    """Record each shared SDK, preset and public interface exactly once."""
    first = next(iter(selected.values()))
    lines = ['# Generated by LSF. Commit with the workspace manifest.', 'format = 1', 'kind = "workspace"']
    def write(section, values):
        lines.extend(['', '[' + section + ']', *(k + ' = ' + model.quoted(v) for k, v in sorted(values.items()) if v)])
    write('release', {k: getattr(first, k) for k in COMMON})
    for language in sorted({p.language for p in selected.values()}):
        keys = {(p.bundle, p.manifest) for p in selected.values() if p.language == language}
        require(len(keys) == 1, f'incompatible {language} SDKs')
        bundle, manifest = keys.pop()
        write('sdk.' + language, {'bundle': bundle, 'manifest': manifest})
    write('presets', {key: p.preset for key, p in selected.items()})
    write('members', {n: item.preset for n, item in members.items()})
    if interfaces:
        write('contracts', {name: digest(raw) for name, (raw, _) in interfaces.items()})
    return ('\n'.join(lines) + '\n').encode()


def frozen(raw, members, resolved, interfaces, *, allow_contract_change=False):
    doc = model.parse(raw, LOCK, MAX_LOCK)
    model.fields(doc, ('format', 'kind', 'release', 'members', 'sdk', 'presets'), ('contracts',), name=LOCK)
    require(doc['kind'] == 'workspace' and type(doc['format']) is int and doc['format'] == 1,
            'unsupported workspace lock')
    expected = {name: m.preset for name, m in members.items()}
    for section in ('members', 'presets', 'sdk', 'contracts'):
        require(isinstance(doc.get(section, {}), dict), 'invalid workspace lock table ' + section)
    if not allow_contract_change:
        require(doc['members'] == expected and set(doc['presets']) == set(expected.values())
                and set(doc['sdk']) == {m.language for m in members.values()},
                'workspace members or toolkit pins changed, review lsf workspace lock')
    model.fields(doc['release'], ('source', 'abi', 'version'), ('release', 'runtime', 'selection'), name=LOCK)
    selected = {}
    for name, member in members.items():
        key = member.preset
        if allow_contract_change and key not in doc['presets']:
            continue
        require(member.language in doc['sdk'], f'missing SDK for {name}')
        sdk = doc['sdk'][member.language]
        model.fields(sdk, ('bundle', 'manifest'), name=LOCK)
        item = model.Pins(**doc['release'], **sdk, template=member.template, language=member.language,
                          preset=doc['presets'][key])
        selected[key] = model.Pins.load(item.render(), resolved[name])
    if not allow_contract_change:
        for name, (contract, _) in interfaces.items():
            consumers = [item.name for item in members.values() if item.target == name]
            require(doc.get('contracts', {}).get(name) == digest(contract),
                    'changed contract for ' + ', '.join([name, *consumers]) + ', review lsf workspace lock')
        require(raw == lock(members, selected, interfaces), 'noncanonical workspace lock or unreviewed content')
    return selected
