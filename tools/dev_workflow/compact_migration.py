"""Convert only demonstrably understood beta inputs, into a separate checkout."""
from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path

from . import (beta0_templates, compact_import, compact_languages as languages, compact_model as model, compact_project as compact,
               compact_store, compact_tests, paths, project, snapshot)
from .common import DevError, MAX_DOCUMENT, decode, digest, require

DESCRIPTOR = 'latent.project.json'
OWNER = 'app/capsule-project.json'


def identify(directory, store):
    descriptor, _ = compact_import.descriptor(directory)
    owner = decode(paths.read(directory, OWNER, MAX_DOCUMENT))
    language = descriptor['language']
    require(all(descriptor[k] == owner[k] for k in ('name', 'tenant', 'service')),
            'app/capsule-project.json: name, service or tenant differs from latent.project.json')
    profile = (('transactional-aggregate', 'order-draft') if descriptor['hostAbi'] == model.TRANSACTION_HOST_ABI
               else (*model.STANDARD, *(('task-delay',) if language == 'dotnet' else ())))
    spec = model.Spec(descriptor['name'], language, profile[0], descriptor['tenant'], owner['version'])
    spec.render()
    selected = compact_store.lookup(store, spec)
    if selected['source'] != descriptor['template']['revision']:
        record = decode(paths.read(directory, 'snapshot.json', MAX_DOCUMENT))
        original = beta0_templates.identify(descriptor, record)
        require(original in profile, 'snapshot does not belong to this ABI')
        spec = replace(spec, template=original)
        return spec, compact_store.select(store, spec)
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


def inspect(directory: Path, spec: model.Spec, kit: compact.Template, *, publish=None):
    require(not os.path.lexists(directory / model.MANIFEST), 'compact project already present')
    found = compact_import.inventory(directory)
    legacy, derived = compact_import.descriptor(directory)
    historical = legacy['template']['revision'] != kit.pins.source
    if not historical:
        require(legacy == dict(kit.recipe, name=spec.name, tenant=spec.tenant, service=spec.service),
                'latent.project.json: changed recipe, resources or transaction settings need manual review')
    if (directory / '.gitignore').exists():
        require(paths.read(directory, '.gitignore', 65536) == ignored(spec.language),
                '.gitignore: custom rules, review the existing checkout')
    record, current = snapshot.observe(directory, ['app', 'tests'])
    prior = compact.snapshot_of(kit.files)
    if (directory / 'snapshot.json').exists() or historical:
        original = decode(paths.read(directory, 'snapshot.json', MAX_DOCUMENT))
        if historical:
            require(beta0_templates.identify(legacy, original) == spec.template,
                    'snapshot.json: wrong original template')
            prior = original
        else:
            require(original == prior, 'snapshot.json: custom snapshot, keep the original project')
    owner = decode(current[OWNER])
    base = decode(kit.files[OWNER])
    require(owner.get('limits', {}).keys() == base['limits'].keys()
            and owner == dict(base, name=spec.name, tenant=spec.tenant, service=spec.service,
                              version=spec.version, limits=owner['limits'], world=owner['world']),
            'app/capsule-project.json: unsupported profile or interface, review the original')
    limits = tuple(sorted((k, v) for k, v in owner['limits'].items() if v != base['limits'][k]))
    spec = replace(spec, limits=limits)
    expected = {r['path']: r['sha256'] for r in prior['files']}
    spec, resources, assets, entries = compact_import.assets(directory, spec, derived, expected)
    kit, captured, native, captured_size = compact_import.captured(directory, spec, kit, derived, found, publish)
    retained = compact_import.notes(directory, found)
    outer = ({DESCRIPTOR, '.gitignore', 'snapshot.json'} & found) | retained.keys()
    known = current.keys() | captured | resources.keys() | outer
    for name in sorted(found ^ known):
        raise DevError(f'{name}: additional or missing file, review before migrating')
    spec.render()
    files = kit.scaffold(spec)
    changed = []
    original = kit.files
    reviewed = original.copy()
    from . import scenarios
    previous = scenarios.validate(decode(current[compact_tests.SCENARIOS]), 'node')['scenarios']
    payloads = {row['input'] for row in previous} | {row['expect']['payload'] for row in previous
                                                     if 'payload' in row['expect']}
    for name in sorted(payloads):
        require(name.startswith('tests/') and name in current and name != compact_tests.SCENARIOS,
                f'{name}: retain the missing or external fixture')
    for name in sorted(current):
        if name.startswith('tests/') and name != compact_tests.SCENARIOS:
            require(name in payloads or (digest(current[name]) == expected.get(name) and
                    original.get(name) == current[name]), f'{name}: keep the unreferenced test fixture')
    for name in sorted(captured | resources.keys()):
        if name in current:
            value = resources[name] if name in resources else kit.libraries.files[name]
            require(current[name] == value, f'{name}: changed during migration')
    for name in sorted(expected.keys() | current.keys()):
        same = name in current and digest(current[name]) == expected.get(name)
        if same and historical and name.startswith(('app/src/', 'tests/')):
            require(name in original, f'{name}: missing in the new profile, retain the previous selection')
            reviewed[name] = current[name]
        if same or name == OWNER:
            continue
        changed.append(name)
        require(name in current, f'{name}: missing original file')
        if name in captured or name in resources:
            continue
        if name == compact_tests.SCENARIOS or name in payloads:
            reviewed[name] = current[name]
        elif name == 'app/wit/world.wit' and spec.template == 'greeting':
            from .compact_methods import from_wit
            surface = from_wit(current[name], original[name])
            require(surface.world == owner['world'], 'app/wit/world.wit: version differs from the descriptor')
            spec = replace(spec, api='api.wit')
            files['api.wit'] = current[name]
            files[model.MANIFEST] = spec.render()
        elif name.startswith('app/src/') and name in original:
            if spec.language == 'c' and spec.template == 'greeting':
                require(b'bool exports_examples_greeting_api_greet(' in current[name] and
                        b'#include "lsf/handler.h"' not in current[name],
                        f'{name}: ambiguous C export, keep the original')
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
    if changed or historical:
        files.update(languages.starter(spec, reviewed))
        if spec.language == 'c' and spec.template == 'greeting' and 'app/src/main.c' in changed:
            files['src/main.c'] = current['app/src/main.c']
        files[model.CASES] = compact_tests.render(reviewed, explicit=bool(spec.api), fixtures=files)
    files.update(native)
    files.update(assets)
    view = compact.expand(spec, kit, files)
    require(view.descriptor.get('dependencyInputs') == derived.get('dependencyInputs'),
            'latent.dependencies.lock.json: library selection changed')
    for i, entry in enumerate(entries):
        require(assets[entry.source] == view.files[f'app/content/{i}'], f'{entry.source}: resource changed')
    require(len(previous) == len(view.cases), 'tests/scenarios.json: cannot import all assertions')
    for before, after in zip(previous, view.cases):
        mapped = dict(before, input=after['input'])
        keys = [(before['input'], after['input'])]
        if 'payload' in before['expect'] and 'payload' in after['expect']:
            keys.append((before['expect']['payload'], after['expect']['payload']))
            mapped['expect'] = dict(before['expect'], payload=after['expect']['payload'])
        require(mapped == after, f'tests/scenarios.json: unsupported change in {after["id"]}')
        for key, target in keys:
            require(current[key] == view.files[target], f'{key}: test payload cannot be reproduced exactly')
    for name in ('app/transaction-binding.json', 'app/wit/world.wit'):
        if name in current:
            require(decode(current[name]) == decode(view.files[name]) if name.endswith('.json')
                    else current[name] == view.files[name], f'{name}: compatibility change, preserve the original')
    require(decode(view.files[OWNER]) == owner, 'app/capsule-project.json: changed identity or authority')
    files.update(retained)
    extra = {n: paths.read(directory, n, 1048576) for n in outer}
    require(all(extra[k] == v for k, v in retained.items()), 'documentation changed during migration')
    extra.update({k: v for k, v in resources.items() if k not in current})
    from .common import encode
    roots = sorted({n.split('/')[0] for n in found})
    external = {n: digest(raw) for n, raw in extra.items()}
    report = {'service': spec.service, 'language': spec.language, 'template': spec.template, 'abi': spec.abi,
              'sdk': kit.pins.manifest, 'inputs': record['identity'], 'files': sorted(files), 'modified': changed,
              'previousFiles': len(found), 'previousBytes': record['bytes'] + sum(map(len, extra.values())) + captured_size,
              'preserved': sorted(retained), 'legacyRoots': roots, 'outerIdentity': digest(encode(external)),
              'libraries': kit.libraries.summary() if kit.libraries else None,
              'resources': [{'path': row.path, 'source': row.source, 'media': row.media, 'sha256': digest(assets[row.source])}
                            for row in entries],
              'operations': sorted({c['function'] for c in previous if 'function' in c}),
              'wit': {name: digest(raw) for name, raw in current.items() if name.startswith('app/wit/')},
              'newTrustRequired': True, 'grantsCopied': [], 'stateChanged': False,
              'bytes': sum(map(len, files.values())), 'requiredCases': len(previous), 'contract': owner['world'],
              'limits': owner['limits'], 'identity': view.identity, 'requiresReview': True,
              'sourceRevision': legacy['template']['revision'], 'selectedRevision': kit.pins.source,
              'toolkitChanged': historical, 'previousRecipe': project.trust_identity(derived),
              'recipe': view.recipe, 'unchangedChecks': ['world', 'limits', 'tests', 'transactionBinding', 'resources', 'libraries'],
              'behavior': 'Run lsf review and lsf test before adoption. Component bytes can change with adapters or compilers.',
              'trustTransferred': False, 'execution': None}
    report['savedBytes'] = report['previousBytes'] - report['bytes']
    report['savedFiles'] = report['previousFiles'] - len(files)
    return report, files


def migrate(directory: Path, root: Path, *, destination: Path | None, apply: bool, in_place=False, undo=False):
    from . import compact_backup
    directory = paths.absolute(directory.absolute())
    require(not destination or not (in_place or undo), 'choose a separate destination or an in-place conversion')
    if in_place or undo:
        pending = compact_backup.reopen(directory, root, apply=apply, undo=undo)
        if pending is not None:
            return pending
    spec, kit = identify(directory, root)
    report, files = inspect(directory, spec, kit)
    if in_place:
        if apply:
            require(inspect(directory, spec, kit, publish=root) == (report, files), 'legacy project changed during migration')
            return compact_backup.begin(directory, root, report, files,
                check=lambda: inspect(directory, spec, kit) == (report, files))
        return dict(report, preview=True, backup='private installation', next='lsf migrate --in-place --apply')
    if apply:
        target = (destination or directory.with_name(directory.name + '-compact')).absolute()
        require(not target.is_relative_to(directory) and not target.is_relative_to(root),
                'choose a separate new project directory')
        require(inspect(directory, spec, kit, publish=root) == (report, files), 'legacy project changed during migration')
        if os.path.lexists(target):
            require(all(paths.read(target, name) == data for name, data in files.items()),
                    'destination changed, choose another directory')
            require(compact.resolve(target, root).identity == report['identity'], 'different destination inputs')
        else:
            compact.create(target, files)
    return dict(report, preview=not apply, next='lsf review in the new directory' if apply
                else 'review the proposed files, then use lsf migrate --apply')
