from dataclasses import replace
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import guest_compiler_capture
from tools.dev_workflow import (compact_api as api, compact_cli, compact_methods as methods, compact_model as model,
    compact_project as project, compact_session as session, compact_tests, node_test_profile, paths)
from tools.dev_workflow.common import DevError, decode
from tools.tests.test_compact_projects import toolkit, selected


class CompactApi(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.install = self.root / 'install'
        paths.new_directory(self.install)

    def kit(self, lang='c'):
        spec = model.Spec('counterparts', lang)
        slot, inventory, _ = toolkit(self.install, lang)
        return selected(slot, inventory, spec), spec

    def test_six_packages_use_the_same_two_signatures_and_recovery(self):
        for lang in ('rust', 'dotnet', 'java', 'go', 'c', 'typescript'):
            with self.subTest(lang=lang):
                kit, spec = self.kit(lang)
                spec = replace(spec, tenant='shop', package='shop:prices@1.2.0',
                               methods=('echo(text: string) -> string', 'quote(items: u32, express: bool) -> u32'))
                starter = kit.scaffold(spec)
                self.assertLessEqual(len(starter), 8)
                self.assertLessEqual(sum(map(len, starter.values())), 65536)
                self.assertFalse(any(f.endswith(('.json', '.wit')) for f in starter))
                view = project.expand(spec, kit, starter)
                self.assertEqual(api.summary(view)['operations'], ['echo', 'quote'])
                self.assertEqual(api.request(view)['world'], 'shop:prices/service@1.2.0')
                self.assertEqual(view.cases[1]['function'], 'quote')
                for case in view.cases:
                    self.assertEqual(case['contract'], 'shop:prices/api@1.2.0')
                    self.assertEqual(case['service'], 'shop/counterparts')
                    self.assertIn(case['input'], view.files)
                    if compact_tests.automatic(case):
                        self.assertEqual(case['function'], 'echo')
                self.assertEqual(session.arguments(view, 'quote', ['4294967295', 'false'])['function'], 'quote')
                with self.assertRaises(DevError):
                    session.arguments(view, 'quote', ['4294967296', 'false'])
                with self.assertRaises(DevError):
                    session.arguments(view)
                if lang == 'c':
                    query = guest_compiler_capture.automatic({'src/main.c': view.files['app/src/main.c']}, 'c')
                    self.assertEqual(len(query['queries']), len({q['id'] for q in query['queries']}))

    def test_api_edit_export_use_and_inline_leave_logic_and_comments_intact(self):
        kit, spec = self.kit()
        d = self.root / 'code'
        files = kit.scaffold(spec)
        files['lsf.toml'] += b'# keep my note\n'
        project.create(d, files)
        with patch.object(api.store, 'select', return_value=kit):
            def command(*args):
                parsed = compact_cli.parser().parse_args(['api', *args])
                current, pins = project.manifest(d)
                view = project.expand(current, kit, project.observe(d, current, pins)[1])
                return api.change(parsed, SimpleNamespace(interactive=False), view, {}, d, self.install)
            request = ['add', 'quote', '--arg', 'items:u32', '--returns', 'u32', '--package', 'shop:prices']
            self.assertEqual(command(*request)['operations'], ['greet', 'quote'])
            self.assertEqual((d / 'src/main.c').read_bytes(), files['src/main.c'])
            command(*request, '--apply')
            code = (d / 'src/main.c').read_bytes()
            self.assertIn(files['src/main.c'], code)
            with self.assertRaises(DevError):
                command(*request, '--apply')
            command('export', '--use', '--apply')
            old = (d / 'api.wit').read_bytes()
            self.assertNotIn(b'import latent:', old)
            with self.assertRaises(DevError):
                command('export', '--apply')
            with self.assertRaises(DevError):
                command('add', 'rate', '--apply')
            command('inline', '--apply')
            self.assertIn(b'# keep my note', (d / 'lsf.toml').read_bytes())
            self.assertEqual((d / 'api.wit').read_bytes(), old)
            self.assertEqual((d / 'src/main.c').read_bytes(), code)
            self.assertEqual(command('use', 'api.wit')['origin'], 'api.wit')

    def test_resolved_operations_include_untested_exports_and_nested_types(self):
        scan = {'name': 'scan', 'asynchronous': True,
                'parameters': [{'name': 'cursor', 'value_type': {'Option': {'List': 'U8'}}}],
                'results': [{'value_type': {'Result': {'error': {'Variant': 'business-error'},
                                                       'ok': {'Record': 'scan-result'}}}}]}
        contract = {'interfaces': [{'functions': [scan]}]}
        value = api.describe({'contracts': {'contracts': [contract]}, 'imports': ['state'], 'exports': ['api']})
        self.assertEqual(['scan'], value['operations'])
        self.assertEqual(['async scan(cursor: option<list<u8>>) -> scan-result or error(business-error)'],
                         value['signatures'])
        self.assertEqual(['state'], value['runtimeImports'])

    def test_preserve_tenant_constraints_and_refuse_extra_authority(self):
        sig = 'echo(name: string) -> string'
        for invalid in ([sig, sig], ['class(text: string) -> string'], ['hit(x: bool, x: bool) -> u32'],
                        ['hit(x: u64) -> bool'], ['my-call(unknown) -> string']):
            with self.assertRaises(DevError):
                methods.declared('shop:demo@1.0.0', invalid)
        surface = methods.declared('shop:demo@1.0.0', [sig])
        doc = surface.document()
        for bad in (doc + b'world extra {}', doc.replace(b'export', b'import latent:log/log@0.1.0; export'),
                    doc.replace(b'api {', b'api { resource file;'), doc.replace(b'shop:', b'latent:')):
            with self.assertRaises(DevError):
                methods.from_wit(bad, doc)
        with self.assertRaises(DevError):
            model.Spec('demo', 'java', package=surface.package, methods=(sig,)).render()

    def test_fixture_reference_requires_explicit_data_directory_and_exact_type(self):
        kit, spec = self.kit()
        files = kit.scaffold(spec)
        files[model.CASES] = ('[[case]]\nname = "hello"\nargs = [{file = "tests/data/name.txt"}]\n'
                              'returns = "Hello, Mila!"\n').encode()
        with self.assertRaisesRegex(DevError, 'cases.toml:1'):
            project.expand(spec, kit, files)
        files['tests/data/name.txt'] = 'Mila'.encode()
        view = project.expand(spec, kit, files)
        self.assertEqual(decode(view.files[view.cases[0]['input']]), ['Mila'])
        with self.assertRaises(DevError):
            compact_tests.fixture({'file': '../secret'}, files)
        self.assertFalse(compact_tests.check_type(True, int))

    def test_new_operator_cannot_be_substituted_on_existing_credential(self):
        node = {'securityProfile': 'local-experimental-v1', 'bind': '127.0.0.1:7777',
                'credentials': [{'role': 'operator', 'tenant': 'other', 'subject': 'installation-operator'}]}
        with self.assertRaisesRegex(DevError, 'single-tenant'):
            node_test_profile.configuration(node, {'language': 'c', 'tenant': 'shop', 'service': 'shop/pricing'},
                                            root=self.root / 'test-sample')
