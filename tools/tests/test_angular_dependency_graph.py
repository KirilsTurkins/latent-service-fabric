"""Keep the renderer's exact Angular peer graph and update group coherent."""
import json
from pathlib import Path
import unittest
import tempfile

import yaml

from tools.phase3_security_artifacts import SecurityError
from tools.phase3_security_manual import validate_browser_build

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / 'examples/renderer-profile'


class AngularDependencyGraphTests(unittest.TestCase):
    def test_locked_angular_packages_preserve_the_exact_peer_release(self):
        manifest = json.loads((PROFILE / 'package.json').read_bytes())
        lock = json.loads((PROFILE / 'package-lock.json').read_bytes())
        dependencies = manifest['dependencies']
        profile = json.loads((PROFILE / 'profile.json').read_bytes())
        self.assertEqual(profile['angular'], dependencies['@angular/core'])
        angular = {name: version for name, version in dependencies.items()
                   if name.startswith('@angular/')}
        self.assertIn('@angular/core', angular)
        self.assertIn('@angular/compiler-cli', angular)
        self.assertEqual(len(set(angular.values())), 1,
                         'Angular framework packages have exact same-release peers')
        self.assertEqual(lock['packages']['']['dependencies'], dependencies)
        for name, version in angular.items():
            with self.subTest(package=name):
                self.assertRegex(version, r'^\d+\.\d+\.\d+$')
                selected = lock['packages']['node_modules/' + name]
                self.assertEqual(selected['version'], version)
                for peer, required in selected.get('peerDependencies', {}).items():
                    if not peer.startswith('@angular/'):
                        continue
                    installed = lock['packages'].get('node_modules/' + peer)
                    optional = selected.get('peerDependenciesMeta', {}).get(peer, {}).get('optional', False)
                    if installed is None and optional:
                        continue
                    self.assertIsNotNone(installed, peer)
                    self.assertEqual(installed['version'], required,
                                     f'{name} requires exact {peer}@{required}')

    def test_browser_build_receipt_uses_the_repository_pin(self):
        version = json.loads((PROFILE / 'package.json').read_bytes())['dependencies']['@angular/core']
        receipt = {'angular': version, 'built': True,
                   'transferredSecrets': False, 'sourceSeparated': True}
        validate_browser_build(receipt, ROOT)
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            manifest = repo / 'examples/renderer-profile/package.json'
            manifest.parent.mkdir(parents=True)
            # Synthetic subsequent patch proves this is not another hardcoded pin.
            next_version = version.rsplit('.', 1)[0] + '.' + str(int(version.rsplit('.', 1)[1]) + 1)
            manifest.write_text(json.dumps({'dependencies': {'@angular/core': next_version}}))
            validate_browser_build(dict(receipt, angular=next_version), repo)
            with self.assertRaisesRegex(SecurityError, '^browser-build-receipt$'):
                validate_browser_build(receipt, repo)

    def test_browser_build_receipt_rejects_mismatches_and_false_proofs(self):
        version = json.loads((PROFILE / 'package.json').read_bytes())['dependencies']['@angular/core']
        receipt = {'angular': version, 'built': True,
                   'transferredSecrets': False, 'sourceSeparated': True}
        mutations = [dict(receipt, angular='0.0.0'), dict(receipt, extra=True), None, []]
        for field in receipt:
            mutations.append({key: value for key, value in receipt.items() if key != field})
        for field in ('built', 'transferredSecrets', 'sourceSeparated'):
            for value in (not receipt[field], int(receipt[field]), str(receipt[field]), None):
                mutations.append(dict(receipt, **{field: value}))
        for mutated in mutations:
            with self.subTest(receipt=mutated):
                with self.assertRaisesRegex(SecurityError, '^browser-build-receipt$'):
                    validate_browser_build(mutated, ROOT)

    def test_browser_build_receipt_requires_an_exact_repository_release(self):
        receipt = {'angular': '22.2.6', 'built': True,
                   'transferredSecrets': False, 'sourceSeparated': True}
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            manifest = repo / 'examples/renderer-profile/package.json'
            manifest.parent.mkdir(parents=True)
            for version in ('^22.2.6', '~22.2.6', '22.2', 'latest', '22.2.6\n', None, 22):
                with self.subTest(version=version):
                    manifest.write_text(json.dumps({'dependencies': {'@angular/core': version}}))
                    with self.assertRaisesRegex(SecurityError, '^browser-angular-pin$'):
                        validate_browser_build(dict(receipt, angular=version), repo)
            for document in ({}, {'dependencies': {}}, {'dependencies': None}, []):
                with self.subTest(manifest=document):
                    manifest.write_text(json.dumps(document))
                    with self.assertRaisesRegex(SecurityError, '^browser-angular-pin$'):
                        validate_browser_build(receipt, repo)

    def test_dependabot_updates_the_angular_family_together(self):
        document = yaml.safe_load((ROOT / '.github/dependabot.yml').read_text())
        updates = [row for row in document['updates'] if row['package-ecosystem'] == 'npm'
                   and '/examples/renderer-profile' in row.get('directories', [row.get('directory')])]
        self.assertEqual(len(updates), 1)
        update = updates[0]
        self.assertEqual(update['target-branch'], 'development')
        self.assertEqual(update['groups']['angular-framework']['patterns'], ['@angular/*'])
        self.assertNotIn('exclude-patterns', update['groups']['angular-framework'])
        self.assertIn({'dependency-name': 'typescript', 'update-types': ['version-update:semver-major']},
                      update['ignore'])


if __name__ == '__main__':
    unittest.main()
