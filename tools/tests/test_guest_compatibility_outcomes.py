"""Validate and present original observations without invoking or retrying guests."""
import copy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import guest_compatibility as compatibility
from tools import guest_compatibility_context as context
from tools import guest_compatibility_outcomes as outcomes
from tools.dev_workflow.common import DevError, digest, encode


def selected():
    report = compatibility.report('java', digest(b'compiler inventory'), digest(b'component'),
        'lsf-host-abi-phase3-v4', [], [])
    return report, context.create(report, [], {'state': 'absent'})


def observation(reason=12, code='resource-exhausted'):
    return {'category': 'platform-failure', 'outcomeKnown': True, 'error': {'code': code,
        'message': 'private error', 'details': [{'kind': 'activation.diagnostic.v1',
        'fields': {'stage': '5', 'reason': str(reason)}}]},
        'data': {'payload': 'private source', 'consumption': {'cpuFuel': str(2**64 - 1), 'childCalls': 2}}}


def capture(*, bound=True):
    report, selected_context = selected()
    collector = outcomes.Capture(digest(b'frontend source'), report['componentDigest'], selected_context if bound else None)
    collector.observe('original-case', observation(), True)
    return collector.snapshot(), report, selected_context


def rehash(value):
    value['identity'] = digest(encode({key: item for key, item in value.items() if key != 'identity'}))
    return value


class OutcomeReader(unittest.TestCase):
    def test_rehashed_management_unavailable_reasons_refuse_hostile_JSON_types(self):
        for reason in ([], {}, None, 1, True):
            with self.subTest(reason=reason):
                value, report, selected_context = capture()
                value['cases'][0]['nodeDiagnostic'] = {'state': 'unavailable', 'reason': reason}
                rehash(value)
                with self.assertRaisesRegex(DevError, 'node-observation-unavailable'):
                    outcomes.read(encode(value), report=report, selected_context=selected_context)

    def test_retained_task_fact_does_not_rewrite_unrelated_terminal_cause_even_after_rehash(self):
        value, report, selected_context = capture()
        collector = outcomes.Capture(value['frontendSourceDigest'], report['componentDigest'], selected_context)
        original = observation(code='guest-trap')
        original['data']['resolvedRevision'] = {'releaseDigest': report['componentDigest']}
        original['error']['details'] = []
        collector.observe('caught-then-other-trap', original, True,
            expected_revision=original['data']['resolvedRevision'])
        tree = {'category': 'success', 'outcomeKnown': True, 'data': {'schemaVersion': 1,
            'historyAvailable': True, 'nodes': [{'activationId': 'original-activation',
            'targetService': 'examples/service', 'diagnosticIsTerminal': False,
            'diagnostic': {'schemaVersion': 1, 'stage': 5, 'reason': 17,
                'configuredBound': '16', 'calculatedRequirement': '17', 'message': 'private-payload'}}]}}
        collector.observe_node('caught-then-other-trap', tree, 'original-activation', 'examples/service')
        row = outcomes.read(encode(collector.snapshot()))['cases'][0]
        self.assertEqual((row['cause'], row['resourceDimension']), ('unknown', 'unknown'))
        self.assertEqual(row['nodeDiagnostic']['resourceDimension'], 'tasks')
        self.assertFalse(row['nodeDiagnostic']['terminal'])
        self.assertEqual(row['nodeDiagnostic']['implementationBinding'], 'unavailable')
        # Even a same-ID/service record purporting to name another revision
        # cannot bind this management API to the original implementation.
        tree['data']['nodes'][0]['resolvedRevision'] = {'releaseDigest': digest(b'another implementation')}
        retained = outcomes.node_observation(tree, 'original-activation', 'examples/service')
        self.assertEqual(retained, row['nodeDiagnostic'])
        forged = copy.deepcopy(retained); forged['implementationBinding'] = 'confirmed'
        with self.assertRaises(ValueError): outcomes.validate_node_observation(forged)
        self.assertNotIn('private-payload', encode(row).decode())
        changed = collector.snapshot(); changed['cases'][0]['cause'] = 'resource-exhausted'; rehash(changed)
        with self.assertRaisesRegex(DevError, 'cause-evidence'):
            outcomes.read(encode(changed))
        tree['data']['nodes'][0]['activationId'] = 'another-activation'
        self.assertEqual(outcomes.node_observation(tree, 'original-activation', 'examples/service'),
                         {'state': 'invalid-present'})

    def test_original_typed_bucket_observations_distinguish_bytes_counts_and_stack(self):
        for reason, dimension in ((17, 'tasks'), (18, 'queues'), (19, 'timers'),
            (20, 'executors'), (21, 'waits'), (22, 'results'), (23, 'native-owners'),
            (24, 'thread-total-starts'), (25, 'native-memory'), (26, 'guest-stack')):
            with self.subTest(reason=reason):
                projected = outcomes.original(observation(reason=reason))
                self.assertEqual(projected['resourceDimension'], dimension)
                self.assertEqual(projected['physicalRetirement'], 'unproven')
        self.assertEqual(outcomes.original(observation(reason=12))['resourceDimension'], 'unknown')

    def test_engine_classification_round_trips_without_inventing_cause_or_retirement(self):
        for language in compatibility.LANGUAGES:
            report = compatibility.report(language, digest(b'source'), digest(b'component'),
                'lsf-host-abi-phase3-v4', [], [])
            selected_context = context.create(report, [], {'state': 'absent'})
            collector = outcomes.Capture(digest(b'frontend'), report['componentDigest'], selected_context)
            result = observation(code='guest-trap')
            result['error']['details'] = [
                {'kind': 'activation.guest-trap', 'fields': {'code': 'guest-trap'}},
                {'kind': 'activation.guest-trap-kind', 'fields': {'kind': 'stack-overflow'}}]
            collector.observe('stack-limit', result, True)
            value = outcomes.read(encode(collector.snapshot()), report=report, selected_context=selected_context)
            row = value['cases'][0]
            self.assertEqual(row['guestTrapKind'], 'stack-overflow')
            self.assertEqual((row['cause'], row['resourceDimension'], row['physicalRetirement']),
                ('unknown', 'unknown', 'unproven'))
            self.assertIn('Observed engine trap kind stack-overflow.', outcomes.present(value))
            self.assertEqual((value['libraryReachability'], value['retrySafety']), ('unknown', 'unknown'))
            for changes in ({'guestTrapKind': 'private-token'}, {'guestTrapKind': 'runtime-error'},
                            {'guestRuntimePhase': 'instantiate'}, {'guestRuntimePhase': None},
                            {'trapKindUnavailable': True}, {'guestTrapKind': ['stack-overflow']}):
                changed = copy.deepcopy(value); changed['cases'][0].update(changes); rehash(changed)
                with self.subTest(language=language, changes=changes), self.assertRaisesRegex(DevError, 'trap-kind-evidence'):
                    outcomes.read(encode(changed))

    def test_root_retirement_count_survives_management_projection(self):
        fields = {'stage': '7', 'reason': '27', 'configured_bound': '0', 'calculated_requirement': '3'}
        result = observation(code='guest-trap')
        result['error']['details'][0]['fields'] = fields
        row = outcomes.original(result)
        self.assertEqual(row['activationDiagnostic'], {'state': 'observed', 'fields': fields})
        self.assertEqual(row['resourceDimension'], 'runtime-owners')
        self.assertEqual(row['errorCode'], 'guest-trap')
        self.assertEqual(row['cause'], 'unknown')
        report, selected_context = selected()
        capture = outcomes.Capture(digest(b'frontend'), report['componentDigest'], selected_context)
        result['data']['resolvedRevision'] = {'releaseDigest': report['componentDigest']}
        capture.observe('original-root', result, True, expected_revision=result['data']['resolvedRevision'])
        readout = outcomes.present(outcomes.read(encode(capture.snapshot())))
        self.assertIn('runtime-owners-outstanding', readout)
        self.assertIn('calculated_requirement 3', readout)
        tree = {'category': 'success', 'outcomeKnown': True, 'data': {'schemaVersion': 1,
            'historyAvailable': True, 'nodes': [{'activationId': 'original-root', 'targetService': 'caller',
            'diagnosticIsTerminal': True, 'diagnostic': {'schemaVersion': 1, 'stage': 7, 'reason': 27,
            'configuredBound': '0', 'calculatedRequirement': '3'}}]}}
        node = outcomes.node_observation(tree, 'original-root', 'caller')
        self.assertEqual(node['fields'], fields)
        self.assertTrue(node['terminal'])
        self.assertEqual(node['resourceDimension'], 'runtime-owners')
        self.assertNotIn('outstandingOwners', node)
        counts = dict(tasks=1, executors=0, queuedWork=0, waits=1, timers=0, results=0, native=1)
        raw = tree['data']['nodes'][0]['diagnostic']
        raw['outstandingOwners'] = dict(counts)
        capture.observe_node('original-root', tree, 'original-root', 'caller')
        receipt = outcomes.read(encode(capture.snapshot()), report=report, selected_context=selected_context)
        retained = receipt['cases'][0]['nodeDiagnostic']
        self.assertEqual(retained['outstandingOwners'], counts)
        self.assertEqual(receipt['cases'][0]['physicalRetirement'], 'unproven')
        self.assertIn('tasks 1, waits 1, native 1', outcomes.present(receipt))
        self.assertEqual(outcomes.node_observation(tree, 'different-root', 'caller'), {'state': 'invalid-present'})
        self.assertEqual(outcomes.node_observation(tree, 'original-root', 'another-service'), {'state': 'invalid-present'})
        for invalid in (None, {}, {**counts, 'tasks': True}, {**counts, 'tasks': '1'},
                        {**counts, 'timers': -1}, {**counts, 'queuedWork': 8193},
                        {**counts, 'results': 1}, {**counts, 'unknown': 0}):
            with self.subTest(counts=invalid):
                raw['outstandingOwners'] = invalid
                self.assertEqual(outcomes.node_observation(tree, 'original-root', 'caller'), {'state': 'invalid-present'})
                with self.assertRaisesRegex(ValueError, 'runtime-owner-counts'):
                    outcomes.validate_node_observation({**retained, 'outstandingOwners': invalid})
        raw.update(stage=5, reason=17, outstandingOwners=counts)
        self.assertEqual(outcomes.node_observation(tree, 'original-root', 'caller'), {'state': 'invalid-present'})
        for change in ({'stage': '5'}, {'configured_bound': '1'}, {'calculated_requirement': '0'},
                       {'calculated_requirement': '8193'}, {'fixed_bytes': '1'}):
            detail = {'kind': 'activation.diagnostic.v1', 'fields': {**fields, **change}}
            self.assertEqual(outcomes.diagnostic({'details': [detail]}), {'state': 'invalid-present'})

    def test_observed_lifecycle_disposition_round_trips_for_every_language_without_cause_claims(self):
        for language in compatibility.LANGUAGES:
            with self.subTest(language=language):
                report = compatibility.report(language, digest(b'source'), digest(b'component'),
                    'lsf-host-abi-phase3-v4', [], [])
                selected_context = context.create(report, [], {'state': 'absent'})
                collector = outcomes.Capture(digest(b'frontend'), report['componentDigest'], selected_context)
                result = observation(code='guest-trap')
                result['error']['details'] = [{'kind': 'activation.guest-trap',
                    'fields': {'code': 'runtime-lifecycle-unproven', 'cell_id': 'private-cell'}}]
                original = copy.deepcopy(result)
                collector.observe('lifecycle-refusal', result, True)
                value = outcomes.read(encode(collector.snapshot()), report=report, selected_context=selected_context)
                row = value['cases'][0]
                self.assertEqual(row['guestTrapCode'], 'runtime-lifecycle-unproven')
                self.assertEqual((row['cause'], row['resourceDimension'], row['physicalRetirement']),
                                 ('unknown', 'unknown', 'unproven'))
                self.assertEqual((value['libraryReachability'], value['workerDrain'], value['retrySafety']),
                                 ('unknown', 'unproven', 'unknown'))
                self.assertIn('runtime disposition runtime-lifecycle-unproven', outcomes.present(value))
                self.assertNotIn('private-', encode(value).decode())
                self.assertEqual(result, original)

    def test_lifecycle_disposition_cannot_certify_a_cause_or_accept_unknown_tokens(self):
        report, selected_context = selected()
        collector = outcomes.Capture(digest(b'frontend'), report['componentDigest'], selected_context)
        result = observation(code='guest-trap')
        detail = {'kind': 'activation.guest-trap', 'fields': {'code': 'runtime-lifecycle-unproven'}}
        result['error']['details'] = [detail]
        collector.observe('lifecycle-refusal', result, True)
        value = collector.snapshot()
        for field, claim in (('cause', 'lifecycle-unproven'), ('resourceDimension', 'timers'),
                             ('physicalRetirement', 'reaped'), ('guestTrapCode', 'private-token')):
            changed = copy.deepcopy(value); changed['cases'][0][field] = claim; rehash(changed)
            with self.subTest(field=field), self.assertRaises(DevError): outcomes.validate(changed)
        for details in ([detail, detail], [detail] * 17,
                        [{'kind': 'activation.guest-trap', 'fields': {'code': 'private-token'}}]):
            result['error']['details'] = details
            projected = outcomes.original(result)
            self.assertNotIn('guestTrapCode', projected)
            self.assertTrue(projected['trapDetailsUnavailable'])
            self.assertEqual((projected['cause'], projected['resourceDimension']), ('unknown', 'unknown'))
            self.assertNotIn('private-token', encode(projected).decode())

    def test_round_trip_binds_component_report_context_and_distinct_frontend_source(self):
        value, report, selected_context = capture()
        self.assertEqual(outcomes.read(encode(value), report=report, selected_context=selected_context), value)
        self.assertNotEqual(value['frontendSourceDigest'], value['compatibilitySourceDigest'])
        self.assertEqual(value['cases'][0]['consumption'], {'cpuFuel': str(2**64 - 1), 'childCalls': '2'})

    def test_node_resource_exhaustion_preserves_unknown_dimension_and_retirement(self):
        value, _, _ = capture()
        row = value['cases'][0]
        self.assertEqual((row['cause'], row['resourceDimension'], row['physicalRetirement']),
                         ('resource-exhausted', 'unknown', 'unproven'))
        self.assertNotIn('private', encode(value).decode())

    def test_stale_component_report_and_runtime_context_cannot_borrow_outcomes(self):
        value, report, selected_context = capture()
        wrong_report = compatibility.report('java', digest(b'other source'), report['componentDigest'],
            report['runtimeProfile'], [], [])
        wrong_component = compatibility.report('java', report['sourceDigest'], digest(b'other component'),
            report['runtimeProfile'], [], [])
        wrong_context = context.create(report, [context.material('compiler', 'other', digest(b'other compiler'))], {'state': 'absent'})
        for bindings in ({'report': wrong_report}, {'report': wrong_component}, {'selected_context': wrong_context}):
            with self.subTest(bindings=bindings), self.assertRaisesRegex(DevError, 'stale-'):
                outcomes.validate(value, **bindings)

    def test_absent_and_invalid_context_remain_visible_without_invented_links(self):
        value, report, selected_context = capture(bound=False)
        self.assertEqual(outcomes.read(encode(value), report=report, selected_context=selected_context)['contextState'], 'absent')
        value['contextState'] = 'invalid-present'; rehash(value)
        self.assertEqual(outcomes.read(encode(value))['contextState'], 'invalid-present')
        value['contextIdentity'] = digest(b'invented'); rehash(value)
        with self.assertRaisesRegex(DevError, 'context-links'): outcomes.validate(value)

    def test_rehashed_cause_or_dimension_cannot_disagree_with_numeric_evidence(self):
        value, _, _ = capture()
        for field, claim in (('cause', 'denied-grant'), ('resourceDimension', 'timers')):
            changed = copy.deepcopy(value); changed['cases'][0][field] = claim; rehash(changed)
            with self.subTest(field=field), self.assertRaisesRegex(DevError, 'cause-evidence'):
                outcomes.validate(changed)

    def test_rehashed_support_retirement_and_retry_claims_are_rejected(self):
        value, _, _ = capture()
        for field, claim in (('authority', 'granted'), ('workerDrain', 'complete'), ('retrySafety', 'safe'),
                             ('libraryReachability', 'proven'), ('initialization', 'executed')):
            changed = copy.deepcopy(value); changed[field] = claim; rehash(changed)
            with self.subTest(field=field), self.assertRaisesRegex(DevError, 'cannot-certify'):
                outcomes.validate(changed)
        value['cases'][0]['physicalRetirement'] = 'reaped'; rehash(value)
        with self.assertRaisesRegex(DevError, 'retirement-evidence'): outcomes.validate(value)

    def test_hostile_or_malformed_row_fields_fail_closed(self):
        value, _, _ = capture()
        for field, hostile in (('rawMessage', 'private payload'), ('case', '/home/private'),
            ('errorCode', 'private-code'), ('consumption', {'cpuFuel': None}),
            ('consumption', {'childCalls': str(2**32)}), ('targetMatches', 'true'),
            ('activationDiagnostic', {'state': 'observed', 'fields': {'stage': '5', 'reason': '17'}}),
            ('activationDiagnostic', {'state': 'absent', 'fields': {}}),
            ('invalidConsumptionFields', ['cpuFuel']), ('guestTrapCode', 'guest-runtime-error'),
            ('admissionCurrentnessReason', 'private-reason')):
            changed = copy.deepcopy(value); changed['cases'][0][field] = hostile; rehash(changed)
            with self.subTest(field=field, hostile=hostile), self.assertRaises(DevError): outcomes.validate(changed)

    def test_reader_bounds_duplicates_and_unbound_identity_fail_closed(self):
        value, _, _ = capture()
        for raw in (b'x' * (outcomes.MAX_BYTES + 1), b'{"schemaVersion":1,"schemaVersion":2}'):
            with self.assertRaises(DevError): outcomes.read(raw)
        value['omittedCases'] = 2
        with self.assertRaisesRegex(DevError, 'identity-or-size'): outcomes.validate(value)
        value['cases'] *= 129; rehash(value)
        with self.assertRaisesRegex(DevError, 'case-limit'): outcomes.validate(value)

    def test_all_original_projection_shapes_round_trip_without_enriching_results(self):
        report, selected_context = selected()
        collector = outcomes.Capture(digest(b'frontend'), report['componentDigest'], selected_context)
        inputs = [None, {}, {'error': {'code': 'private-code'}}, observation(9), observation(10), observation(11),
                  observation(15, 'cancelled'), observation(12, 'guest-trap')]
        inputs[-1]['error']['details'].append({'kind': 'activation.guest-trap', 'fields': {'code': 'guest-runtime-error'}})
        inputs[-1]['error']['details'].append({'kind': 'admission.currentness', 'fields': {'reason': 'admission-owner-retired'}})
        before = copy.deepcopy(inputs)
        for index, row in enumerate(inputs): collector.observe(f'case-{index}', row, False)
        self.assertEqual(outcomes.read(encode(collector.snapshot()))['cases'][3]['cause'], 'unknown')
        self.assertEqual(inputs, before)


class OutcomePresentation(unittest.TestCase):
    def test_presentation_names_observed_failures_and_omissions_without_success_claims(self):
        value, _, _ = capture()
        value['omittedCases'] = 3; value['cases'][0]['targetMatches'] = False; rehash(value)
        text = outcomes.present(value)
        self.assertIn('cause resource-exhausted', text)
        self.assertIn('observations omitted: 3', text)
        self.assertIn('target differs', text)
        self.assertIn('physical retirement is unproven', text)
        self.assertNotIn('private', text)

    def test_cli_validates_all_sidecars_before_printing_any_output(self):
        value, report, selected_context = capture()
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            for name, item in (('report', report), ('context', selected_context), ('outcomes', value)):
                (output / name).write_bytes(encode(item))
            arguments = ['compatibility', str(output / 'report'), '--context', str(output / 'context'),
                         '--outcomes', str(output / 'outcomes')]
            with patch('sys.argv', arguments), patch('sys.stdout', new_callable=io.StringIO) as stdout:
                self.assertEqual(compatibility.main(), 0)
                self.assertIn('original-case: cause resource-exhausted', stdout.getvalue())
            value['componentDigest'] = digest(b'other component'); rehash(value)
            (output / 'outcomes').write_bytes(encode(value))
            with patch('sys.argv', arguments), patch('sys.stdout', new_callable=io.StringIO) as stdout:
                with self.assertRaisesRegex(DevError, 'stale-component'): compatibility.main()
                self.assertEqual(stdout.getvalue(), '')

    def test_json_output_cannot_silently_ignore_requested_outcome_observations(self):
        with patch('sys.argv', ['compatibility', 'unused', '--json', '--outcomes', 'unused']):
            with self.assertRaisesRegex(DevError, 'requires-text'): compatibility.main()


class NodeDiagnosticPresentation(unittest.TestCase):
    def test_display_labels_match_the_producer_owned_numeric_vocabulary(self):
        import re
        source = (Path(__file__).resolve().parents[2] / 'crates/latent-core/src/diagnostic.rs').read_text()
        for field, owner in (('stage', 'DiagnosticStage'), ('reason', 'DiagnosticReason'),
                             ('profile', 'DiagnosticProfile')):
            body = re.search(r'vocabulary!\(' + owner + r' \{(.*?)\}\);', source, re.S).group(1)
            expected = {int(number): re.sub(r'(?<!^)(?=[A-Z])', '-', name).lower()
                        for name, number in re.findall(r'([A-Za-z][A-Za-z0-9]+)\s*=\s*([0-9]+)', body)}
            self.assertEqual(outcomes.DIAGNOSTIC_LABELS[field], expected)

    def test_all_closed_labels_present_original_observations_for_every_language(self):
        for language in compatibility.LANGUAGES:
            report = compatibility.report(language, digest(b'source'), digest(b'component'),
                'lsf-host-abi-phase3-v4', [], [])
            for field, vocabulary in outcomes.DIAGNOSTIC_LABELS.items():
                for number, label in vocabulary.items():
                    with self.subTest(language=language, field=field, number=number):
                        collector = outcomes.Capture(digest(b'frontend'), report['componentDigest'])
                        result = observation(4, 'failed-precondition')
                        fields = result['error']['details'][0]['fields']
                        fields[field] = str(number)
                        if field == 'reason' and label == 'runtime-owners-outstanding':
                            fields.update(stage='7', configured_bound='0', calculated_requirement='1')
                        original = copy.deepcopy(result)
                        collector.observe('original-diagnostic', result, True)
                        value = outcomes.read(encode(collector.snapshot()), report=report)
                        text = outcomes.present(value)
                        self.assertIn(f'{field} {label} ({number})', text)
                        self.assertIn('Observed node diagnostic:', text)
                        self.assertNotIn('private', text)
                        self.assertEqual(result, original)
                        self.assertEqual((value['authority'], value['libraryReachability'],
                            value['workerDrain'], value['retrySafety']), ('none', 'unknown', 'unproven', 'unknown'))

    def test_numeric_measurements_preserve_zero_maximum_and_unknown_dimensions(self):
        collector = outcomes.Capture(digest(b'frontend'), digest(b'component'))
        result = observation(1, 'resource-exhausted')
        result['error']['details'][0]['fields'].update(profile='1', profile_digest='a'*64,
            configured_bound='0', calculated_requirement=str(2**64-1), fixed_bytes='3',
            lifting_fuel='4', lift_multiplier='5')
        collector.observe('allocation', result, False)
        value = outcomes.read(encode(collector.snapshot()))
        row, text = value['cases'][0], outcomes.present(value)
        self.assertIn('Observed node measurements: configured_bound 0; calculated_requirement '
            '18446744073709551615; fixed_bytes 3; lifting_fuel 4; lift_multiplier 5.', text)
        self.assertIn('profile wasmtime-service-values-v1 (1)', text)
        self.assertEqual((row['cause'], row['resourceDimension'], row['physicalRetirement']),
                         ('unknown', 'unknown', 'unproven'))
        self.assertNotIn('private', text)

    def test_absent_measurements_are_not_invented_and_missing_diagnostics_stay_distinct(self):
        unknown_reason = '65535'
        for fields in (None, {'stage': '3', 'reason': '4'}, {'stage': '3', 'reason': unknown_reason}):
            with self.subTest(fields=fields):
                result = observation()
                result['error']['details'] = ([] if fields is None else
                    [{'kind': 'activation.diagnostic.v1', 'fields': fields}])
                collector = outcomes.Capture(digest(b'frontend'), digest(b'component'))
                collector.observe('original', result, True)
                value = outcomes.read(encode(collector.snapshot()))
                text = outcomes.present(value)
                self.assertNotIn('Observed node measurements:', text)
                self.assertNotIn('profile wasmtime', text)
                self.assertEqual(value['cases'][0]['cause'], 'unknown')
                expected = ('Node diagnostic: absent.' if fields is None else
                    'Node diagnostic: invalid-present.' if fields['reason'] == unknown_reason else
                    'reason unsupported-engine-profile (4)')
                self.assertIn(expected, text)

    def test_malformed_unknown_duplicate_and_private_details_supply_no_labels(self):
        valid = {'kind': 'activation.diagnostic.v1', 'fields': {'stage': '3', 'reason': '4'}}
        malformed = [dict(valid, fields={**valid['fields'], name: value}) for name, value in (
            ('stage', '9'), ('reason', '65535'), ('profile', '3'), ('stage', '03'),
            ('configured_bound', str(2**64)), ('fixed_bytes', True), ('lifting_fuel', '-1'),
            ('profile_digest', 'private-key'), ('private-path', '/home/private'))]
        for details in ([[item] for item in malformed] + [[valid, valid], [valid]*17]):
            with self.subTest(details=details):
                collector = outcomes.Capture(digest(b'frontend'), digest(b'component'))
                result = observation(); result['error']['details'] = details
                collector.observe('original', result, True)
                value = outcomes.read(encode(collector.snapshot()))
                text = outcomes.present(value)
                self.assertIn('Node diagnostic: invalid-present.', text)
                self.assertNotIn('Observed node diagnostic:', text)
                self.assertNotIn('Observed node measurements:', text)
                self.assertNotIn('private', text)
                self.assertEqual((value['cases'][0]['cause'], value['cases'][0]['resourceDimension']),
                                 ('unknown', 'unknown'))


if __name__ == '__main__': unittest.main()
