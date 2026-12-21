"""Human choices and exact inputs for one complete project lock transition."""
from __future__ import annotations

from dataclasses import dataclass, replace
from types import SimpleNamespace

from . import (bundle, compact_access as access, compact_effects as effects, compact_graph as graph,
               compact_languages as languages, compact_library as library, compact_model as model,
               compact_project as project, compact_store as store, compact_web as web,
               state, web_project, workspace_model as structure)
from .common import digest, encode, require
from .workspace_projects import Projects


def changed(before, after):
    return {key: {'from': before.get(key), 'to': after.get(key)}
            for key in sorted(set(before) | set(after)) if before.get(key) != after.get(key)}


def content(view, root, installation):
    manifest = bundle.cached(root / 'bundles' / view.pins.bundle[7:])
    require(digest(encode(manifest)) == view.pins.manifest, 'different toolkit inventory')
    metadata = {r['path']: r['sha256'] for r in manifest['files']}
    native = languages.NATIVE.get(view.spec.language, ())
    sources = view.files
    inventory = {name: digest(raw) for name, raw in sources.items() if name.startswith('app/')}
    is_license = lambda name: any(k in name.lower() for k in ('license', 'notices', 'sbom', 'spdx'))
    return {
        'sdk': vars(view.pins), 'backend': installation['backend'], 'helper': installation['helper'],
        'remote': installation.get('sshDigest'), 'recipe': view.recipe,
        'compiler': metadata['guest-tools.json'], 'runtime': view.pins.runtime,
        'hostAbi': view.pins.abi, 'defaults': view.origins,
        'limits': store.approval_scope(view, installation)['limits'],
        'capabilities': store.approval_scope(view, installation)['permissions'],
        'state': inventory.get('app/transaction-binding.json'),
        'abiSources': {k: v for k, v in inventory.items() if k.endswith('.wit')},
        'nativeInputs': {k: v for k, v in inventory.items() if k[4:] in native},
        'licenses': {k: v for k, v in {**metadata, **inventory}.items() if is_license(k)},
        'executableInputs': {r['path']: r['sha256'] for r in manifest['files'] if r['executable']},
        'generatedInputs': inventory,
        'libraries': view.libraries.summary() if view.libraries else None,
    }


@dataclass
class Pair:
    directory: object
    before: object
    after: object
    installation: dict
    target: dict
    check: object
    member: str = ''
    projects: object = None
    site: object = None

    def describe(self, old, new):
        left = content(self.before, old, self.installation)
        right = content(self.after, new, self.target)
        require(left['hostAbi'] == right['hostAbi'], 'keep the prior toolkit until the host ABI is migrated')
        require(left['state'] == right['state'], 'state binding changed, review a separate migration')
        for field in ('backend', 'remote'):
            require(left[field] == right[field], 'review a backend change separately from a toolkit update')
        differences = changed(left, right)
        for key in ('abiSources', 'generatedInputs', 'nativeInputs', 'licenses', 'executableInputs', 'sdk'):
            if key in differences:
                differences[key] = changed(left[key], right[key])
        return {'member': self.member or self.before.spec.name, 'service': self.before.spec.service,
                'profile': self.before.spec.profile, 'from': self.before.pins.version, 'to': self.after.pins.version,
                'currentSource': self.before.authored, 'candidate': self.after.identity,
                'hostAbi': self.before.pins.abi, 'state': 'binding unchanged, separate state required'
                if right['state'] else 'stateless', 'backend': right['backend'], 'changes': differences}


def pair(directory, old, new, before, after, check, **extra):
    first = store.lookup(old, before.spec, before.pins)
    last = store.lookup(new, after.spec, after.pins)
    return Pair(directory, before, after, first, last, check, **extra)


def workspace(directory, old, new, rollback):
    current = Projects.load(directory, old)
    selected = (structure.frozen(rollback, current.members, current.specs, current.interfaces)
                if rollback else structure.pins(new, current.specs))
    target = rollback or structure.lock(current.members, selected, current.interfaces)
    # Keep the original raw lock for checks against concurrent checkout edits.
    proposed = replace(current, root=new, views={}, templates={}, pins=selected)
    pairs = []
    for name in structure.order(current.members, current.members):
        member = current.members[name]
        def check(name=name):
            current.check(name)
            proposed.check(name)
        pairs.append(pair(directory / member.path, old, new, current.view(name), proposed.view(name),
                          check, member=name, projects=proposed))
    return target, pairs


def website(directory, old, new, rollback):
    previous = web.load(old, directory)
    spec = previous.site.spec
    kit = store.select(new, spec, model.Pins.load(rollback, spec) if rollback else None)
    target = rollback or kit.pins.render()
    raw = digest(encode([digest(previous.manifest), digest(target), previous.site_id, previous.api_id]))
    home = store.project_home(new, directory)
    port = 18000 + int(home.name[-6:], 16) % 10000
    view = web_project.project_view(previous.site, kit, previous.handlers, raw, port)
    proposed = replace(previous, view=view, lock=target)
    return target, [pair(directory, old, new, previous.view, view, lambda: previous.check(directory), site=proposed)]


def resolve_graph(args, terminal, root, directory, kit, before, files, check):
    spec = before.spec
    name = 'upgrade-libraries.json'
    home = store.project_home(root, directory, create=args.stage)
    scope = {'revision': before.authored, 'previous': before.pins.dependencies, 'manifest': kit.pins.manifest}
    if args.stage:
        installed = store.lookup(root, spec, kit.pins)
        request = SimpleNamespace(online=args.online, offline=args.offline, operation='resolve', feature=[], tag=[])
        def verify():
            check()
            require(store.lookup(root, spec, kit.pins) == installed and store.project_home(root, directory) == home,
                    'toolkit or project changed while staging libraries')
        proposal, _, _ = library.resolve_native(request, root, spec, kit, files, installed, home,
                                                terminal, verify, before.libraries)
        require(proposal.native == before.libraries.native,
                'new toolkit requires a native manifest change, keep the old toolkit and review the library change first')
        with state.lock(home):
            verify()
            state.atomic(home, name, {**scope, 'identity': proposal.identity})
    else:
        require((home / name).is_file(), 'reselect libraries with lsf update --stage before reviewing this update')
        record = state.load(home, name)
        require(all(record.get(k) == v for k, v in scope.items()), 'library inputs changed, stage this update again')
        proposal = graph.Graph.open(root / graph.filename(record['identity']), spec, kit.pins, record['identity'])
    return replace(kit, libraries=proposal, pins=replace(kit.pins, dependencies=proposal.identity,
                   library_bytes=str(proposal.size), library_origin=proposal.index['origin']))


def application(directory, old, new, rollback, args, terminal):
    previous = project.resolve(directory, old)
    spec = previous.spec
    frozen = model.Pins.load(rollback, spec) if rollback else None
    kit = store.select(new, spec, frozen)
    record, authored = project.observe(directory, spec, previous.pins, old)
    require(record['identity'] == previous.authored, 'source changed, restart the update')
    def check():
        require(project.observe(directory, spec, previous.pins, old)[0]['identity'] == previous.authored,
                'source changed, previous selection retained')
        if spec.access or spec.template in ('transactional-aggregate', 'order-draft'):
            require(project.resolve(directory, old).identity == previous.identity, 'local bindings changed')
    if previous.libraries and not frozen:
        if previous.pins.manifest == kit.pins.manifest and previous.pins.preset == kit.pins.preset:
            kit = store.select(new, spec, previous.pins)
        else:
            kit = resolve_graph(args, terminal, new, directory, kit, previous,
                                {**authored, model.LOCK: kit.pins.render()}, check)
    target = rollback or kit.pins.render()
    proposed = project.expand(spec, kit, {**authored, model.LOCK: target})
    if spec.access:
        proposed = access.apply(proposed, previous.access.choices)
    if spec.template in ('transactional-aggregate', 'order-draft'):
        proposed = effects.selected(directory, new, proposed)
    return target, [pair(directory, old, new, previous, proposed, check)]
