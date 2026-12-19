"""Materialize only the selected application and its explicit local service edge."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import os
from pathlib import Path

from . import (compact_edit as edit, compact_languages, compact_model as model, compact_project as project,
               compact_store as store, paths, snapshot, state, workspace_bindings as bindings, workspace_model as structure)
from .common import digest, encode, require

ROOT = b'''[workspace]
name = "billing"
entry = "checkout"

[[member]]
name = "prices"
language = "typescript"
provides = "contracts/pricing.wit"
limits = { memoryBytes = 33554432 }

[[member]]
name = "checkout"
language = "typescript"
calls = "prices.quote"
'''
API = b'''package examples:pricing@1.0.0;

interface api {
    quote: func(items: u32) -> result<u32, string>;
}

world service {
    export api;
}
'''
PRICE = b"""import type * as Contract from '@lsf/contract';

export const api: typeof Contract = {
  quote(items) {
    if (items > 100) throw 'Please use 100 items or fewer.';
    return items * 3;
  },
};
"""
CHECKOUT = b"""import type * as Contract from '@lsf/contract';
import { quote } from '@lsf/local';

export const api: typeof Contract = {
  greet(count) {
    if (!/^[0-9]{1,3}$/.test(count)) throw 'Enter an item count.';
    return 'Total ' + quote(Number(count));
  },
};
"""


C_PRICE = b"""#include "lsf/handler.h"

void quote(uint32_t items, lsf_reply *reply) {
    if (items > 100) {
        lsf_error(reply, "Please use 100 items or fewer.");
        return;
    }
    lsf_u32(reply, items * 3);
}
"""


def example(root, parent, name, provider='typescript'):
    name = model.label(name)
    raw = ROOT.replace(b'"billing"', model.quoted(name).encode())
    if provider == 'c':
        raw = raw.replace(b'language = "typescript"', b'language = "c"', 1)
    settings, members = structure.parse(raw)
    files = {model.MANIFEST: raw, '.gitattributes': b'* text=auto eol=lf\n', 'contracts/pricing.wit': API}
    interfaces = structure.contracts(parent, members, 'examples', files)
    specs = structure.specs(members, 'examples', interfaces)
    selected = structure.pins(root, specs)
    files[model.LOCK] = structure.lock(members, selected, interfaces)
    for n, member in members.items():
        spec = specs[n]
        kit = store.select(root, spec, selected[member.preset])
        inputs = kit.scaffold(spec)
        if member.language == 'c':
            inputs['src/main.c'] = C_PRICE
        else:
            inputs['src/main.ts'] = PRICE if n == 'prices' else CHECKOUT
        inputs[spec.tests] = (b'[[case]]\nname = "two"\nargs = [2]\nreturns = 6\n' if n == 'prices' else
            b'[[case]]\nname = "basket"\nargs = ["2"]\nreturns = "Total 6"\n')
        for path, data in inputs.items():
            if path not in (model.MANIFEST, model.LOCK, '.gitattributes'):
                files[member.path + '/' + path] = data
    project.create(parent / name, files)
    return {'stage': 'created', 'workspace': settings['name'], 'files': sorted(files), 'bytes': sum(map(len, files.values())),
            'next': 'cd ' + name + '  then  lsf workspace plan'}


def observe(directory, spec, pins, interface, private=None):
    roots = [spec.source, spec.tests]
    if os.path.lexists(directory / 'tests/data'):
        roots += ['tests/data']
    roots += sorted({r.source for r in spec.resources})
    roots += project.native_roots(directory, spec, private)
    _, sources = snapshot.observe(directory, roots, editor_noise=True)
    require(not {model.MANIFEST, model.LOCK, 'api.wit'}.intersection(sources), 'ambiguous member inputs')
    sources[model.MANIFEST] = spec.render()
    sources[model.LOCK] = pins.render()
    if interface:
        sources['api.wit'] = interface[0]
    return sources


@dataclass
class Projects:
    workspace: Path
    root: Path
    manifest: bytes
    lock: bytes
    settings: dict
    members: dict
    interfaces: dict
    specs: dict
    pins: dict
    views: dict = field(default_factory=dict)
    templates: dict = field(default_factory=dict)

    @classmethod
    def load(cls, workspace, root, *, update=False):
        workspace = paths.absolute(workspace.absolute())
        require(not root.is_relative_to(workspace), 'keep private installation state outside the workspace')
        raw = paths.read(workspace, model.MANIFEST, model.MAX_MANIFEST)
        settings, members = structure.parse(raw)
        structure.structure(workspace, members)
        tenant = settings.get('tenant', 'examples')
        interfaces = structure.contracts(workspace, members, tenant)
        specs = structure.specs(members, tenant, interfaces)
        raw_lock = paths.read(workspace, model.LOCK, structure.MAX_LOCK) if (workspace / model.LOCK).exists() else b''
        if not raw_lock and update:
            pins = structure.pins(root, specs)
        else:
            require(raw_lock, 'missing workspace lock, restore the committed file or review lsf workspace lock')
            pins = structure.frozen(raw_lock, members, specs, interfaces, allow_contract_change=update)
            if update:
                previous = model.parse(raw_lock, model.LOCK, structure.MAX_LOCK)['release']
                for name, member in members.items():
                    if member.preset not in pins:
                        kit = store.select(root, specs[name])
                        require(all(getattr(kit.pins, k) == previous.get(k, '') for k in structure.COMMON),
                                f'{name}: choose the same release as the other members')
                        pins[member.preset] = kit.pins
        return cls(workspace, root, raw, raw_lock, settings, members, interfaces, specs, pins)

    def inputs(self, name):
        member = self.members[name]
        return observe(self.workspace / member.path, self.specs[name], self.pins[member.preset],
                       self.interfaces.get(name), self.root)

    def view(self, name):
        if name in self.views:
            return self.views[name]
        chosen = self.members[name]
        spec = self.specs[name]
        if chosen.preset not in self.templates:
            self.templates[chosen.preset] = store.select(self.root, spec, self.pins[chosen.preset])
        kit = self.templates[chosen.preset]
        view = project.expand(spec, kit, self.inputs(name))
        if chosen.target:
            view = bindings.link(view, self.view(chosen.target), chosen)
        self.views[name] = replace(view, origins={**view.origins, 'member': chosen.path,
            'api': chosen.contract or view.origins['api'], 'workspace': self.settings['name']})
        return self.views[name]

    def check(self, name):
        """Detect replacement of declared files without hashing other members or mutable staging data."""
        require(self.manifest == paths.read(self.workspace, model.MANIFEST, model.MAX_MANIFEST) and
                self.lock == paths.read(self.workspace, model.LOCK, structure.MAX_LOCK),
                'workspace changed, review the current member plan')
        for key in structure.order(self.members, [name]):
            row = self.members[key]
            if row.contract:
                require(paths.read(self.workspace, row.contract, model.MAX_MANIFEST) == self.interfaces[key][0],
                        f'shared API changed for {key} and {name}')
            require(self.views[key].authored == project.snapshot_of(self.inputs(key))['identity'],
                    f'{key}: source changed during the operation')
            require(not any(os.path.lexists(self.workspace / row.path / p) for p in (model.MANIFEST, model.LOCK, '.git')),
                    f'{key}: member boundary changed')

    def describe(self, names, *, details=False):
        from . import compact_session as session
        rows = []
        for name in names:
            member = self.members[name]
            result = dict(name=name, language=member.language, path=member.path, calls=member.calls,
                          contract=member.contract, preset=member.template,
                          consumers=[m.name for m in self.members.values() if m.target == name])
            if details:
                view = self.view(name)
                installation = store.lookup(self.root, view.spec, view.pins)
                home = store.project_home(self.root, self.workspace / member.path)
                active = session.load(home).get('active') or {}
                decisions = session.decisions(view, installation, execute=True, provision=installation['backend'] == 'wsl2'
                                              and not (self.root / 'wsl.json').exists())
                result.update(build=active.get('identity') != view.identity, identity=view.identity,
                              decisions=[{**d.request(home), 'approved': d.granted(home)} for d in decisions],
                              backend=installation['backend'])
            rows.append(result)
        return {'workspace': self.settings['name'], 'members': rows,
                'toolkits': len({p.bundle for p in self.pins.values()}), 'lockBytes': len(self.lock),
                'contracts': len(self.interfaces), 'next': 'lsf run'}

    def update(self, apply):
        candidate = structure.lock(self.members, self.pins, self.interfaces)
        old = model.parse(self.lock, model.LOCK, structure.MAX_LOCK) if self.lock else {}
        modified = [name for name, (raw, _) in self.interfaces.items() if old.get('contracts', {}).get(name) != digest(raw)]
        modified += [name for name, member in self.members.items() if old.get('members', {}).get(name) != member.preset]
        impacted = [m.name for m in self.members.values() if m.name in modified or m.target in modified]
        impacted.extend(n for n in old.get('members', {}) if n not in self.members)
        for name in self.members:
            self.view(name)
        if apply and candidate != self.lock:
            for name in self.members:
                if self.lock:
                    self.check(name)
            home = store.project_home(self.root, self.workspace, create=True)
            apply_workspace(self.workspace, home, {model.LOCK: (self.lock or None, candidate)}, action='workspace-lock')
        return {'stage': 'selected' if apply else 'preview', 'workspace': self.settings['name'],
                'changed': candidate != self.lock, 'affected': impacted,
                'next': 'lsf workspace plan' if apply else 'review each affected API before repeating with --apply'}

    def add(self, args):
        name = model.label(args.name)
        path = paths.relative(args.path or name)
        row = '\n[[member]]\nname = ' + model.quoted(name) + '\nlanguage = ' + model.quoted(args.lang) + '\n'
        if name != path:
            row += 'path = ' + model.quoted(path) + '\n'
        raw = self.manifest + row.encode()
        _, members = structure.parse(raw)
        require(not os.path.lexists(self.workspace / path), 'choose a new member path')
        for existing in (self.workspace / path).parents:
            if existing == self.workspace:
                break
            if os.path.lexists(existing):
                with paths.directory(existing):
                    require(not any(os.path.lexists(existing / marker) for marker in (model.MANIFEST, '.git', model.LOCK)),
                            'member path crosses another repository or application')
        member = members[name]
        spec = member.spec(self.settings.get('tenant', 'examples'))
        kit = store.select(self.root, spec)
        previous = next(iter(self.pins.values()))
        require(all(getattr(previous, k) == getattr(kit.pins, k) for k in structure.COMMON)
                and self.pins.get(member.preset, kit.pins) == kit.pins, 'different toolkit, align the SDK selection')
        after = structure.lock(members, {**self.pins, member.preset: kit.pins}, self.interfaces)
        files = kit.scaffold(spec)
        project.expand(spec, kit, files)
        changes = {path + '/' + p: (None, value) for p, value in files.items() if p not in
                   (model.MANIFEST, model.LOCK, '.gitattributes')}
        changes[model.LOCK] = self.lock, after
        changes[model.MANIFEST] = self.manifest, raw
        from . import author_tree
        author_tree.visible(self.workspace, changes)
        if args.apply:
            home = store.project_home(self.root, self.workspace, create=True)
            apply_workspace(self.workspace, home, changes, action='add-member-' + name)
        return {'stage': 'created' if args.apply else 'preview', 'workspace': self.settings['name'],
                'files': sorted(changes), 'newBytes': sum(len(b) - len(a or b'') for a, b in changes.values()),
                'next': 'lsf test --member ' + name if args.apply else 'review and repeat with --apply'}


def apply_workspace(directory, home, changes, *, action):
    edit.apply(directory, home, changes, action=action, recoverable=True)


def recover(directory, home, apply):
    if not (home / edit.JOURNAL).exists() or not (row := state.load(home, edit.JOURNAL))['pending']:
        return {'stage': 'no pending workspace edit'}
    require(row['action'].startswith('add-member-') or row['action'] == 'workspace-lock',
            'recover the original application operation')
    pending = row['targets']
    require(pending.keys() == row['files'].keys(), 'incomplete workspace journal')
    changes, before = {}, {}
    for name in sorted(pending, key=lambda n: (n == model.MANIFEST, n == model.LOCK, n)):
        target = pending[name].encode()
        before[name] = row['files'][name]['before']
        old = edit.inspect_path(directory, name)
        require(digest(target) == row['files'][name]['after'] and
                (old == target or (digest(old) if old is not None else None) == before[name]),
                f'{name}: changed after interruption, restore your original file before continuing')
        changes[name] = old, target
    if apply:
        edit.apply(directory, home, changes, action=row['action'], reviewed=before, recoverable=True)
    return {'stage': 'completed' if apply else 'preview', 'files': sorted(changes),
            'next': 'lsf workspace plan' if apply else 'lsf workspace recover --apply'}
