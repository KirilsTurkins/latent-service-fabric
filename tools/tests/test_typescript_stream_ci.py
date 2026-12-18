import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.typescript_guest.stream_ci import selected


class SocketProgrammeSelectionTests(unittest.TestCase):
    def test_only_socket_changes_with_the_compiled_source_tree_reuse_the_engine(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            env = dict(os.environ, GIT_AUTHOR_NAME='SDK', GIT_AUTHOR_EMAIL='sdk@example.invalid',
                       GIT_COMMITTER_NAME='SDK', GIT_COMMITTER_EMAIL='sdk@example.invalid')

            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, env=env, text=True,
                                               stderr=subprocess.STDOUT, timeout=15).strip()

            def change(path, text):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding='utf-8')
                git('add', '--', path)
                git('commit', '-qm', text)
                return git('rev-parse', 'HEAD')

            git('init', '-q', '-b', 'development')
            base = change('README.md', 'original')
            git('checkout', '-qb', 'socket')
            head = change('tools/typescript_guest/node_net.mjs', 'socket work')
            git('checkout', '-q', 'development')
            git('merge', '--no-ff', '-qm', 'network', head)
            self.assertTrue(selected(root, head))
            with self.assertRaisesRegex(ValueError, 'this pull request head'):
                selected(root, base)
            git('checkout', '-qb', 'other', base)
            other = change('new-file.md', 'unrelated work')
            git('checkout', '-qb', 'unrelated-merge', base)
            git('merge', '--no-ff', '-qm', 'other', other)
            self.assertFalse(selected(root, other))
            git('checkout', '-qb', 'advanced-merge', other)
            git('merge', '--no-ff', '-qm', 'different source', head)
            self.assertFalse(selected(root, head))
            for index, path in enumerate(('tools/stream_operator_client.py', 'tools/sdk_runtime_costs.py')):
                git('checkout', '-qb', f'input-{index}', base)
                shared = change(path, 'shared input')
                git('checkout', '-qb', f'input-merge-{index}', base)
                git('merge', '--no-ff', '-qm', 'shared control', shared)
                self.assertTrue(selected(root, shared))


if __name__ == '__main__':
    unittest.main()
