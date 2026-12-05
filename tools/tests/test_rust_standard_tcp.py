"""Ordinary dependency code and the selected component contract stay independently typed."""
from pathlib import Path
import tempfile
import unittest

from tools import rust_capsule_project as project, rust_standard_logging_inputs as profiles
from tools import rust_standard_tcp as tcp


class RustStandardTcp(unittest.TestCase):
    def test_all_new_profile_templates_declare_original_authority_and_suspendable_exports(self):
        with tempfile.TemporaryDirectory() as work:
            for template in project.AUTHORING_TEMPLATES:
                with self.subTest(template=template):
                    ordinary = project.create(Path(work) / (template + '-ordinary'), template)
                    selected = project.create(Path(work) / (template + '-tcp'), template, runtime_profile=profiles.TCP)
                    original = (ordinary / 'wit/world.wit').read_text()
                    world = (selected / 'wit/world.wit').read_text()
                    self.assertNotIn(tcp.CAPABILITY, original)
                    self.assertEqual(world.count('import ' + tcp.CAPABILITY + ';'), 1)
                    self.assertNotIn(': func(', world)
                    self.assertEqual((selected / 'wit/deps/network/package.wit').read_bytes(),
                                     (project.ROOT / 'wit/platform/network/package.wit').read_bytes())
                    manifest = project.read_json(selected / 'capsule-project.json')
                    self.assertEqual(manifest['runtimeProfile'], profiles.TCP)
                    binding = (selected / 'src/lib.rs').read_text()
                    self.assertIn('async fn ', binding)
                    self.assertIn('latent_guest::bindings::streams', binding)

    def test_changed_upstream_std_network_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'upstream-preimage'):
            tcp.overlay({tcp.ORIGINAL: b'unknown upstream fallback'}, {tcp.PAL: b'ignored'})
