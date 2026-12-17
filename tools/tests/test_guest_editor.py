"""Editor output ownership, passive references and input boundaries."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as xml

from tools import guest_editor
from tools.dev_workflow import paths
from tools.dev_workflow.common import DevError
from tools.dotnet_guest import editor as dotnet
from tools.typescript_guest import editor as typescript


class EditorProject(unittest.TestCase):
    def setUp(self):
        session = tempfile.TemporaryDirectory()
        self.addCleanup(session.cleanup)
        self.root = Path(session.name).resolve()
        self.app = self.root / "app"
        (self.app / "src").mkdir(parents=True)
        self.descriptor = {"language": "typescript", "inputRoots": ["app", "tests"],
                           "build": {"workingDirectory": "app"}}

    def test_reserved_outputs_are_never_captured(self):
        for name in (".latent/editor", "TSCONFIG.json"):
            with self.subTest(name=name), self.assertRaisesRegex(DevError, "outside-inputs"):
                guest_editor.editor_parent(self.root, {**self.descriptor, "inputRoots": ["app", name]})
        self.assertFalse((self.root / ".latent").exists())

    def test_existing_personal_files_and_package_trees_are_preserved(self):
        config = self.root / "tsconfig.json"
        config.write_bytes(b'{"include":["my-own-app"]}')
        with self.assertRaisesRegex(DevError, "existing-project-tsconfig"):
            typescript.check_paths(self.root, self.app, False)
        self.assertEqual(config.read_bytes(), b'{"include":["my-own-app"]}')
        config.unlink()
        for directory in (self.root, self.app, self.app / "src"):
            modules = directory / "node_modules"
            modules.mkdir()
            with self.subTest(directory=directory), self.assertRaisesRegex(DevError, "node-modules"):
                typescript.check_paths(self.root, self.app, True)
            self.assertTrue(modules.is_dir())
            modules.rmdir()

    def test_only_owned_editor_directories_are_replaced(self):
        parent = guest_editor.editor_parent(self.root, self.descriptor)
        destination = parent / "typescript"
        paths.new_directory(destination)
        (destination / "personal").write_bytes(b"keep")
        with tempfile.TemporaryDirectory(dir=parent) as staging:
            data = Path(staging) / "data"
            paths.new_directory(data)
            with self.assertRaises((DevError, OSError)):
                guest_editor.publish(data, destination)
        self.assertEqual((destination / "personal").read_bytes(), b"keep")
        (destination / "personal").unlink()
        destination.rmdir()
        for version in (b"one", b"two"):
            with tempfile.TemporaryDirectory(dir=parent) as staging:
                data = Path(staging) / "data"
                paths.new_directory(data)
                (data / "tsconfig.json").write_bytes(version)
                guest_editor.publish(data, destination)
            self.assertEqual((destination / "tsconfig.json").read_bytes(), version)

    def test_design_project_escapes_msbuild_items_and_disables_parent_imports_before_sdk(self):
        data = self.root / "generated"
        data.mkdir()
        target = self.root / ".latent/editor/dotnet"
        workspace = SimpleNamespace(data=data, application=self.app, destination=target,
            sources=lambda suffix: [self.app / "src/$(Untrusted);part.cs"])
        name = dotnet.design_project(workspace, [data / "bindings/Exports.cs"], [data / "refs/Example.dll"])
        project = xml.parse(data / name).getroot()
        self.assertEqual(project[0].tag, "PropertyGroup")
        for key in (*dotnet.nuget.IMPORT_GUARDS, "EnableNETAnalyzers", "RunAnalyzers"):
            self.assertEqual(project[0].findtext(key), "false")
        self.assertEqual(project[0].findtext("BaseIntermediateOutputPath"), "obj/")
        self.assertEqual([item.get("Project") for item in project.findall("Import")], ["Sdk.props", "Sdk.targets"])
        self.assertEqual(project.find("ItemGroup/Compile").get("Link"), "src/%24%28Untrusted%29%3Bpart.cs")
        self.assertEqual(project.findtext("ItemGroup/Reference/HintPath"), "refs/Example.dll")
        for item in ("Analyzer", "Target", "PackageReference"):
            self.assertIsNone(project.find(".//" + item))
