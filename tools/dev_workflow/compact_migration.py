"""Convert only demonstrably understood beta inputs, into a separate checkout."""
from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path

from . import (compact_languages as languages, compact_model as model, compact_project as compact,
               compact_store, compact_tests, paths, project, snapshot)
from .common import DevError, MAX_DOCUMENT, decode, digest, require

DESCRIPTOR = 'latent.project.json'
OWNER = 'app/capsule-project.json'


def identify(directory, store):
    descriptor = project.validate(decode(paths.read(directory, DESCRIPTOR, MAX_DOCUMENT)))
    owner = decode(paths.read(directory, OWNER, MAX_DOCUMENT))
    language = descriptor['language']
    require(all(descriptor[k] == owner[k] for k in ('name', 'tenant', 'service')),
            'app/capsule-project.json: name, service or tenant differs from latent.project.json')
    profile = (model.TRANSACTIONS if descriptor['hostAbi'] == model.TRANSACTION_HOST_ABI
               else (*model.STANDARD, *(('task-delay',) if language == 'dotnet' else ())))
    spec = model.Spec(descriptor['name'], language, profile[0], descriptor['tenant'], owner['version'])
    spec.render()
    selected = compact_store.lookup(store, spec)
    require(selected['source'] == descriptor['template']['revision'],
            'install the original verified toolkit before migration')
    matches = []
    for name in profile:
        path = store / 'bundles' / selected['bundle'][7:] / 'templates' / language / name
        raw = paths.read(path, 'template.json', MAX_DOCUMENT)
        require(digest(raw) == selected['templates'][name], 'template changed during migration')
        original = decode(raw)['project']
        if original['template'] == descriptor['template']:
            matches.append(name)
    require(len(matches) == 1, 'latent.project.json: ambiguous or custom template, keep using latent-dev dev')
    spec = replace(spec, template=matches[0])
    return spec, compact_store.select(store, spec)


def ignored(language):
    original = b'.latent/\noutput/\n*.log\n'
    return original + (b'/tsconfig.json\n/node_modules\n' if language == 'typescript' else b'')


def inspect(directory: Path, spec: model.Spec, kit: compact.Template):
    require(not os.path.lexists(directory / model.MANIFEST), 'compact project already present')
    legacy = project.validate(decode(paths.read(directory, DESCRIPTOR, MAX_DOCUMENT)))
    require(legacy == dict(kit.recipe, name=spec.name, tenant=spec.tenant, service=spec.service),
            'latent.project.json: changed recipe, resources or transaction settings need manual review')
    allowed = {'.git', 'app', 'tests', DESCRIPTOR, 'snapshot.json', '.gitignore'}
    with paths.directory(directory):
        for item in directory.iterdir():
            require(item.name in allowed, 'additional root files detected, review before migrating')
    if (directory / '.gitignore').exists():
        require(paths.read(directory, '.gitignore', 65536) == ignored(spec.language),
                '.gitignore: custom rules, review the existing checkout')
    record, current = snapshot.observe(directory, ['app', 'tests'])
    if (directory / 'snapshot.json').exists():
        original = decode(paths.read(directory, 'snapshot.json', MAX_DOCUMENT))
        require(original == compact.snapshot_of(kit.files), 'snapshot.json: custom snapshot, keep the original project')
    owner = decode(current[OWNER])
    base = decode(kit.files[OWNER])
    require(owner.get('limits', {}).keys() == base['limits'].keys()
            and owner == dict(base, name=spec.name, tenant=spec.tenant, service=spec.service,
                              version=spec.version, limits=owner['limits']),
            'app/capsule-project.json: unsupported profile or interface, review the original')
    limits = tuple(sorted((k, v) for k, v in owner['limits'].items() if v != base['limits'][k]))
    spec = replace(spec, limits=limits)
    spec.render()
    files = kit.scaffold(spec)
    changed = []
    original = kit.files
    reviewed = original.copy()
    for name in sorted(original.keys() | current.keys()):
        if current.get(name) == original.get(name) or name == OWNER:
            continue
        changed.append(name)
        require(name in current, f'{name}: missing original file')
        if name.startswith('tests/') and name in original:
            reviewed[name] = current[name]
        elif name.startswith('app/src/') and name in original:
            require(spec.language != 'c' or spec.template != 'greeting',
                    f'{name}: custom C export needs manual lifetime review')
            require(spec.language != 'go' or spec.template != 'greeting' or '/greeting/' in name,
                    f'{name}: changed Go adapter, retain the original')
            if spec.language == 'rust' and spec.template in model.STANDARD:
                require(languages.rust_parts(current[name])[1] == languages.rust_parts(original[name])[1],
                        f'{name}: changed Rust adapter, retain the original')
            reviewed[name] = current[name]
        elif name.startswith('app/src/') and name.endswith(languages.EXTENSIONS[spec.language]):
            files[name.removeprefix('app/')] = current[name]
        else:
            raise DevError(f'{name}: changed SDK, contract, dependency, notice or unrecognized file, retain the original')
    if changed:
        files.update(languages.starter(spec, reviewed))
        files[model.CASES] = compact_tests.render(reviewed)
    view = compact.expand(spec, kit, files)
    previous = decode(current[compact_tests.SCENARIOS])['scenarios']
    require(len(previous) == len(view.cases), 'tests/scenarios.json: cannot import all assertions')
    for before, after in zip(previous, view.cases):
        require(before == after, f'tests/scenarios.json: unsupported change in {after["id"]}')
        keys = [before['input']]
        if 'payload' in before['expect']:
            keys.append(before['expect']['payload'])
        for key in keys:
            require(current[key] == view.files[key], f'{key}: test payload cannot be reproduced exactly')
    for name in ('app/transaction-binding.json', 'app/wit/world.wit'):
        if name in current:
            require(decode(current[name]) == decode(view.files[name]) if name.endswith('.json')
                    else current[name] == view.files[name], f'{name}: compatibility change, preserve the original')
    require(decode(view.files[OWNER]) == owner, 'app/capsule-project.json: changed identity or authority')
    extra = [paths.read(directory, n, MAX_DOCUMENT) for n in (DESCRIPTOR, '.gitignore', 'snapshot.json')
             if (directory / n).exists()]
    report = {'service': spec.service, 'language': spec.language, 'template': spec.template, 'abi': spec.abi,
              'sdk': kit.pins.manifest, 'inputs': record['identity'], 'files': sorted(files), 'modified': changed,
              'previousFiles': len(current) + len(extra), 'previousBytes': record['bytes'] + sum(map(len, extra)),
              'bytes': sum(map(len, files.values())), 'requiredCases': len(previous), 'contract': owner['world'],
              'limits': owner['limits'], 'identity': view.identity, 'requiresReview': True}
    return report, files


def migrate(directory: Path, root: Path, *, destination: Path | None, apply: bool):
    directory = paths.absolute(directory.absolute())
    spec, kit = identify(directory, root)
    report, files = inspect(directory, spec, kit)
    if apply:
        target = (destination or directory.with_name(directory.name + '-compact')).absolute()
        require(not target.is_relative_to(directory) and not target.is_relative_to(root),
                'choose a separate new project directory')
        require(inspect(directory, spec, kit) == (report, files), 'legacy project changed during migration')
        if os.path.lexists(target):
            require(all(paths.read(target, name) == data for name, data in files.items()),
                    'destination changed, choose another directory')
            require(compact.resolve(target, root).identity == report['identity'], 'different destination inputs')
        else:
            compact.create(target, files)
    return dict(report, preview=not apply, next='lsf review in the new directory' if apply
                else 'review the proposed files, then use lsf migrate --apply')
