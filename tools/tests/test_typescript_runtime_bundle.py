"""Explicit toolkit candidate selection cannot invent support or inputs."""
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from tools.dev_managed_distribution import pack
from tools.dev_managed_tools import unpack
from tools.typescript_guest import runtime_bundle as bundle
from tools.typescript_guest import runtime_profile as runtime


class TypeScriptRuntimeBundleTests(unittest.TestCase):
    def test_assembly_requires_matching_notices_and_validation_before_publication(self):
        from tools import build_typescript_runtime_bundle as builder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine, splicer, output = (root / name for name in ('engine', 'splicer', 'bundle'))
            for directory in (engine, splicer):
                (directory / 'licenses').mkdir(parents=True)
            for name in builder.NOTICES:
                (engine / 'licenses' / name).write_bytes(name.encode())
            for path in (engine / 'engine.wasm', engine / 'engine-input.json', splicer / 'splicer-input.json'):
                path.write_bytes(b'{}')
            license_file = splicer / 'licenses/ComponentizeJS-LICENSE'
            license_file.write_bytes(b'another revision')
            with self.assertRaisesRegex(ValueError, 'notice-mismatch'):
                builder.assemble(engine, splicer, output)
            license_file.write_bytes(license_file.name.encode())
            with patch.object(builder, 'splicer_files', return_value={'tool.wasm': b'wasm'}), \
                    patch.object(bundle, 'validate', side_effect=ValueError('invalid-engine')):
                with self.assertRaisesRegex(ValueError, 'invalid-engine'):
                    builder.assemble(engine, splicer, output)
            self.assertFalse(output.exists())
            self.assertEqual(set(root.iterdir()), {engine, splicer})

    def test_installed_recipe_contains_the_original_runtime_contracts(self):
        from tools.dev_tool_distribution import ROOT, recipe

        with tempfile.TemporaryDirectory() as temporary:
            payload = Path(temporary)
            recipe(payload, 'typescript')
            for name in ('wit/platform/activation-runtime/package.wit', 'wit/platform/clock/package.wit',
                         'wit/host-abi-phase3-v7.json'):
                with self.subTest(name=name):
                    self.assertEqual((payload / 'recipe' / name).read_bytes(), (ROOT / name).read_bytes())

    def project(self,root,profile=None):
        value={}if profile is None else {'runtimeProfile':profile}
        project=root/'project';project.mkdir()
        (project/'capsule-project.json').write_text(json.dumps(value),encoding='utf-8')
        return project

    def tools(self,root,profile=runtime.ASYNC_PROFILE):
        selected=root/'typescript-runtime';selected.mkdir()
        (selected/'licenses').mkdir();(selected/'licenses/LICENSE').write_bytes(b'original notice')
        (selected/'engine.wasm').write_bytes(b'\0asm\1\0\0\0actual')
        (selected/'engine-input.json').write_bytes(b'{}')
        rows=[{'path':path.relative_to(selected).as_posix(),'digest':runtime.digest(path.read_bytes()),'size':path.stat().st_size}
              for path in sorted(selected.rglob('*'))if path.is_file()]
        value={'schemaVersion':bundle.SCHEMA,'profile':profile,'files':rows,
               'qualification':'unknown','apiSupport':'not-evaluated'}
        (selected/bundle.MANIFEST).write_text(json.dumps(value),encoding='utf-8')
        return selected,value

    def test_default_synchronous_project_ignores_absent_candidate_payload(self):
        with tempfile.TemporaryDirectory()as name:
            root=Path(name)
            self.assertEqual(bundle.compiler_options(root,self.project(root)),{})

    def test_explicit_candidate_requires_actual_bundle(self):
        with tempfile.TemporaryDirectory()as name:
            root=Path(name)
            with self.assertRaisesRegex(ValueError,'bundle-directory-required'):
                bundle.compiler_options(root,self.project(root,runtime.ASYNC_PROFILE))

    def test_project_and_payload_profile_must_agree(self):
        with tempfile.TemporaryDirectory()as name:
            root=Path(name);project=self.project(root,runtime.ASYNC_PROFILE)
            with patch.object(bundle,'validate',return_value={'profile':runtime.CLOCK_PROFILE}):
                with self.assertRaisesRegex(ValueError,'project-profile-mismatch'):
                    bundle.compiler_options(root,project)

    def test_native_selection_passes_engine_and_matching_compiler_paths(self):
        for profile in runtime.NATIVE_PROFILES:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as name:
                root=Path(name);project=self.project(root,profile)
                with patch.object(bundle,'validate',return_value={'profile':profile}):
                    value=bundle.compiler_options(root,project)
                selected=root/'typescript-runtime'
                self.assertEqual(value,{'runtime_engine':selected/'engine.wasm',
                    'runtime_engine_receipt':selected/'engine-input.json',
                    'runtime_splicer':selected/'splicer','runtime_splicer_receipt':selected/'splicer-input.json'})

    def test_clock_bundle_must_supply_matching_splicer(self):
        with tempfile.TemporaryDirectory() as name:
            selected, _ = self.tools(Path(name), runtime.CLOCK_PROFILE)
            with self.assertRaisesRegex(ValueError, 'source-splicer-required'):
                bundle.validate(selected)

    def test_changed_payload_byte_is_rejected_before_engine_validation(self):
        with tempfile.TemporaryDirectory()as name:
            selected,_=self.tools(Path(name))
            (selected/'engine.wasm').write_bytes(b'changed')
            with patch.object(runtime,'validate_engine')as validate:
                with self.assertRaisesRegex(ValueError,'byte-identity'):
                    bundle.validate(selected)
                validate.assert_not_called()

    def test_declared_support_is_rejected_before_engine_validation(self):
        with tempfile.TemporaryDirectory()as name:
            selected,value=self.tools(Path(name));value['qualification']='passed'
            (selected/bundle.MANIFEST).write_text(json.dumps(value),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'profile-or-schema'):
                bundle.validate(selected)

    def test_unknown_bundle_field_is_rejected(self):
        with tempfile.TemporaryDirectory()as name:
            selected,value=self.tools(Path(name));value['authority']='automatic'
            (selected/bundle.MANIFEST).write_text(json.dumps(value),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'profile-or-schema'):
                bundle.validate(selected)

    def test_original_notices_and_inputs_survive_actual_managed_pack_unpack(self):
        with tempfile.TemporaryDirectory()as name:
            root=Path(name);selected,_=self.tools(root)
            sdk=root/'sdk';sdk.mkdir()
            source=bundle.regular_files(selected)
            pack({'typescript-runtime':selected},sdk)
            staged=unpack(sdk,root/'staged',lambda:None)
            self.assertEqual(bundle.regular_files(staged/'typescript-runtime'),source)

    def test_maintained_recipe_passes_exact_selected_inputs_to_builder(self):
        from tools.dev_guest_recipe import compile_managed
        with tempfile.TemporaryDirectory()as name:
            root=Path(name);project=self.project(root,runtime.IMPORT_PROFILE)
            (root/'build-cache').mkdir()
            options={'runtime_engine':root/'selected-engine',
                     'runtime_engine_receipt':root/'selected-receipt',
                     'runtime_splicer':root/'selected-splicer',
                     'runtime_splicer_receipt':root/'selected-splicer-receipt'}
            with patch('tools.dev_guest_recipe.sys.platform','linux'), \
                 patch('tools.dev_guest_recipe.platform.machine',return_value='x86_64'), \
                 patch('tools.dev_managed_tools.unpack',return_value=root/'staged'), \
                 patch.object(bundle,'compiler_options',return_value=options)as select, \
                 patch('tools.typescript_guest.build.build')as build, \
                 patch.dict(os.environ,{},clear=False):
                compile_managed(root/'payload',project,root/'output',lambda:None,'typescript')
            select.assert_called_once_with(root/'staged',project)
            self.assertEqual(build.call_args.kwargs,{'tools':root/'staged/tools',**options})


if __name__=='__main__':unittest.main()
