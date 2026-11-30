from pathlib import Path
import hashlib

path = Path('tools/tests/test_java_scratch_wiring.py')
source = path.read_text()
assert hashlib.sha1(b'blob ' + str(len(source.encode())).encode() + b'\0' + source.encode()).hexdigest() == '784ccfb76e7a144d32481f4ed462998cb91773c4'
helper = '''

def historical_published_http_evidence(test, retained):
    """Remove only the reviewed failure receipts from the historical view."""
    retained = copy.deepcopy(retained)
    paths = retained['with']['path'].splitlines(keepends=True)
    additions = [
        '${{ runner.temp }}/java-published-http/campaign/' + owner + '/' + name + '\\n'
        for owner in ('http-request/provider', 'webb-node')
        for name in ('FAILED.json', 'controls/[0-9][0-9][0-9].json',
                     'controls/timing-[0-9][0-9][0-9].json',
                     'controls/unexpected-control-diagnostics.json')
    ]
    for path in additions:
        test.assertEqual(paths.count(path), 1,
                         'historical-published-http-exact-failure-evidence-required')
        paths.remove(path)
    retained['with']['path'] = ''.join(paths)
    return retained
'''
anchor = '\n\ndef original_compiler_parent(test, parent, *, historical_security=True):'
assert source.count(anchor) == 1
source = source.replace(anchor, helper + anchor)
anchor = "    final_import = '${{ runner.temp }}/java-standard-timers/final-import/**'"
assert source.count(anchor) == 1
source = source.replace(anchor, "    previous = historical_published_http_evidence(test, retained)\n    steps[steps.index(retained)] = previous\n    retained = previous\n" + anchor)
tests = '''
    def test_failure_evidence_projection_keeps_all_other_paths_and_upload_fields(self):
        parent = model()['jobs']['compiler-component']
        retained = next(step for step in parent['steps'] if step.get('name') ==
                        'Retain diagnostics, generated source and component candidates')
        original = copy.deepcopy(retained)
        projected = historical_published_http_evidence(self, retained)
        self.assertEqual(retained, original, 'projection must not mutate the real workflow')
        self.assertEqual({key: value for key, value in projected.items() if key != 'with'},
                         {key: value for key, value in original.items() if key != 'with'})
        self.assertEqual({key: value for key, value in projected['with'].items() if key != 'path'},
                         {key: value for key, value in original['with'].items() if key != 'path'})
        for owner in ('http-request/provider', 'webb-node'):
            prefix = '${{ runner.temp }}/java-published-http/campaign/' + owner + '/'
            for name in ('qualification.json', 'after-*.json', 'controls/standard-*.json'):
                self.assertIn(prefix + name + '\\n', projected['with']['path'])
        removed = [line for line in original['with']['path'].splitlines()
                   if line not in projected['with']['path'].splitlines()]
        self.assertEqual(len(removed), 8)

    def test_failure_evidence_projection_refuses_missing_duplicate_or_widened_receipts(self):
        retained = next(step for step in model()['jobs']['compiler-component']['steps']
                        if step.get('name') == 'Retain diagnostics, generated source and component candidates')
        for owner in ('http-request/provider', 'webb-node'):
            for name in ('FAILED.json', 'controls/[0-9][0-9][0-9].json',
                         'controls/timing-[0-9][0-9][0-9].json',
                         'controls/unexpected-control-diagnostics.json'):
                path = '${{ runner.temp }}/java-published-http/campaign/' + owner + '/' + name + '\\n'
                for replacement in ('', path + path, path.replace(name, '**')):
                    with self.subTest(owner=owner, name=name, replacement=replacement):
                        changed = copy.deepcopy(retained)
                        changed['with']['path'] = changed['with']['path'].replace(path, replacement, 1)
                        with self.assertRaisesRegex(AssertionError, 'exact-failure-evidence-required'):
                            historical_published_http_evidence(self, changed)

    def test_failure_evidence_projection_does_not_hide_unreviewed_workflow_changes(self):
        parent = model()['jobs']['compiler-component']
        baseline = original_compiler_parent(self, parent)
        for mutation in ('private-path', 'removed-path', 'condition', 'action', 'command'):
            with self.subTest(mutation=mutation):
                changed = copy.deepcopy(parent)
                retained = next(step for step in changed['steps'] if step.get('name') ==
                                'Retain diagnostics, generated source and component candidates')
                if mutation == 'private-path':
                    retained['with']['path'] += '${{ runner.temp }}/java-published-http/campaign/**\\n'
                elif mutation == 'removed-path':
                    retained['with']['path'] = retained['with']['path'].replace(
                        '${{ runner.temp }}/java-published-http/campaign/webb-node/qualification.json\\n', '', 1)
                elif mutation == 'condition':
                    retained['if'] = 'success()'
                elif mutation == 'action':
                    retained['uses'] = 'unreviewed/upload-artifact@' + '0' * 40
                else:
                    step = next(step for step in changed['steps'] if step.get('name') ==
                                'Qualify standalone Java projects, nine SDK components, signed node and printed guide')
                    step['run'] += '\\necho changed\\n'
                # Other exact guards may refuse the change even before the
                # historical comparison; neither route may silently erase it.
                try:
                    projected = original_compiler_parent(self, changed)
                except AssertionError:
                    continue
                self.assertNotEqual(projected, baseline)

'''
anchor = 'class JavaScratchWiring(unittest.TestCase):\n'
assert source.count(anchor) == 1
path.write_text(source.replace(anchor, anchor + tests))
print(path)
