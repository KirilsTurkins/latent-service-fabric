import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import prepare_packaged_library_fixture as fixtures


class PackagedLibraryFixtureTests(unittest.TestCase):
    def test_published_workloads_reproduce_the_signed_request_payloads(self):
        record = json.loads((fixtures.FIXTURES.parents[2] /
            'docs/testing/evidence/packaged-language-library-workflows-2026-12-03.json').read_bytes())
        for language in fixtures.LANGUAGES:
            directory = fixtures.FIXTURES / language
            plan = json.loads((directory / 'fixture.json').read_bytes())
            scenarios = json.loads((directory / 'scenarios.json').read_bytes())['scenarios']
            observation = record['releasedApplications'][language]
            with self.subTest(language=language):
                entry = directory / Path(plan['entry']).name
                self.assertEqual('sha256:' + hashlib.sha256(entry.read_bytes()).hexdigest(), observation['entryPoint'])
                self.assertEqual(plan['upstream']['revision'], observation['library']['revision'])
                self.assertEqual(len(plan['files']), observation['unmodifiedSourceFiles'])
                selected = observation['observations'].get('expanded', observation['observations']['original'])
                self.assertEqual([x['id'] for x in scenarios], [x['id'] for x in selected['scenarios']])
                for scenario, receipt in zip(scenarios, selected['scenarios']):
                    raw = json.dumps(plan['payloads'][scenario['input']], ensure_ascii=False,
                                     separators=(',', ':')).encode()
                    self.assertEqual('sha256:' + hashlib.sha256(raw).hexdigest(), receipt['inputSha256'])
                    self.assertEqual(scenario['expect']['category'], receipt['category'])

    def test_existing_template_is_preserved_and_changed_upstream_never_creates_a_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            template = root / 'template'
            (template / 'app/src').mkdir(parents=True)
            (template / 'tests').mkdir()
            (template / 'latent.project.json').write_text('{"language":"c","service":"examples/my-greeting"}')
            (template / 'app/src/main.c').write_bytes(b'original')
            folder = root / 'fixtures/c'
            folder.mkdir(parents=True)
            (folder / 'main.c').write_bytes(b'project entry')
            (folder / 'scenarios.json').write_bytes(b'{"scenarios":[]}')
            source = root / 'upstream'
            source.mkdir()
            header = source / 'json.h'
            header.write_bytes(b'original upstream')
            plan = {'entry': 'main.c', 'payloads': {'tests/input.json': ['Zoë']}, 'files': {
                'json.h': {'target': 'third_party/json.h', 'sha256': hashlib.sha256(header.read_bytes()).hexdigest()}}}
            (folder / 'fixture.json').write_text(json.dumps(plan))
            with patch.object(fixtures, 'FIXTURES', folder.parent):
                result = fixtures.prepare('c', template, source, root / 'prepared')
                self.assertEqual((result / 'app/src/third_party/json.h').read_bytes(), header.read_bytes())
                self.assertEqual((result / 'app/src/main.c').read_bytes(), b'project entry')
                self.assertEqual((template / 'app/src/main.c').read_bytes(), b'original')
                self.assertEqual(json.loads((result / 'tests/input.json').read_bytes()), ['Zoë'])
                with self.assertRaisesRegex(ValueError, 'output must be new'):
                    fixtures.prepare('c', template, source, result)
                header.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'upstream source digest differs'):
                    fixtures.prepare('c', template, source, root / 'changed')
                self.assertFalse((root / 'changed').exists())
