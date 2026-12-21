from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.dev_workflow import (author_locations, compact_cli, compact_editor, compact_model as model,
                                compact_project as project, editor_prepare, editor_wire, paths)
from tools.dev_workflow.common import DevError, decode, digest, encode
from tools.tests.test_compact_projects import selected, toolkit


class EditorInputs(unittest.TestCase):
    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name).resolve()
        self.app = self.root / 'application and \u03bb'
        self.home = self.root / 'private'
        paths.new_directory(self.home)

    def test_prepared_files_are_scoped_stable_and_only_regenerated_explicitly(self):
        slot, inventory, _ = toolkit(self.root, 'java')
        spec = model.Spec('sample', 'java')
        kit = selected(slot, inventory, spec)
        authored = kit.scaffold(spec)
        project.create(self.app, authored)
        inputs = {'prepared/generated/dev/latent/generated/Bindings.java': b'package dev.latent.generated;',
                  'prepared/test.jar': b'jar'}
        selection = {'backend': 'ssh', 'sshDigest': digest(b'backend'), 'helper': digest(b'helper'),
                     'receipt': digest(b'test')}
        def run(*options):
            args = compact_cli.parser().parse_args(['editor', *options])
            view = project.expand(spec, kit, authored)
            return compact_editor.dispatch(args, view, self.app, self.home, installation=selection)
        with patch.object(editor_prepare, 'run', return_value=inputs) as prepare:
            preview = run('--tasks', '--prepare')
            self.assertFalse(Path(preview['editor']).exists())
            self.assertIn('remote', [d['scope'] for d in preview['decisions']])
            prepare.assert_not_called()
            result = run('--tasks', '--prepare', '--apply')
            config = decode(Path(result['editor']).read_bytes())
            self.assertIn('test.jar', config['settings']['java.project.referencedLibraries'][0])
            self.assertTrue(all('ssh' in t['args'] and '--approve' not in t['args'] for t in config['tasks']['tasks']))
            name = 'src/app/Handler.java'
            authored[name] += b'\n'
            (self.app / name).write_bytes(authored[name])
            self.assertTrue(run('check')['passed'])
            self.assertEqual([], run('--apply')['files'])
            prepare.assert_called_once()
            self.assertTrue(run('clean', '--apply')['applied'])
            self.assertEqual((self.app / 'lsf.lock').read_bytes(), authored['lsf.lock'])

    def test_typescript_preserves_supported_checks_and_refuses_resolution_overrides(self):
        from tools.dev_workflow import typescript_options as opts
        slot, inventory, _ = toolkit(self.root, 'typescript')
        spec = model.Spec('sample', 'typescript')
        kit = selected(slot, inventory, spec)
        project.create(self.app, kit.scaffold(spec))
        raw = b'''{
  // Type checking only
  "$schema": "https://example.invalid/tsconfig.json",
  "compilerOptions": {
    "moduleResolution": "bundler", "strict": true, /* keep */
    "noUncheckedIndexedAccess": true,
    "noImplicitReturns": true,
  },
  "include": ["./src/**/*.ts",],
}'''
        config = self.app / opts.CONFIG
        config.write_bytes(raw)

        def refresh(*args):
            record, files = project.observe(self.app, spec, kit.pins, self.home)
            view = project.expand(spec, kit, files)
            self.assertEqual(record['identity'], view.authored)
            parameters = compact_cli.parser().parse_args(['editor', *args])
            result = compact_editor.dispatch(parameters, view, self.app, self.home)
            return view, Path(result['editor']).parent

        view, folder = refresh('--apply')
        expected = {'noUncheckedIndexedAccess': True, 'noImplicitReturns': True}
        self.assertEqual(decode(view.files['app/' + opts.FILE]), expected)
        self.assertFalse(any('tsconfig' in name for name in view.files))
        options = decode((folder / 'tsconfig.json').read_bytes())['compilerOptions']
        self.assertEqual({k: options[k] for k in expected}, expected)
        self.assertEqual(options['moduleResolution'], 'Bundler')
        self.assertEqual(options['paths']['@lsf/contract'], ['./contract.d.ts'])
        with self.assertRaisesRegex(DevError, 'already exists'):
            refresh('--link', '--apply')
        self.assertEqual(config.read_bytes(), raw)
        for setting in (b'{"paths":{"@lsf/contract":["./shadow"]}}', b'{"strict":false}',
                        b'{"noEmit":true,"noEmit":false}', b'{"noImplicitReturns":0}',
                        b'{"customConditions":["node"]}', b'{"types":["node"]}'):
            config.write_bytes(b'{"compilerOptions":' + setting + b'}')
            with self.assertRaisesRegex(DevError, 'tsconfig.json'):
                refresh('--apply')
        config.unlink()
        view, folder = refresh('--link', '--apply')
        self.assertTrue(config.is_file())
        after, _ = refresh('check')
        self.assertEqual(after.authored, view.authored)
        self.assertNotIn('app/' + opts.FILE, after.files)
        self.assertNotIn(str(self.home).encode(), b''.join(after.files.values()))
        config.write_bytes(config.read_bytes() + b' ')
        with self.assertRaisesRegex(DevError, 'edited editor link'):
            refresh('check')

    def test_typescript_multiline_sdk_reexports_and_shadowing(self):
        from tools.dev_workflow import compact_languages as language, typescript_options as opts
        text = "export {\n  trim\n} from '@lsf/text';\nconst label = '@lsf/text';\n"
        projected = language.typescript(text, 'greeting', public=False, depth=2)
        self.assertIn("from '../../vendor/lsf/sdk/typescript-guest/runtime/text.js'", projected)
        self.assertIn("const label = '@lsf/text'", projected)
        for native in ({'package.json': b'{"dependencies":{"@lsf/text":"npm:other"}}'},
                       {'package-lock.json': b'{"packages":{"node_modules/a/node_modules/@lsf/text":{}}}'}):
            with self.assertRaisesRegex(DevError, 'reserved'):
                opts.check_packages(native)

    def test_typed_resource_import_is_closed_and_matches_the_editor(self):
        slot, inventory, _ = toolkit(self.root, 'typescript')
        spec = model.Spec('sample', 'typescript')
        kit = selected(slot, inventory, spec)
        files = kit.scaffold(spec)
        files['lsf.toml'] += b"""
[[resource]]
source = "assets/price.txt"
path = "public/price.txt"
media = "text/plain"

[[resource]]
source = "assets/blob.bin"
path = "public/blob.bin"
media = "application/octet-stream"
"""
        files.update({'assets/price.txt': 'assets "\u03bb"'.encode(), 'assets/blob.bin': b'\0\xff'})
        files['src/lib/card.ts'] = b"export { readText, readBytes } from '@lsf/resources';"
        spec = model.Spec.load(files['lsf.toml'])
        project.create(self.app, files)
        (self.app / 'assets/price.txt').unlink()
        with self.assertRaisesRegex(DevError, 'assets/price.txt'):
            project.observe(self.app, spec, kit.pins)
        view = project.expand(spec, kit, files)
        self.assertIn(b'../lsf-resources.js', view.files['app/src/lib/card.ts'])
        module = view.files['app/src/lsf-resources.ts']
        self.assertIn(b'new Uint8Array([0,255])', module)
        self.assertIn(b'readText(path: "public/price.txt")', module)
        self.assertIn(b'\\u03bb', module)
        prepared = {'prepared/generated/buffer-runtime.d.ts': b''}
        editor, _ = compact_editor.projection(view, self.app, self.home, prepared=prepared)
        schema = decode(editor['lsf-project.schema.json'])
        self.assertEqual(schema, decode((Path(__file__).resolve().parents[2] / 'schemas/lsf-project.schema.json').read_bytes()))
        self.assertTrue({'resource', 'member', 'site', 'route'} <= schema['properties'].keys())
        mappings = decode(editor['tsconfig.json'])['compilerOptions']['paths']
        self.assertEqual(['./resources.d.ts'], mappings['@lsf/resources'])
        self.assertEqual(mappings['buffer'], mappings['node:buffer'])
        self.assertNotIn('node:fs', mappings)
        self.assertNotIn(b'assets', editor['resources.d.ts'])
        self.assertIn(b'readText(path: "public/price.txt")', editor['resources.d.ts'])
        for changes in [{'assets/price.txt': b'\xff'}, {'assets/blob.bin': b'X' * 65537},
                        {'src/Lsf-Resources.js': b'0'}]:
            with self.assertRaises(DevError):
                project.expand(spec, kit, {**files, **changes})

    def test_dotnet_nullable_belongs_to_the_sources_and_cannot_add_build_hooks(self):
        slot, inventory, _ = toolkit(self.root, 'dotnet')
        spec = model.Spec('sample', 'dotnet')
        kit = selected(slot, inventory, spec)
        authored = kit.scaffold(spec)
        raw = authored['Capsule.csproj']
        for mode in ('disable', 'warnings', 'annotations', 'enable'):
            current = raw.replace(b'>enable<', b'>' + mode.encode() + b'<')
            inputs = {**authored, 'Capsule.csproj': current}
            view = project.expand(spec, kit, inputs)
            name = next(k for k in inputs if k.endswith('.cs'))
            private = view.files['app/' + name]
            self.assertEqual(private.startswith(b'#nullable '), mode != 'enable')
            self.assertEqual(kit.files['app/Capsule.csproj'], view.files['app/Capsule.csproj'])
            self.assertFalse(view.files['app/src/LsfEntry.cs'].startswith(b'#nullable'))
            projected, _ = compact_editor.projection(view, self.app, self.home)
            self.assertIn(f'<Nullable>{mode}</Nullable>'.encode(), projected['Application.csproj'])
            location = {'path': 'app/' + name, 'line': 1 if mode == 'enable' else 2, 'column': 1, 'message': ''}
            self.assertEqual(author_locations.locate(view, location), (name, 1, 1))
        for hook in (b'<Import Project="../other.targets" />', b'<ItemGroup><Analyzer Include="x" /></ItemGroup>',
                     b'<Target Name="BeforeBuild"/>', b'<PropertyGroup><Nullable>disable</Nullable></PropertyGroup>',
                     b'<ItemGroup><PackageReference Include="New" Version="[1.0.0]"/></ItemGroup>'):
            project_file = raw.replace(b'</Project>', hook + b'</Project>')
            with self.assertRaisesRegex(DevError, 'Capsule.csproj'):
                project.expand(spec, kit, {**authored, 'Capsule.csproj': project_file})
        project.create(self.app, authored)
        (self.app / 'Directory.Build.targets').write_bytes(b'<Project />')
        with self.assertRaisesRegex(DevError, 'MSBuild hooks'):
            project.observe(self.app, spec, kit.pins, self.home)

    def test_go_custom_module_package_and_ordinary_handlers(self):
        from tools.dev_workflow import compact_go
        slot, inventory, _ = toolkit(self.root, 'go')
        for kind in ('greeting', 'shipping', 'word-count'):
            spec = model.Spec('sample', 'go', kind)
            kit = selected(slot, inventory, spec)
            source = kit.scaffold(spec)
            module = b'module shop.example/team/orders/v2\n\ngo 1.27.5\n'
            source['go.mod'] = module
            self.assertNotIn('go.sum', source)
            self.assertTrue(any(k.endswith('_test.go') for k in source))
            for key, raw in list(source.items()):
                if key.endswith('.go'):
                    self.assertNotIn(b'wit_component', raw)
                    self.assertNotIn(b'go.bytecodealliance', raw)
                    self.assertNotIn(b'export_examples', raw)
                    del source[key]
                    source['src/pricing/' + key.rsplit('/', 1)[-1]] = raw.replace(
                        b'package greeting', b'package price').replace(b'package handler', b'package price')
            source['src/shared/more.go'] = b'package shared\nconst Value = 4\n'
            source['src/pricing/price.go'] = (b'package price\nimport "shop.example/team/orders/v2/src/shared"\n'
                    b'const note = "shop.example/team/orders/v2/src/shared"\nconst Value = shared.Value\n')
            view = project.expand(spec, kit, source)
            self.assertIn(b'handler "wit_component/src/pricing"', view.files['app/src/main.go'])
            self.assertIn(b'import "wit_component/src/shared"', view.files['app/src/pricing/price.go'])
            self.assertIn(b'const note = "shop.example/team/orders/v2/src/shared"', view.files['app/src/pricing/price.go'])
            self.assertEqual(source['go.mod'], module)
            self.assertEqual(view.files['app/go.mod'], kit.files['app/go.mod'])
            for mod in (b'module wit_component\n', b'module lsf.dev/sdk\n', module + b'require other v1.0.0\n'):
                with self.assertRaisesRegex(DevError, 'go.mod'):
                    project.expand(spec, kit, {**source, 'go.mod': mod})
            with self.assertRaisesRegex(DevError, 'mixed Go packages'):
                project.expand(spec, kit, {**source, 'src/pricing/other.go': b'package wrong\n'})
        text = 'package export_examples_order_draft_api\nimport (\n api "wit_component/examples_order_draft_api"\n)\n'
        public = compact_go.transaction('order-draft', text, public=True)
        self.assertIn('package application', public)
        self.assertIn('"lsf.dev/sdk/api"', public)
        self.assertEqual(compact_go.transaction('order-draft', public, public=False), text)

    def test_generated_inputs_refuse_other_languages_executables_and_links(self):
        for path in ('../elsewhere.java', 'generated/dev/latent/a.cs', 'generated/settings.json', 'tasks.json'):
            body = encode({path: 'YQ=='})
            with self.assertRaises(DevError):
                editor_wire.verify('java', body, digest(body))

    def test_wrappers_unicode_rewrites_and_superseded_files(self):
        paths.new_directory(self.app)
        paths.new_directory(self.app / 'handlers')
        def diagnostic(language, file, original, generated, number, column, kind='greeting', stale=False):
            spec = model.Spec('small', language, kind, source='handlers')
            path = 'handlers/' + file
            guest = 'app/src/' + file
            view = SimpleNamespace(spec=spec, originals={path: original.encode()}, files={guest: generated.encode()})
            (self.app / path).write_bytes(original.encode() + (b'changed' if stale else b''))
            row = dict(path=guest, line=number, column=column, severity='error', message='bad', code='',
                       hostPath='/tmp/remote/hidden')
            return project.author_diagnostics(view, self.app, [row])
        raw = '/* \u03bb */ return value;\n'
        row, = diagnostic('c', 'main.c', raw, '#define count replacement\n' + raw, 2, 10, 'word-count')
        self.assertEqual((1, 9, 'handlers/main.c'), (row['line'], row['column'], row['path']))
        self.assertNotIn('hostPath', row)
        row, = diagnostic('rust', 'lib.rs', raw, 'mod generated {}\n\n' + raw, 3, 10, 'counter')
        self.assertEqual((1, 10), (row['line'], row['column']))
        self.assertFalse(diagnostic('rust', 'lib.rs', raw, raw, 1, 1, stale=True))
        self.assertEqual(4, author_locations.column('a\U0001F680bc', 5, 'typescript'))
        self.assertEqual(13, author_locations.remap("from 'a';   x", "from 'aaa';   x", 15))
