"""Preserve discovery and the suppression policy on the first release import."""
import unittest


class ReviewedImportTests(unittest.TestCase):
    def test_import_only_accepts_identical_reviewed_modules_and_preserves_release_discovery(self):
        from pathlib import Path
        import subprocess
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from tools.ci_python_policy import reviewed_import, verify_source_tree

        self.assertIsNone(reviewed_import('a' * 40))
        self.assertIsNone(reviewed_import('a1377b7e46139d70d00bd78dab039b16a7d0581f'))
        self.assertEqual(reviewed_import('0ad80497604b2815487e4e5c870aa8fa1f1a0a61'),
                         'a1377b7e46139d70d00bd78dab039b16a7d0581f')
        with TemporaryDirectory() as work:
            repo = Path(work)

            def commit():
                subprocess.run(['git', 'add', '.'], cwd=repo, check=True)
                subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                                'commit', '-qm', 'test selection'], cwd=repo, check=True)
                return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()

            subprocess.run(['git', 'init', '-q', work], check=True)
            folder = repo / 'tools/tests'
            folder.mkdir(parents=True)
            test = folder / 'test_demo.py'
            original = 'import unittest\nclass Cases(unittest.TestCase):\n def test_initial(self): pass\n'
            test.write_text(original)
            base = commit()
            reviewed = original + " @unittest.skipUnless(False, 'fixture')\n def test_native(self): pass\n"
            test.write_text(reviewed)
            anchor = commit()
            with self.assertRaisesRegex(ValueError, 'suppression'):
                verify_source_tree(repo, base)
            with patch('tools.ci_python_policy.reviewed_import', return_value=anchor):
                reference, observed = verify_source_tree(repo, base)
                self.assertEqual(reference['test_demo'].splitlines(), observed['test_demo'].splitlines())
                for source in (reviewed.replace('False', 'True'), reviewed + ' def test_extra(self): pass\n',
                               reviewed + " @unittest.skip('extra')\n def test_unrelated(self): pass\n"):
                    test.write_text(source)
                    with self.assertRaisesRegex(ValueError, 'suppression'):
                        verify_source_tree(repo, base)
                test.write_text(original + ' def test_normal(self): pass\n')
                verify_source_tree(repo, base)
            with patch('tools.ci_python_policy.reviewed_import', return_value='a' * 40):
                with self.assertRaisesRegex(ValueError, 'baseline-unavailable'):
                    verify_source_tree(repo, base)
            test.write_text(reviewed.replace('class Cases', 'class Renamed'))
            with patch('tools.ci_python_policy.reviewed_import', return_value=commit()):
                with self.assertRaisesRegex(ValueError, 'class-discovery-changed'):
                    verify_source_tree(repo, base)
