"""Keep the renderer's exact Angular peer graph and update group coherent."""
import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / 'examples/renderer-profile'


class AngularDependencyGraphTests(unittest.TestCase):
    def test_locked_angular_packages_preserve_the_exact_peer_release(self):
        manifest = json.loads((PROFILE / 'package.json').read_bytes())
        lock = json.loads((PROFILE / 'package-lock.json').read_bytes())
        profile = json.loads((PROFILE / 'profile.json').read_bytes())
        dependencies = manifest['dependencies']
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
