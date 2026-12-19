"""Intent never confers authority. Recheck the real projection, selector and decision."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.dev_workflow import (compact_access as access, compact_cli, compact_model as model, compact_project as project,
    compact_requirements as req, compact_session as session, compact_store as store, paths, state)
from tools.dev_workflow.common import DevError, decode, digest
from tools.tests.test_compact_projects import selected, toolkit

SOURCE = b'''name = "rates"
language = "c"
[[resource]]
path = "public/note.txt"
source = "assets/notice"
media = "text/plain"
[access]
optional = ["log"]
log = ["info"]
secrets = ["dev-reading"]
[access.http]
method = "GET"
path = "/usd"
destination = "rates"
'''


class Access(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.spec = model.Spec.load(SOURCE)
        cls.kit = selected(*toolkit(Path(temp.name).resolve())[:2], cls.spec)
        cls.install = {'backend': 'linux', 'helper': digest(b'controller')}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / 'private'
        paths.new_directory(self.home)
        self.app = self.root / 'rates'
        self.inputs = self.kit.scaffold(self.spec)
        self.inputs['assets/notice'] = b'notice'
        self.inputs[self.spec.tests] = b'[[case]]\nname="rate"\nargs=[{http="rates"}]\nreturns="200"\n'
        project.create(self.app, self.inputs)
        self.record = store.project_home(self.home, self.app, create=True)
        cached = patch.object(project.Template, 'cached', return_value=self.kit)
        cached.start()
        self.addCleanup(cached.stop)

    def invoke(self, *args):
        selected_args = compact_cli.parser().parse_args(['access', *args])
        return access.dispatch(selected_args, self.home, self.app, self.view(), self.install)

    def view(self):
        return project.resolve(self.app, self.home)

    def test_select_does_not_authorize_or_rewrite_sources_and_resource_edits_invalidate_build(self):
        self.assertEqual(model.Spec.load(self.spec.render()), self.spec)
        view = self.view()
        self.assertEqual(session.admission(view), 'signed-fixture')
        self.assertEqual(view.access.choices, {})
        with self.assertRaisesRegex(DevError, 'required access'):
            view.access.ready()
        select = ('bind', '--allow', 'http', '--http-port', '18757', '--allow', 'secrets', '--deny', 'log')
        self.invoke(*select)
        self.assertFalse((self.record / access.RECORD).exists())
        self.invoke(*select, '--apply')
        view = self.view()
        view.access.ready()
        self.assertFalse(view.access.decision(view, self.install).granted(self.record))
        self.assertEqual(view.access.fixtures['secrets'], {'references': [{'name': 'dev-reading'}]})
        self.assertEqual(decode(view.files[view.cases[0]['input']]), ['http://127.0.0.1:18757/usd'])
        self.assertEqual(view.cases[0]['execution']['deniedCapabilities'], [req.LOG[0]])
        self.assertEqual(view.files['app/content/0'], b'notice')
        self.assertIn(b'greet: async func(', view.files['app/wit/world.wit'])
        self.assertIn('C handler', req.incompatible(view)[0])
        self.assertEqual(view.origins['limits.outboundRequests'], 'access profile')
        self.assertEqual(view.descriptor['resourceInputs']['manifestDigest'], digest(view.files['capsule-resources.json']))
        with view.private(self.home) as directory:
            self.assertTrue((directory / 'app/wit/deps/http-v2/package.wit').exists())
        self.assertEqual({p.relative_to(self.app).as_posix(): p.read_bytes() for p in self.app.rglob('*')
                          if p.is_file()}, self.inputs)
        (self.app / 'assets/notice').write_bytes(b'changed')
        self.assertNotEqual(view.identity, self.view().identity)
        self.assertEqual(view.pins, self.view().pins)
        with self.assertRaisesRegex(DevError, 'source does not import'):
            view.access.check_imports(view, [req.LOG[0]])
        view.access.check_imports(view, [n.contract for n in self.spec.access if not n.optional])

    def test_revoke_retires_authorized_revisions_and_recovers_neither_privileges_nor_data(self):
        self.invoke('bind', '--allow', 'secrets', '--apply')
        view = self.view()
        decision = view.access.decision(view, self.install)
        decision.confirm(self.record, ask=lambda _: True, check=lambda: None)
        capability, provider = req.secret_fixture.PROVIDER[:2]
        item = {'workspace': 'test-local', 'installed': True, 'identity': view.identity, 'expires': time.time() + 30,
                'imports': [capability], 'access': {'publication': 'first', 'providers': {capability: provider},
                    'grants': {capability: {'effect': 'allow', 'policy': 'selected'}}}}
        def status():
            return {r['name']: r['status'] for r in self.invoke('status')['access']}
        state.atomic(self.record, session.SESSION, {'active': item})
        self.assertEqual(status()['secrets'], 'granted')
        item['expires'] = 1
        state.atomic(self.record, session.SESSION, {'active': item})
        self.assertEqual(status()['secrets'], 'expired')
        with patch.object(session.compact_revisions, 'remove') as remove:
            self.invoke('revoke', 'secrets')
            remove.assert_not_called()
            self.invoke('revoke', 'secrets', '--apply')
            remove.assert_called_once_with(self.home, item)
        self.assertFalse(decision.granted(self.record))
        self.assertEqual(status()['secrets'], 'missing')
        self.assertFalse(session.load(self.record)['active'])

    def test_reject_unsafe_paths_unknown_profiles_and_unreviewed_scope_changes(self):
        for old, new in ((b'assets/notice', b'../password'), (b'/usd', b'/../token'), (b'/usd', b'/usd?token=abc'),
                         (b'dev-reading', b'prod-key'), (b'destination', b'url'), (b'GET', b'CONNECT'),
                         (b'["info"]', b'["info","info"]'), (b'log =', b'sockets =')):
            with self.subTest(value=new), self.assertRaises(DevError):
                model.Spec.load(SOURCE.replace(old, new))
        self.invoke('bind', '--allow', 'http', '--http-port', '18757', '--apply')
        self.assertIn('http', self.view().access.choices)
        (self.app / model.MANIFEST).write_bytes(SOURCE.replace(b'/usd', b'/eur'))
        self.assertFalse(self.view().access.choices)
        with self.assertRaises(DevError):
            self.invoke('bind', '--allow', 'http', '--http-port', '80', '--apply')
