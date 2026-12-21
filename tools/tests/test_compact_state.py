"""State-only starters and named recovery through the real transaction protocol."""
from dataclasses import replace
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from tools import compact_budget
from tools.dev_workflow import (compact_model as model, compact_project as project, compact_session,
    compact_effects, compact_state, compact_cli, counter_transactions as commands, paths, policy_operations, state,
    transaction_profile)
from tools.dev_workflow.common import DevError, TRANSACTION_HOST_ABI, decode, encode
from tools.tests.test_compact_projects import selected, toolkit


class State(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / 'private'
        paths.new_directory(self.home)

    def test_six_private_adapters_carry_only_the_state_contract(self):
        for language in transaction_profile.SUPPORT:
            with self.subTest(language=language):
                slot, inventory, _ = toolkit(self.root, language, abi=TRANSACTION_HOST_ABI)
                spec = model.Spec('clicks', language, 'counter')
                kit = selected(slot, inventory, spec)
                checkout = kit.scaffold(spec)
                from tools.dev_workflow import shared_sources
                with patch.object(shared_sources.bundle, 'cached', return_value=inventory):
                    self.assertEqual(shared_sources.reference(self.home, kit.pins)['template'], 'transactional-aggregate')
                view = project.expand(spec, kit, checkout)
                metrics = compact_budget.measure(checkout, node_cases=len(view.cases))
                self.assertLessEqual(metrics['files'], 7)
                self.assertLess(metrics['bytes'], 4096)
                self.assertEqual(len(view.cases), 3)
                self.assertFalse(any(b'approved-event' in value for name, value in view.files.items()
                                     if name.startswith('app/src/')))
                self.assertNotIn(b'intents/staging', view.files['app/wit/world.wit'])
                self.assertIn(b'latent:state/key-value', view.files['app/wit/world.wit'])
                self.assertEqual(decode(view.files['app/capsule-project.json'])['limits']['effectCount'], 0)
                policies = transaction_profile.policies(view.descriptor)
                self.assertEqual(set(policies), {'state', *transaction_profile.SUPPORT[language]})
                self.assertEqual({row['transactionCommand']['expectedEffectCount'] for row in view.cases
                                  if 'transactionCommand' in row}, {0})
                with view.private(self.home) as directory:
                    self.assertFalse((directory / 'app/deferred-event-requirements.json').exists())
                wider = replace(spec, limits=(('effectCount', 1),))
                with self.assertRaisesRegex(DevError, 'dispatch'):
                    project.expand(wider, kit, {**checkout, model.MANIFEST: wider.render()})

    def test_authority_rotation_requires_unchanged_owned_document_and_expected_generation(self):
        identity = {'tenant': 'examples', 'recordKind': 'policy', 'id': 'local', 'generation': '2',
                    'revoked': False, 'contentDigest': 'sha256:' + '7' * 64}
        root = self.home / 'test-local'
        paths.new_directory(root)
        state.atomic(root, 'test-policy-receipts.json', {'policy:local': identity})
        old = {'rules': [{'publications': ['previous'], 'operations': ['get']}]}
        new = {'rules': [{'publications': ['current'], 'operations': ['get']}]}
        control, journal = Mock(), Mock()
        control.call.return_value = {'outcomeKnown': True, 'category': 'success',
                                    'data': {'policy': {**identity, 'document': old}}}
        journal.execute.return_value = {'category': 'success', 'outcomeKnown': True, 'data': {}}
        with self.assertRaises(DevError):
            policy_operations.apply(root, control, journal, 'local', 'policy', new)
        with self.assertRaises(DevError):
            policy_operations.apply(root, control, journal, 'local', 'policy',
                {'rules': [{'publications': ['current'], 'operations': ['put']}]}, prior_publication='previous')
        journal.execute.assert_not_called()
        policy_operations.apply(root, control, journal, 'local', 'policy', new, prior_publication='previous')
        self.assertEqual(journal.execute.call_args.args[1]['expectedGeneration'], '2')

    def test_unknown_update_response_never_replaces_the_pending_name(self):
        counter = object.__new__(compact_state.Counter)
        counter.home, counter.data = self.home, {}
        counter.item = {'build': {'recipe': 'recipe', 'source': 'source'}}
        counter.call = Mock(side_effect=DevError('lost', uncertain=True))
        request = {'method': 'add', 'name': 'first-sale'}
        with self.assertRaises(DevError):
            counter.execute_request(request)
        self.assertEqual(counter.item['original'], 'first-sale')
        with self.assertRaises(DevError):
            counter.execute_request(request)
        with self.assertRaises(DevError):
            counter.execute_request({'method': 'recover', 'name': 'other-sale'})
        counter.call.assert_called_once()
        counter.call = Mock(return_value={'operation': 'first-sale', 'disposition': 'committed'})
        counter.execute_request({'method': 'recover', 'name': 'first-sale'})
        self.assertNotIn('original', counter.item)
        self.assertEqual(counter.call.call_args.args[1]['counter']['method'], 'recover')

    def test_safe_defaults_and_no_cross_project_state_reassignment(self):
        parser = compact_cli.parser()
        self.assertFalse(parser.parse_args(['state', 'add', 'first-sale', '3']).apply)
        self.assertFalse(parser.parse_args(['state', 'remove']).apply)
        for key in ('../secret', 'another/project', 'Read Me', '-old', 'x' * 49):
            with self.assertRaises(DevError):
                commands.name(key)
        controller = SimpleNamespace(view=SimpleNamespace(spec=SimpleNamespace(template='counter')),
                                     installation={'receipt': 'new'})
        with self.assertRaisesRegex(DevError, 'retained state'):
            compact_session.Session.needs_fresh(controller, {'persistent': {'service': 'clicks'}, 'selection': 'old'})

    def test_existing_handler_and_authored_schema_survive_profile_change(self):
        spec = model.Spec('clicks', 'c')
        kit = selected(*toolkit(self.root / 'base')[:2], spec)
        original = kit.scaffold(spec)
        original['state.toml'] = (b'# portable counter layout\nversion = 1\nkey = "aggregate/count"\n'
                                  b'encoding = "unsigned-u64-little-endian"\n')
        directory = self.root / 'service'
        project.create(directory, original)
        slot, inventory, _ = toolkit(self.root / 'transaction', abi=TRANSACTION_HOST_ABI)
        args = SimpleNamespace(apply=False, schema='state.toml')
        def select(root, next_spec):
            return selected(slot, inventory, next_spec)
        with patch.object(compact_state.store, 'select', side_effect=select):
            preview = compact_state.enable(self.home, directory, args)
            self.assertFalse(preview['dispatch'])
            self.assertFalse((directory / 'counter').exists())
            args.apply = True
            compact_state.enable(self.home, directory, args)
        target, _ = project.manifest(directory)
        self.assertEqual((target.source, target.state_schema), ('counter', 'state.toml'))
        for name, raw in original.items():
            if name not in (model.MANIFEST, model.LOCK):
                self.assertEqual((directory / name).read_bytes(), raw)
        with patch.object(project.Template, 'cached', return_value=select(self.home, target)):
            view = project.resolve(directory, self.home)
            self.assertEqual(decode(view.files['app/state-schema.json'])['namespace'], 'counter-clicks')
            (directory / 'state.toml').write_bytes(original['state.toml'].replace(b'count"', b'other"'))
            with self.assertRaisesRegex(DevError, 'schema'):
                project.resolve(directory, self.home)

    def test_provider_selection_has_no_authority_and_never_touches_git_inputs(self):
        spec = model.Spec('order-draft-c-alice', 'c', 'order-draft', draft='alice')
        kit = selected(*toolkit(self.root / 'toolkit', abi=TRANSACTION_HOST_ABI)[:2], spec)
        directory = self.root / 'orders'
        original = kit.scaffold(spec)
        project.create(directory, original)
        args = SimpleNamespace(event_inspection=self.root / 'event', http_inspection=None, apply=False, clear=False)
        for kind, adapter, payload, prefix in (
            ('event', 'nats-jetstream-effect-v1', 'nats-event-value-v1', 'js-window-v1:'),
            ('http', 'qualified-http-effect-v1', 'http-body-value-v1', 'qualified-http-v1:')):
            profile = {'provider': 'staging-' + kind, 'adapter': adapter, 'intent_format': 1,
                       'payload_format': payload, 'idempotency_profile': prefix + 'c' * 64}
            record = {'profile': profile, 'configurationDigest': 'sha256:' + 'd' * 64,
                      'endpointIncarnation': 'a' * 64}
            (self.root / kind).write_bytes(encode({'schemaVersion':
                f'latent.configured-{kind}-effect-inspection.v1', 'adapters': [record]}))
        with patch.object(project.Template, 'cached', return_value=kit):
            with self.assertRaisesRegex(DevError, 'requires both'):
                compact_effects.select(self.home, directory, args)
            args.http_inspection = self.root / 'http'
            proposal = compact_effects.select(self.home, directory, args)
            self.assertFalse(proposal['authorityInstalled'] or proposal['deliveryEnabled'])
            args.apply = True
            applied = compact_effects.select(self.home, directory, args)
            self.assertEqual(applied['destinations'], proposal['destinations'])
            self.assertEqual([x['binding'] for x in applied['destinations']], ['draft-change', 'draft-http'])
            service = project.resolve(directory, self.home)
            self.assertIn('app/deferred-event-requirements.json', service.files)
            for case in service.cases:
                scope = case.get('transactionQuery') or case['transactionCommand']
                self.assertEqual((scope['namespace'], scope['entity'], scope['route']),
                                 ('order-drafts-alice', 'alice', 'order-draft-c-alice'))
            args.event_inspection = args.http_inspection = None
            args.clear = True
            compact_effects.select(self.home, directory, args)
            self.assertNotIn('app/deferred-event-requirements.json', project.resolve(directory, self.home).files)
        self.assertEqual({p.relative_to(directory).as_posix(): p.read_bytes() for p in directory.rglob('*')
                          if p.is_file()}, original)
