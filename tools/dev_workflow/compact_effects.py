"""Derive private effect requirements from native inspections. No provider authority."""
from __future__ import annotations

from dataclasses import replace
import re

from . import compact_project as project, compact_store as store, paths, state, transaction_profile as profiles
from .common import decode, digest, encode, identifier, members, require

RECORD = 'destinations.json'


def inspect(path, directory, kind):
    require(path is not None, f'provide --{kind}-inspection from latentd inspect-configured-{kind}-effects')
    path = paths.absolute(path.absolute())
    require(not path.is_relative_to(directory), 'keep operator inspections outside the project')
    raw = paths.read(path.parent, path.name, 262144)
    report = members(decode(raw), {'schemaVersion', 'adapters'})
    require(report['schemaVersion'] == f'latent.configured-{kind}-effect-inspection.v1'
            and isinstance(report['adapters'], list) and len(report['adapters']) == 1,
            f'provide one unambiguous inspected {kind} destination')
    row = report['adapters'][0]
    spec = row['profile']
    provider = identifier(spec['provider'])
    incarnation = row['configurationDigest'].removeprefix('sha256:') if kind == 'event' else row['endpointIncarnation']
    require(isinstance(incarnation, str) and re.fullmatch('[a-f0-9]{64}', incarnation),
            f'invalid {kind} provider incarnation')
    return raw, {'providerId': provider, 'providerIncarnation': incarnation}, spec['idempotency_profile']


def generate(view, profile):
    files = dict(view.files)
    descriptor = project.project.validate({**view.descriptor, 'transactionProfile': profile})
    metadata = profiles.inputs(descriptor, files['app/capsule-project.json'], files['app/transaction-binding.json'],
                               draft=files.get('app/' + profiles.DRAFT_SOURCE), initializing=True)
    for name, value in metadata.items():
        path = 'app/' + name
        require(name == profiles.DRAFT_SOURCE or path not in files, 'unexpected duplicate requirement')
        files[path] = value
    return replace(view, files=files, descriptor=descriptor)


def scope(view):
    return {'service': view.spec.service, 'selection': view.pins.manifest,
            'binding': digest(view.files['app/transaction-binding.json'])}


def selected(directory, root, view):
    home = store.project_home(root, directory)
    if not (home / RECORD).exists():
        return view
    record = state.load(home, RECORD)
    require(scope(view) == record['selection'], 'destination scope changed, reselect with lsf state effects')
    return generate(view, record['profile'])


def select(root, directory, args):
    from tools.stateful_reference_deployment import verify_effect_inspection
    from tools.transaction_guest_project import EVENT_REQUIREMENTS, HTTP_REQUIREMENTS
    spec, pins = project.manifest(directory)
    require(spec.template in ('transactional-aggregate', 'order-draft'),
            'choose the effectful aggregate or Order Draft, the counter is state-only')
    kit = project.Template.cached(root, spec, pins)
    record, authored = project.observe(directory, spec, pins, root)
    view = project.expand(spec, kit, authored)
    home = store.project_home(root, directory, create=args.apply)
    draft = spec.template == 'order-draft'
    if args.clear:
        require(not args.event_inspection and not args.http_inspection, 'clear or select destinations')
        if args.apply:
            with state.lock(home):
                (home / RECORD).unlink(missing_ok=True)
        return {'stage': 'cleared' if args.apply else 'clear preview', 'authorityInstalled': False,
                'next': 'Revoke any existing deployment grants separately.'}
    if not args.event_inspection and not args.http_inspection:
        require(not args.apply, 'inspect provider destinations before selecting them')
        active = state.load(home, RECORD) if (home / RECORD).exists() else {}
        require(not active or active['selection'] == scope(view), 'different destination scope')
        return {'stage': 'selected' if active else 'needs provider inspections',
                'service': spec.service, 'destinations': active.get('destinations', []),
                'next': 'lsf state effects --event-inspection EVENT' + (' --http-inspection HTTP' if draft else '')}
    require(bool(args.http_inspection) == draft, 'only Order Draft requires both HTTP and event inspections')
    candidates = {'event': inspect(args.event_inspection, directory, 'event')}
    policies = {'state': 'aggregate-state', 'staging': 'aggregate-stage', **profiles.runtime_policies(spec.language)}
    if draft:
        candidates['http'] = inspect(args.http_inspection, directory, 'http')
        profile = {'schemaVersion': profiles.DRAFT_PROFILE, 'draftId': spec.draft or 'demo', 'policies': policies,
                   'httpProfile': candidates['http'][2], 'eventProfile': candidates['event'][2]}
    else:
        profile = {'schemaVersion': 'latent.dev.transaction-profile.v1', 'policies': policies,
                   'idempotencyProfile': candidates['event'][2]}
    chosen = generate(view, profile)
    destinations = []
    for kind, (raw, target, _) in candidates.items():
        req = decode(chosen.files['app/' + (EVENT_REQUIREMENTS if kind == 'event' else HTTP_REQUIREMENTS)])
        try:
            verify_effect_inspection(kind, raw, target, req)
        except ValueError:
            require(False, 'destination does not match the transaction contract')
        limit = req['ceiling']
        destinations.append({'kind': kind, 'provider': target['providerId'], 'binding': req['binding'],
                             'incarnation': target['providerIncarnation'], 'attempts': limit['maximum_attempts'],
                             'ageMillis': limit['maximum_age_millis'], 'deduplication': req['protocol']})
    if args.apply:
        with state.lock(home):
            require(record == project.observe(directory, spec, pins, root)[0], 'project changed during destination selection')
            for kind, original in candidates.items():
                require(original == inspect(getattr(args, kind + '_inspection'), directory, kind),
                        'provider inspection changed')
            state.atomic(home, RECORD, {'selection': scope(view), 'profile': profile, 'destinations': destinations})
    return {'stage': 'selected' if args.apply else 'destination preview', 'service': spec.service,
            'authorityInstalled': False, 'deliveryEnabled': False, 'grants': sorted(policies.values()),
            'destinations': destinations, 'pending': ['signing', 'namespace', 'grants', 'dispatch'],
            'next': 'lsf build' if args.apply else 'repeat with --apply to pin these local requirements'}
