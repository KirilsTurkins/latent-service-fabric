from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.security_advisories import query_osv, rustsec
from tools.security_common import SecurityError, digest
from tools.security_inventory import Package, cargo_inventory, inventory, is_manifest
from tools.security_sdk_graphs import c_packages, go_packages, legacy_c_tree, legacy_manifest, maven_packages, nuget_packages


class SdkGraphTests(unittest.TestCase):
    def test_dotnet_host_selectors_and_generation_use_the_selected_toolchain(self):
        import ast
        import tomllib
        import xml.etree.ElementTree as xml
        root = Path(__file__).resolve().parents[2]
        sdk = tomllib.loads((root / 'tools/toolchain.toml').read_text())['sdk']['dotnet']
        for name in ('global.json', 'sdk/dotnet/global.json'):
            with self.subTest(selector=name):
                self.assertEqual(json.loads((root / name).read_text())['sdk'],
                                 {'version': sdk, 'rollForward': 'disable'})
        module = ast.parse((root / 'sdk/dotnet/validate.py').read_text())
        pins = {target.id: ast.literal_eval(node.value)
                for node in module.body if isinstance(node, ast.Assign)
                for target in node.targets if isinstance(target, ast.Name)
                and target.id in {'SDK_VERSION', 'RUNTIME_VERSION'}}
        self.assertEqual(pins['SDK_VERSION'], sdk)
        generation = json.loads((root / 'sdk/dotnet/protobuf.lock.json').read_text())
        self.assertEqual(generation['sdkVersion'], sdk)
        self.assertEqual(generation['runtimeVersion'], pins['RUNTIME_VERSION'])
        project = xml.parse(root / 'sdk/dotnet/Latent.Sdk.Transport/Latent.Sdk.Transport.csproj')
        self.assertEqual(project.findtext('./PropertyGroup/RuntimeFrameworkVersion'),
                         pins['RUNTIME_VERSION'])

    def test_compiler_metadata_helper_has_one_exact_framework_only_manifest_and_no_orphan_allowance(self):
        import xml.etree.ElementTree as xml
        from tools.security_common import POLICY, read_file, tracked_paths
        root = Path(__file__).resolve().parents[2]
        directory = 'sdk/dotnet-guest/tools/compiler-metadata'
        path = directory + '/CompilerMetadata.csproj'
        configuration = json.loads(read_file(POLICY, 'inventory.json'))
        rows = [row for row in configuration['manifests'] if row['path'] == path]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['kind'], 'no-external-packages')
        original = read_file(root, path)
        self.assertEqual(rows[0]['sha256'], digest(original.replace(b'\r\n', b'\n')))
        project = xml.fromstring(original)
        self.assertEqual(project.attrib, {'Sdk': 'Microsoft.NET.Sdk'})
        self.assertEqual([node.tag for node in project], ['PropertyGroup', 'ItemGroup'])
        self.assertEqual({node.tag: node.text for node in project[0]}, {
            'OutputType': 'Exe', 'TargetFramework': 'net10.0', 'ImplicitUsings': 'enable',
            'Nullable': 'enable', 'EnableDefaultCompileItems': 'false'})
        self.assertEqual([(node.tag, node.attrib) for node in project[1]], [
            ('Compile', {'Include': 'Program.cs'}), ('Compile', {'Include': 'CilReferences.cs'})])
        for tag in ('PackageReference', 'ProjectReference', 'Reference', 'Import'):
            self.assertEqual(list(project.iter(tag)), [])
        _, records = inventory(root)
        self.assertEqual(next(row for row in records if row['path'] == path)['coverage'], 'reviewed-no-external-packages')
        for extra in (b'<PackageReference Include="Unreviewed" Version="1.0.0" />',
                      b'<Import Project="outside.targets" />', b'<Compile Include="outside.cs" />'):
            mutated = original.replace(b'</Project>', extra + b'</Project>')
            def changed(repo, name, *limits):
                return mutated if repo == root and name == path else read_file(repo, name, *limits)
            with self.subTest(extra=extra), patch('tools.security_inventory.read_file', side_effect=changed), \
                    self.assertRaisesRegex(SecurityError, 'unreviewed-sdk-manifest-change'):
                inventory(root)
        legacy = [name for name in tracked_paths(root) if not name.startswith(directory + '/')]
        with patch('tools.security_inventory.tracked_paths', return_value=legacy):
            _, records = inventory(root)
        self.assertEqual(next(row for row in records if row['path'] == path)['coverage'], 'not-shipped-at-source-revision')
        for orphan in ('Program.cs', 'Extra.csproj'):
            with self.subTest(orphan=orphan), patch('tools.security_inventory.tracked_paths',
                    return_value=[*legacy, directory + '/' + orphan]), self.assertRaises(SecurityError):
                inventory(root)

    def test_original_wasi_manifest_is_only_byte_pinned_provenance_and_mutation_refuses(self):
        from tools.security_common import POLICY, read_file
        from tools import rust_wasi_http_profile as profile
        root = Path(__file__).resolve().parents[2]
        name = 'sdk/wasi-http-runtime/upstream/Cargo.toml'
        configuration = json.loads(read_file(POLICY, 'inventory.json'))
        entries = [row for row in configuration['non_manifest_modules'] if row['path'] == name]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['sha256'], digest(read_file(root, name)))
        self.assertEqual('sha256:' + entries[0]['sha256'], profile.validate_assets(root)['upstream/Cargo.toml']['sha256'])
        self.assertFalse((root/'sdk/wasi-http-runtime/upstream/src/lib.rs').exists())
        import tomllib
        workspace = tomllib.loads(read_file(root, 'Cargo.toml').decode())['workspace']['members']
        self.assertNotIn('sdk/wasi-http-runtime/upstream', workspace)
        self.assertIn('tools/toolchain-smoke', workspace)
        inventory(root)
        original = read_file(root, name)
        def changed(repo, path, *limits):
            return original + b'\n[dependencies.unreviewed]\nversion = "1"\n' if repo == root and path == name else read_file(repo, path, *limits)
        with patch('tools.security_inventory.read_file', side_effect=changed), \
                self.assertRaisesRegex(SecurityError, 'unreviewed-manifest-lookalike'):
            inventory(root)

    def test_standard_rust_transform_graph_is_pinned_and_missing_directory_cannot_hide_orphans(self) -> None:
        from tools.security_common import POLICY, read_file, tracked_paths
        root = Path(__file__).resolve().parents[2]
        owned = "sdk/rust-standard-runtime/stack-transform/"
        configuration = json.loads(read_file(POLICY, "inventory.json"))
        entry = next(row for row in configuration["manifests"] if row["path"] == owned + "Cargo.toml")
        covered, record = cargo_inventory(root, entry)
        self.assertEqual(covered, {owned + "Cargo.toml", owned + "Cargo.lock"})
        self.assertEqual(record["coverage"], "RustSec")
        self.assertGreater(record["packages"], 0)
        with self.assertRaisesRegex(SecurityError, "unreviewed-isolated-cargo-manifest"):
            cargo_inventory(root, {**entry, "manifest_sha256": "0" * 64})
        legacy = [path for path in tracked_paths(root) if not path.startswith(owned)]
        with patch("tools.security_inventory.tracked_paths", return_value=legacy):
            _, records = inventory(root)
        self.assertTrue(any(row["path"] == entry["path"] and row["coverage"] == "not-shipped-at-source-revision" for row in records))
        for orphan in (owned + "Cargo.lock", owned + "README.md"):
            with self.subTest(orphan=orphan), patch("tools.security_inventory.tracked_paths", return_value=[*legacy, orphan]), self.assertRaises(SecurityError):
                inventory(root)

    def test_staged_rust_socket_manifest_and_stock_smtp_lock_are_audited(self) -> None:
        import tomllib
        from tools.security_common import POLICY, read_file, tracked_paths

        root = Path(__file__).resolve().parents[2]
        runtime = "sdk/rust-wasi-socket/Cargo.toml.in"
        smtp = "tools/fixtures/rust-lettre/Cargo.lock.in"
        policy = json.loads(read_file(POLICY, "inventory.json"))
        entry = next(row for row in policy["manifests"] if row["path"] == runtime)
        covered, record = cargo_inventory(root, entry)
        self.assertEqual(covered, {runtime, "sdk/rust-wasi-socket/Cargo.lock"})
        self.assertEqual(record["coverage"], "RustSec")
        with self.assertRaisesRegex(SecurityError, "unreviewed-isolated-cargo-manifest"):
            cargo_inventory(root, {**entry, "manifest_sha256": "0" * 64})
        _, records = inventory(root)
        stock = next(row for row in records if row["path"] == smtp)
        packages = tomllib.loads(read_file(root, smtp).decode())["package"]
        self.assertEqual((stock["coverage"], stock["packages"]), ("RustSec", len(packages)))
        self.assertIn(("lettre", "0.11.26"), {(p["name"], p["version"]) for p in packages})
        encrypted = "tools/fixtures/rust-lettre/starttls/Cargo.lock.in"
        tls_scan = next(row for row in records if row["path"] == encrypted)
        tls_packages = tomllib.loads(read_file(root, encrypted).decode())["package"]
        self.assertEqual((tls_scan["coverage"], tls_scan["packages"]), ("RustSec", len(tls_packages)))
        self.assertTrue({("ring", "0.17.14"), ("rustls", "0.23.48")} <= {(p["name"], p["version"]) for p in tls_packages})
        # A stale SDK build script or derive macro turns into a new executable
        # input at capture time. Both SMTP profiles use the reviewed SDK copies.
        def serde_inputs(rows):
            return sorted((row["name"], row["version"], row["checksum"]) for row in rows
                          if row["name"] in {"serde", "serde_core", "serde_derive"})
        reviewed = serde_inputs(tomllib.loads(read_file(root, "tools/rust_capsule.lock").decode())["package"])
        self.assertEqual(len(reviewed), 3)
        self.assertEqual(serde_inputs(packages), reviewed)
        self.assertEqual(serde_inputs(tls_packages), reviewed)
        paths = tracked_paths(root)
        for missing in (runtime, entry["lock"], smtp, encrypted):
            with self.subTest(missing=missing), patch("tools.security_inventory.tracked_paths",
                    return_value=[p for p in paths if p != missing]), self.assertRaises(SecurityError):
                inventory(root)

    def test_wasmtime_fork_inventory_keeps_upstream_advisory_identity_and_refuses_partial_or_mutated_sources(self):
        from tools import host_codec_wasmtime as bounded
        from tools.security_common import POLICY, read_file, tracked_paths
        from tools.security_inventory import wasmtime_inventory
        root = Path(__file__).resolve().parents[2]
        paths = tracked_paths(root)
        configuration = json.loads(read_file(POLICY, "inventory.json"))
        entry = next(row for row in configuration["manifests"] if row["kind"] == "bounded-wasmtime")
        checked = bounded.verify(root)
        covered, record = wasmtime_inventory(root, entry, paths)
        self.assertEqual(covered, {bounded.PROVIDER + "/Cargo.toml", bounded.PROVIDER + "/Cargo.lock"})
        self.assertEqual(record["name"], "wasmtime")
        self.assertEqual(record["version"], "48.0.12")
        self.assertEqual(record["upstreamArchiveSha256"], "b3899b4efc95957811d57dd6ea9ed6d8aec57d34d62bccefa2fd2bc9c80f4d3b")
        self.assertEqual(record["buildLock"], "Cargo.lock")
        self.assertEqual(record["upstreamSourceLockSha256"], digest(read_file(root, entry["lock"])))
        packages, records = inventory(root)
        self.assertIn(Package("crates.io", "wasmtime", "48.0.12", entry["path"]), packages)
        self.assertIn(record, records)
        for altered in ({**entry, "lock": "Cargo.lock"}, {**entry, "kind": "cargo"}):
            with self.subTest(entry=altered), self.assertRaisesRegex(SecurityError, "unreviewed-bounded-wasmtime-inventory"):
                wasmtime_inventory(root, altered, paths)
        for altered in ([path for path in paths if path != entry["lock"]],
                        [*paths, bounded.PROVIDER + "/extra/Cargo.toml"]):
            with self.subTest(paths=len(altered)), self.assertRaisesRegex(SecurityError, "partial-or-unreviewed-bounded-wasmtime-source"):
                wasmtime_inventory(root, entry, altered)
        original_read = bounded.read_file
        for relative in ("UPSTREAM.latent.json", "Cargo.toml", "src/runtime/component/values/accounted.rs"):
            selected = root / bounded.PROVIDER / relative
            def changed(path, *limits):
                raw = original_read(path, *limits)
                return raw + b"\n" if path == selected else raw
            with self.subTest(source=relative), patch.object(bounded, "read_file", side_effect=changed), \
                    self.assertRaisesRegex(SecurityError, "unreviewed-bounded-wasmtime-source"):
                wasmtime_inventory(root, entry, paths)
        legacy = [path for path in paths if not path.startswith(bounded.PROVIDER + "/")]
        with patch("tools.security_inventory.tracked_paths", return_value=legacy):
            packages, records = inventory(root)
        self.assertNotIn(Package("crates.io", "wasmtime", "48.0.12", entry["path"]), packages)
        self.assertEqual(next(row for row in records if row["path"] == entry["path"])["coverage"], "not-shipped-at-source-revision")
        for orphan in ("Cargo.toml", "README.latent.md", "extra/Cargo.toml"):
            with self.subTest(orphan=orphan), patch("tools.security_inventory.tracked_paths", return_value=[*legacy, bounded.PROVIDER + "/" + orphan]), \
                    self.assertRaises(SecurityError):
                inventory(root)
        self.assertEqual(checked, bounded.verify(root))

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def write(self, path: str, value: str | dict) -> None:
        destination = self.root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(value) if isinstance(value, dict) else value, encoding="utf-8")

    def go_fixture(self, extra: str = "") -> tuple[dict, dict]:
        manifest = "module fixture.dev/sdk\n\ngo 1.27.1\nrequire fixture.dev/protocol v1.2.3\n" + extra
        checksum = "h1:" + "A" * 43 + "="
        sums = f"fixture.dev/protocol v1.2.3 {checksum}\nfixture.dev/protocol v1.2.3/go.mod {checksum}\n"
        lock = {"schemaVersion": 1, "module": "fixture.dev/sdk", "goVersion": "1.27.1",
                "manifestSha256": digest(manifest.encode()), "sumSha256": digest(sums.encode()),
                "modules": [{"path": "fixture.dev/protocol", "version": "v1.2.3", "sum": checksum, "goModSum": checksum}], "tools": []}
        self.write("go.mod", manifest)
        self.write("go.sum", sums)
        self.write("dependencies.lock.json", lock)
        return {"path": "go.mod", "lock": "dependencies.lock.json", "sum": "go.sum", "module": "fixture.dev/sdk", "kind": "go-locked"}, lock

    def maven_fixture(self) -> tuple[dict, dict]:
        self.write("build.gradle.kts", "reviewed fixture build data\n")
        lock = {"schemaVersion": 1, "maven": "https://repo.maven.apache.org/maven2/", "artifacts": [
            {"path": "dev/fixture/protocol/1.2.3/protocol-1.2.3.jar", "sha256": "a" * 64, "size": 64, "platform": "any"},
            {"path": "dev/fixture/generator/1.2.3/generator-1.2.3-linux-x86_64.exe", "sha256": "b" * 64, "size": 128, "platform": "linux-x86_64"}]}
        self.write("dependencies.lock.json", lock)
        return {"path": "build.gradle.kts", "lock": "dependencies.lock.json",
                "manifest_sha256": digest(b"reviewed fixture build data\n")}, lock

    def nuget_fixture(self) -> tuple[dict, dict]:
        self.write("Client.csproj", '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework>'
                   '<Version>0.1.0-alpha.4</Version></PropertyGroup><ItemGroup><PackageReference Include="Fixture.Protocol" Version="1.2.3" />'
                   '<ProjectReference Include="../Models/Models.csproj" /></ItemGroup></Project>')
        checksum = "A" * 86 + "=="
        lock = {"version": 1, "dependencies": {"net8.0": {
            "Fixture.Protocol": {"type": "Direct", "resolved": "1.2.3", "contentHash": checksum,
                                 "dependencies": {"Fixture.Codec": "2.3.4"}},
            "Fixture.Codec": {"type": "Transitive", "resolved": "2.3.4", "contentHash": checksum},
            "models": {"type": "Project"}}}}
        self.write("packages.lock.json", lock)
        return {"path": "Client.csproj", "lock": "packages.lock.json"}, lock

    def c_fixture(self) -> dict:
        lock = {}
        for name, repository, version in (("nghttp2", "nghttp2/nghttp2", "1.70.0"),
                                           ("nanopb", "nanopb/nanopb", "0.4.9.2"),
                                           ("protoc", "protocolbuffers/protobuf", "36.2")):
            commit = "b" * 40
            reference = commit if name == "nanopb" else "v" + version
            filename = "nghttp2-" + version + ".tar.gz" if name == "nghttp2" else "protoc-" + version + "-linux-x86_64.zip"
            url = "https://codeload.github.com/" + repository + "/tar.gz/" + commit if name == "nanopb" else "https://github.com/" + repository + "/releases/download/" + reference + "/" + filename
            lock[name] = {"version": version, "commit": commit, "sha256": "a" * 64, "role": "runtime",
                          "purl": "pkg:github/" + repository + "@" + reference, "url": url}
        lock["nghttp2"]["bundled"] = [{"name": "sfparse", "version": "c" * 40, "commit": "c" * 40,
            "role": "bundled-runtime", "purl": "pkg:github/ngtcp2/sfparse@" + "c" * 40,
            "url": "https://github.com/ngtcp2/sfparse/tree/" + "c" * 40,
            "files": {"lib/sfparse.c": "d" * 64, "lib/sfparse.h": "e" * 64}}]
        for name in ("protobuf", "h2", "hpack", "hyperframe"):
            lock[name] = {"version": "1.2.3", "sha256": "a" * 64, "role": "test-only", "purl": "pkg:pypi/" + name + "@1.2.3",
                          "url": "https://files.pythonhosted.org/packages/fixture/" + name + "-1.2.3-py3-none-any.whl"}
        self.write("dependencies.lock.json", lock)
        return lock

    def test_data_only_readers_cover_modules_generators_transitive_and_native_sources(self) -> None:
        with patch("tools.security_common.run", side_effect=AssertionError("no subprocess in graph readers")):
            entry, _ = self.go_fixture()
            self.assertEqual(set(go_packages(self.root, entry)), {("Go", "fixture.dev/protocol", "v1.2.3"), ("Go", "stdlib", "1.27.1")})
            entry, _ = self.maven_fixture()
            self.assertEqual(set(maven_packages(self.root, entry)), {("Maven", "dev.fixture:protocol", "1.2.3"), ("Maven", "dev.fixture:generator", "1.2.3")})
            entry, _ = self.nuget_fixture()
            self.assertEqual(set(nuget_packages(self.root, entry)), {("NuGet", "Fixture.Protocol", "1.2.3"), ("NuGet", "Fixture.Codec", "2.3.4")})
            self.c_fixture()
            self.assertEqual(len(c_packages(self.root, "dependencies.lock.json")), 8)

    def test_go_missing_checksum_changed_manifest_and_duplicate_module_fail(self) -> None:
        for failure in ("manifest", "checksum", "duplicate", "empty", "version", "value"):
            entry, lock = self.go_fixture()
            if failure == "manifest":
                self.write("go.mod", "module substituted.dev/sdk\n")
            elif failure == "checksum":
                lock["modules"][0]["sum"] = "h1:" + "B" * 43 + "="
            elif failure == "duplicate":
                lock["modules"].append(lock["modules"][0])
            elif failure == "empty":
                lock["modules"] = []
            elif failure == "version":
                lock["goVersion"] = "latest"
            else:
                lock["modules"][0]["sum"] = None
            self.write("dependencies.lock.json", lock)
            with self.subTest(failure=failure), self.assertRaises(SecurityError):
                go_packages(self.root, entry)

    def test_go_unresolved_replacement_or_missing_tool_is_not_scanned_as_safe(self) -> None:
        for directive in ("replace fixture.dev/protocol => ../unreviewed\n", "require missing.dev/protocol v2.0.0\n",
                          "exclude fixture.dev/protocol v1.2.3\n", "tool missing.dev/generator\n", "require (\n"):
            entry, _ = self.go_fixture(directive)
            with self.subTest(directive=directive), self.assertRaises(SecurityError):
                go_packages(self.root, entry)

    def test_go_exact_legacy_exception_cannot_hide_new_lock_or_sum(self) -> None:
        entry, _ = self.go_fixture()
        entry["legacy_sha256"] = digest((self.root / "go.mod").read_bytes().replace(b"\r\n", b"\n"))
        self.assertTrue(legacy_manifest(self.root, entry, {"go.mod"}))
        for path in ("dependencies.lock.json", "go.sum"):
            with self.subTest(path=path), self.assertRaises(SecurityError):
                legacy_manifest(self.root, entry, {"go.mod", path})

    def test_go_generator_binding_is_checked_against_selected_graph_and_manifest(self) -> None:
        entry, lock = self.go_fixture("tool fixture.dev/protocol/cmd/generator\n")
        lock["tools"] = [{"path": "fixture.dev/protocol/cmd/generator", "module": "fixture.dev/protocol", "version": "v1.2.3"}]
        self.write("dependencies.lock.json", lock)
        self.assertEqual(len(go_packages(self.root, entry)), 2)
        lock["tools"][0]["version"] = "v1.2.4"
        self.write("dependencies.lock.json", lock)
        with self.assertRaisesRegex(SecurityError, "go-tool-lock-drift"):
            go_packages(self.root, entry)

    def test_maven_changed_build_registry_path_platform_or_digest_fail(self) -> None:
        for failure in ("build", "registry", "path", "platform", "digest", "duplicate"):
            entry, lock = self.maven_fixture()
            if failure == "build":
                self.write("build.gradle.kts", "unreviewed dependency loader\n")
            elif failure == "registry":
                lock["maven"] = "https://mirror.invalid/"
            elif failure == "path":
                lock["artifacts"][0]["path"] = "../protocol.jar"
            elif failure == "platform":
                lock["artifacts"][0]["platform"] = "unreviewed"
            elif failure == "digest":
                lock["artifacts"][0]["sha256"] = "unknown"
            else:
                lock["artifacts"].append(lock["artifacts"][0])
            self.write("dependencies.lock.json", lock)
            with self.subTest(failure=failure), self.assertRaises(SecurityError):
                maven_packages(self.root, entry)

    def test_nuget_missing_transitive_changed_version_and_unreviewed_project_fail(self) -> None:
        for failure in ("edge", "version", "checksum", "framework", "project", "project-version-expression", "project-version-range"):
            entry, lock = self.nuget_fixture()
            dependencies = lock["dependencies"]["net8.0"]
            if failure == "edge":
                del dependencies["Fixture.Codec"]
            elif failure == "version":
                dependencies["Fixture.Protocol"]["resolved"] = "1.2.4"
            elif failure == "checksum":
                dependencies["Fixture.Codec"]["contentHash"] = "unknown"
            elif failure == "framework":
                lock["dependencies"]["net9.0"] = dependencies
                del lock["dependencies"]["net8.0"]
            elif failure.startswith("project-version-"):
                project = self.root / "Client.csproj"
                value = "$(UnreviewedVersion)" if failure.endswith("expression") else "[0.1.0, )"
                project.write_text(project.read_text().replace("<Version>0.1.0-alpha.4</Version>",
                                                              "<Version>" + value + "</Version>"))
            else:
                dependencies["unreviewed"] = {"type": "Project"}
            self.write("packages.lock.json", lock)
            with self.subTest(failure=failure), self.assertRaises(SecurityError):
                nuget_packages(self.root, entry)

    def test_nuget_entities_and_hidden_dependency_loading_fail_without_execution(self) -> None:
        entry, _ = self.nuget_fixture()
        for content in ('<!DOCTYPE Project><Project />', '<Project Sdk="Microsoft.NET.Sdk"><Import Project="other.props" /></Project>',
                        '<Project Sdk="Microsoft.NET.Sdk"><PackageDownload Include="hidden" /></Project>'):
            self.write("Client.csproj", content)
            with self.subTest(content=content), self.assertRaises(SecurityError):
                nuget_packages(self.root, entry)

    def runtime_fixture(self, properties: str = "", framework: str = "") -> dict:
        entry, _ = self.nuget_fixture()
        original = (self.root / "Client.csproj").read_text()
        self.write("Client.csproj", original.replace("</PropertyGroup>", properties + "</PropertyGroup>")
                   .replace("</ItemGroup>", framework + "</ItemGroup>"))
        return {**entry, "runtime_identifier": "linux-x64"}

    def test_explicit_dotnet_frameworks_are_pinned_visible_and_never_evaluated(self) -> None:
        entry = self.runtime_fixture('<RuntimeFrameworkVersion>8.0.31</RuntimeFrameworkVersion><RollForward>Disable</RollForward>',
                                     '<FrameworkReference Include="Microsoft.AspNetCore.App" />')
        with patch("tools.security_common.run", side_effect=AssertionError("no MSBuild evaluation")):
            packages = set(nuget_packages(self.root, entry))
        self.assertEqual(packages, {("NuGet", "Fixture.Protocol", "1.2.3"), ("NuGet", "Fixture.Codec", "2.3.4"),
                                   ("NuGet", "Microsoft.NETCore.App.Ref", "8.0.31"),
                                   ("NuGet", "Microsoft.NETCore.App.Runtime.linux-x64", "8.0.31"),
                                   ("NuGet", "Microsoft.AspNetCore.App.Ref", "8.0.31"),
                                   ("NuGet", "Microsoft.AspNetCore.App.Runtime.linux-x64", "8.0.31")})

    def test_runtime_metadata_does_not_allow_inference_floating_versions_or_frameworks(self) -> None:
        version = '<RuntimeFrameworkVersion>8.0.31</RuntimeFrameworkVersion>'
        roll = '<RollForward>Disable</RollForward>'
        for properties, framework in (
            (version, ''), (roll, ''), (version + version + roll, ''),
            (version + roll + roll, ''), (version.replace('8.0.31', '8.0.*') + roll, ''),
            (version.replace('8.0.31', '$(Version)') + roll, ''), (version.replace('8.0.31', '9.0.1') + roll, ''),
            (version + roll.replace('Disable', 'LatestPatch'), ''),
            ('', '<FrameworkReference Include="Microsoft.AspNetCore.App" />'),
            (version + roll, '<FrameworkReference Include="Microsoft.WindowsDesktop.App" />'),
            (version + roll, '<FrameworkReference Include="Microsoft.AspNetCore.App" Version="8.0.31" />'),
            (version + roll, '<FrameworkReference Include="Microsoft.AspNetCore.App" Condition="true" />'),
            (version + roll, '<FrameworkReference Include="Microsoft.AspNetCore.App" /><FrameworkReference Include="Microsoft.AspNetCore.App" />'),
        ):
            entry = self.runtime_fixture(properties, framework)
            with self.subTest(properties=properties, framework=framework), self.assertRaises(SecurityError):
                nuget_packages(self.root, entry)
        for platform in (None, "win-x64", "$(RuntimeIdentifier)"):
            entry = self.runtime_fixture(version + roll)
            entry["runtime_identifier"] = platform
            with self.subTest(platform=platform), self.assertRaises(SecurityError):
                nuget_packages(self.root, entry)

    def test_nuget_new_properties_cannot_hide_msbuild_imports_conditions_or_metadata(self) -> None:
        for original, replacement in (
            ('<Project Sdk="Microsoft.NET.Sdk">', '<Project Sdk="Microsoft.NET.Sdk" InitialTargets="Hidden">'),
            ('<PropertyGroup>', '<PropertyGroup Condition="true">'),
            ('</PropertyGroup>', '<Import Project="hidden.props" /></PropertyGroup>'),
            ('</PropertyGroup>', '<RuntimeFrameworkVersion Condition="true">8.0.31</RuntimeFrameworkVersion></PropertyGroup>'),
            ('</PropertyGroup>', '<RuntimeFrameworkVersion><PackageReference Include="Hidden" Version="1.0.0" /></RuntimeFrameworkVersion></PropertyGroup>'),
            ('Include="Fixture.Protocol"', 'Include="Fixture.Protocol" Update="Hidden"'),
            ('Include="../Models/Models.csproj"', 'Include="../Models/Models.csproj" AdditionalProperties="Hidden=1"'),
            ('Include="../Models/Models.csproj"', 'Include="$(Hidden)/Models.csproj"'),
            ('Include="../Models/Models.csproj"', 'Include="../*/Models.csproj"'),
        ):
            entry, _ = self.nuget_fixture()
            source = (self.root / "Client.csproj").read_text()
            self.write("Client.csproj", source.replace(original, replacement))
            with self.subTest(replacement=replacement), self.assertRaises(SecurityError):
                nuget_packages(self.root, entry)

    def test_nuget_runtime_pins_do_not_replace_missing_locks_or_project_edges(self) -> None:
        entry, lock = self.nuget_fixture()
        del lock["dependencies"]["net8.0"]["models"]
        self.write("packages.lock.json", lock)
        with self.assertRaisesRegex(SecurityError, "incomplete-nuget-project-graph"):
            nuget_packages(self.root, entry)
        entry = self.runtime_fixture('<RuntimeFrameworkVersion>8.0.31</RuntimeFrameworkVersion><RollForward>Disable</RollForward>')
        (self.root / "packages.lock.json").unlink()
        with self.assertRaises(OSError):
            nuget_packages(self.root, entry)

    def test_dotnet_configuration_and_manifest_are_reviewed_byte_identities(self) -> None:
        entry, _ = self.nuget_fixture()
        project = (self.root / "Client.csproj").read_bytes()
        self.write("Transport/Client.csproj", project.decode())
        entry.update(path="Transport/Client.csproj", manifest_sha256=digest(project))
        self.write("global.json", {"sdk": {"version": "8.0.425", "rollForward": "disable"}})
        self.write("nuget.transport.config", '<configuration><packageSources><clear /></packageSources></configuration>')
        entry["configuration"] = [{"path": path, "sha256": digest((self.root / path).read_bytes())}
                                  for path in ("global.json", "nuget.transport.config")]
        self.assertEqual(len(nuget_packages(self.root, entry)), 2)
        for path in ("global.json", "nuget.transport.config", "Transport/Client.csproj"):
            original = (self.root / path).read_bytes()
            (self.root / path).write_bytes(original + b" ")
            with self.subTest(path=path), self.assertRaises(SecurityError):
                nuget_packages(self.root, entry)
            (self.root / path).write_bytes(original)
        entry["configuration"].pop()
        with self.assertRaisesRegex(SecurityError, "invalid-dotnet-configuration"):
            nuget_packages(self.root, entry)

    def test_actual_dotnet_projects_have_complete_registered_package_and_runtime_graphs(self) -> None:
        root = Path(__file__).resolve().parents[2]
        packages, records = inventory(root)
        observed = {(item.name, item.version) for item in packages if item.path.startswith("sdk/dotnet/")}
        self.assertEqual(observed, {("Google.Protobuf", "3.37.0"), ("Grpc.Core.Api", "2.85.0"), ("Grpc.Tools", "2.86.0"),
                                   ("Microsoft.NETCore.App.Ref", "8.0.34"), ("Microsoft.NETCore.App.Runtime.linux-x64", "8.0.34"),
                                   ("Microsoft.AspNetCore.App.Ref", "8.0.34"), ("Microsoft.AspNetCore.App.Runtime.linux-x64", "8.0.34")})
        self.assertEqual(sum(item["coverage"] == "OSV" for item in records if item["path"].startswith("sdk/dotnet/")), 11)

    def test_dotnet_legacy_absence_cannot_hide_partial_transport_or_orphan_configuration(self) -> None:
        from tools.security_common import tracked_paths
        root = Path(__file__).resolve().parents[2]
        owned = ("sdk/dotnet/Latent.Sdk.Transport/", "sdk/dotnet/Latent.Sdk.Transport.Tests/", "sdk/dotnet/Latent.Sdk.ProviderWorkflow/",
                 "sdk/dotnet/Latent.Sdk.OrderDraftEdit/", "sdk/dotnet/Latent.Sdk.OrderDraftRecovery/",
                 *(f"sdk/dotnet/Latent.Sdk.Phase4Real{name}/" for name in ("Command", "LostRejection", "LostResponse", "Node", "Rejection", "Scope")))
        config = {"sdk/dotnet/global.json", "sdk/dotnet/nuget.transport.config"}
        legacy = [path for path in tracked_paths(root) if not path.startswith(owned) and path not in config]
        with patch("tools.security_inventory.tracked_paths", return_value=legacy):
            packages, records = inventory(root)
        self.assertFalse(any(item.path.startswith("sdk/dotnet/") for item in packages))
        self.assertEqual(sum(item["coverage"] == "not-shipped-at-source-revision" and item["path"].startswith("sdk/dotnet/") for item in records), len(owned))
        for extra in (*config, "sdk/dotnet/Latent.Sdk.Transport/README.md", "sdk/dotnet/Latent.Sdk.Phase4RealNode/README.md",
                      "sdk/dotnet/Latent.Sdk.OrderDraftEdit/packages.lock.json",
                      "sdk/dotnet/Latent.Sdk.OrderDraftRecovery/README.md"):
            with self.subTest(extra=extra), patch("tools.security_inventory.tracked_paths", return_value=[*legacy, extra]), self.assertRaises(SecurityError):
                inventory(root)

    def test_task_wait_context_fixture_has_exact_no_package_manifest_and_cannot_hide_mutations_or_orphans(self) -> None:
        import xml.etree.ElementTree as xml
        from tools.security_common import POLICY, read_file
        from tools.security_common import tracked_paths
        root = Path(__file__).resolve().parents[2]
        directory = "sdk/dotnet-guest/tests/fixtures/task-wait-context-control"
        path = directory + "/ContextControl.csproj"
        checksum = "cdd6f0b4e4b9c72196431282fc7f42508e52e0f6a10b88a948a157bbdabd220b"
        configuration = json.loads(read_file(POLICY, "inventory.json"))
        entries = [item for item in configuration["manifests"] if item["path"] == path]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["kind"], "no-external-packages")
        self.assertEqual(entries[0]["sha256"], checksum)
        self.assertEqual(entries[0]["absent_when_directory_missing"], directory)
        original = read_file(root, path)
        self.assertEqual(digest(original.replace(b"\r\n", b"\n")), checksum)
        project = xml.fromstring(original)
        self.assertEqual(project.attrib, {"Sdk": "Microsoft.NET.Sdk"})
        self.assertEqual([item.tag for item in project], ["PropertyGroup"])
        self.assertEqual({item.tag: item.text for item in project[0]}, {
            "OutputType": "Exe", "TargetFramework": "net10.0",
            "ImplicitUsings": "enable", "Nullable": "enable"})
        for tag in ("PackageReference", "ProjectReference", "Reference", "Import"):
            self.assertEqual(list(project.iter(tag)), [])
        _, records = inventory(root)
        selected = [item for item in records if item["path"] == path]
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["coverage"], "reviewed-no-external-packages")
        self.assertEqual(selected[0]["packages"], 0)
        for change in (b'<PackageReference Include="Unreviewed" Version="1.0.0" />',
                       b'<ProjectReference Include="outside.csproj" />',
                       b'<Reference Include="Outside" HintPath="outside.dll" />',
                       b'<Import Project="unreviewed.props" />'):
            mutated = original.replace(b"</Project>", change + b"</Project>")
            def changed(repo, name, *limits):
                return mutated if repo == root and name == path else read_file(repo, name, *limits)
            with self.subTest(change=change), \
                 patch("tools.security_inventory.read_file", side_effect=changed), \
                 self.assertRaisesRegex(SecurityError, "unreviewed-sdk-manifest-change"):
                inventory(root)
        legacy = [name for name in tracked_paths(root) if not name.startswith(directory + "/")]
        with patch("tools.security_inventory.tracked_paths", return_value=legacy):
            _, records = inventory(root)
        selected = [item for item in records if item["path"] == path]
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["coverage"], "not-shipped-at-source-revision")
        for extra in (directory + "/Program.cs", directory + "/Nested.csproj"):
            with self.subTest(extra=extra), \
                 patch("tools.security_inventory.tracked_paths", return_value=[*legacy, extra]), \
                 self.assertRaises(SecurityError):
                inventory(root)

    def test_finite_wait_and_c_feature_fixture_manifests_are_exact_and_covered(self) -> None:
        import xml.etree.ElementTree as xml
        from tools.security_common import POLICY, read_file
        root = Path(__file__).resolve().parents[2]
        context = "sdk/dotnet-guest/tests/fixtures/task-wait-finite-context-control/FiniteContextControl.csproj"
        il = "sdk/dotnet-guest/tests/fixtures/task-wait-finite-il-control/FiniteIlControl.csproj"
        cmake = "tools/tests/fixtures/c-feature-probe/CMakeLists.txt"
        expected = {
            context: "cdd6f0b4e4b9c72196431282fc7f42508e52e0f6a10b88a948a157bbdabd220b",
            il: "5bf4549e9c5a199e345ceed8aedfe7432ce19062b0b561ff63202b19afcf1043",
            cmake: "70969017b26755cdffc4f87aca345f69b90abbdbafd21bb1b3d055d883a56aa8",
        }
        configuration = json.loads(read_file(POLICY, "inventory.json"))
        for path, checksum in expected.items():
            with self.subTest(path=path):
                entries = [entry for entry in configuration["manifests"] if entry["path"] == path]
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["kind"], "no-external-packages")
                self.assertEqual(entries[0]["sha256"], checksum)
                self.assertEqual(entries[0]["absent_when_directory_missing"], str(Path(path).parent).replace("\\", "/"))
                self.assertEqual(digest(read_file(root, path).replace(b"\r\n", b"\n")), checksum)
        for path in (context, il):
            project = xml.fromstring(read_file(root, path))
            for tag in ("PackageReference", "ProjectReference", "Import"):
                self.assertEqual(list(project.iter(tag)), [])
            references = [item.attrib for item in project.iter("Reference")]
            self.assertEqual(references, [] if path == context else
                             [{"Include": "Mono.Cecil", "HintPath": "$(LsfCecilPath)"}])
        packages, records = inventory(root)
        self.assertEqual({item["path"] for item in records if item["path"] in expected}, set(expected))
        self.assertTrue(all(item["packages"] == 0 for item in records if item["path"] in expected))
        self.assertIn(Package("NuGet", "Microsoft.NET.ILLink.Tasks", "10.0.0",
                              "sdk/dotnet-guest/probes/smoke/packages.lock.json"), packages)
        original = read_file(root, il)
        changed_il = original.replace(b"$(LsfCecilPath)", b"outside.dll")
        self.assertNotEqual(original, changed_il)
        def changed(repo, name, *limits):
            return changed_il if repo == root and name == il else read_file(repo, name, *limits)
        with patch("tools.security_inventory.read_file", side_effect=changed), \
             self.assertRaisesRegex(SecurityError, "unreviewed-sdk-manifest-change"):
            inventory(root)

    def test_http_error_helpers_keep_exact_manifest_pins_and_the_scanned_compiler_dependency(self) -> None:
        import xml.etree.ElementTree as xml
        from tools.security_common import POLICY, read_file
        root = Path(__file__).resolve().parents[2]
        configuration = json.loads(read_file(POLICY, "inventory.json"))
        expected = {
            "sdk/dotnet-guest/probes/http-errors/HttpErrorsProbe.csproj":
                "766809881ad0b7ff2ce3a59edf7a24de0a86d4869b455e27d3f3e9368fde1546",
            "sdk/dotnet-guest/tools/http-errors/HttpErrors.csproj":
                "e3fad71faabbb15be837c9661a8c9cf394f98123009b289112b228200bf3acba",
            "sdk/dotnet-guest/tests/fixtures/managed-work-state-control/Control.csproj":
                "e6a82918ae0965ae9267a2e167fd90001fdc02195874d76b6cbf94046d6e0ffd",
            "sdk/dotnet-guest/tests/fixtures/http-abort-control/Control.csproj":
                "6845b7563965c28e1529239aac8b1ea3c814192c938c74f719eb020d215c50a2",
            "sdk/dotnet-guest/tests/fixtures/managed-timer-state-control/Control.csproj":
                "b98c105dbc08bba94f2d49a3d28e10f4ce2d197f9b52a1939c82adf446f35a3c",
        }
        for path, checksum in expected.items():
            with self.subTest(path=path):
                entries = [item for item in configuration["manifests"] if item["path"] == path]
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["kind"], "no-external-packages")
                self.assertEqual(entries[0]["sha256"], checksum)
                self.assertEqual(entries[0]["absent_when_directory_missing"], str(Path(path).parent).replace("\\", "/"))
                payload = read_file(root, path).replace(b"\r\n", b"\n")
                self.assertEqual(digest(payload), checksum)
                project = xml.fromstring(payload)
                self.assertEqual(list(project.iter("PackageReference")), [])
                self.assertEqual(list(project.iter("ProjectReference")), [])
        packages, records = inventory(root)
        helper = xml.fromstring(read_file(root, "sdk/dotnet-guest/tools/http-errors/HttpErrors.csproj"))
        self.assertEqual([item.attrib for item in helper.iter("Compile")],
                         [{"Include": "Program.cs"}, {"Include": "TaskWait.cs"}, {"Include": "AggregateTaskWait.cs"}, {"Include": "MonitorCondition.cs"}, {"Include": "IdleTimerDriver.cs"}, {"Include": "ClosedFilesystem.cs"}, {"Include": "StandardSocket.cs"}, {"Include": "GuestHostName.cs"}, {"Include": "ManagedWorkRuntime.cs"}, {"Include": "ManagedWorkTimers.cs"}, {"Include": "ManagedWorkBindings.cs"}, {"Include": "ManagedWorkCopy.cs"}, {"Include": "ManagedWorkContext.cs"}, {"Include": "ManagedWorkHooks.cs"}, {"Include": "ManagedWorkPort.cs"}, {"Include": "ManagedHttpWork.cs"}])
        references = [item.attrib for item in helper.iter("Reference")]
        self.assertEqual(references, [{"Include": "Mono.Cecil", "HintPath": "$(LsfCecilPath)"}])
        self.assertIn(Package("NuGet", "Microsoft.NET.ILLink.Tasks", "10.0.0",
                              "sdk/dotnet-guest/probes/smoke/packages.lock.json"), packages)
        self.assertEqual({item["path"] for item in records if item["path"] in expected}, set(expected))
        self.assertTrue(all(item["packages"] == 0 for item in records if item["path"] in expected))

    def test_http_error_manifest_changes_cannot_add_a_package_import_or_replace_cecil(self) -> None:
        from tools.security_common import read_file
        root = Path(__file__).resolve().parents[2]
        paths = ("sdk/dotnet-guest/probes/http-errors/HttpErrorsProbe.csproj",
                 "sdk/dotnet-guest/tools/http-errors/HttpErrors.csproj",
                 "sdk/dotnet-guest/tests/fixtures/managed-work-state-control/Control.csproj",
                 "sdk/dotnet-guest/tests/fixtures/http-abort-control/Control.csproj",
                 "sdk/dotnet-guest/tests/fixtures/managed-timer-state-control/Control.csproj")
        for path in paths:
            original = read_file(root, path)
            for change in (b'<PackageReference Include="Unreviewed" Version="1.0.0" />',
                           b'<Import Project="unreviewed.props" />',
                           b'<Reference Include="Other.Cecil" HintPath="outside.dll" />'):
                mutated = original.replace(b"</Project>", change + b"</Project>")
                def changed(repo, name, *limits):
                    return mutated if repo == root and name == path else read_file(repo, name, *limits)
                with self.subTest(path=path, change=change), \
                     patch("tools.security_inventory.read_file", side_effect=changed), \
                     self.assertRaisesRegex(SecurityError, "unreviewed-sdk-manifest-change"):
                    inventory(root)

    def test_http_error_legacy_directory_absence_cannot_hide_partial_or_orphan_manifests(self) -> None:
        from tools.security_common import tracked_paths
        root = Path(__file__).resolve().parents[2]
        owned = ("sdk/dotnet-guest/probes/http-errors/", "sdk/dotnet-guest/tools/http-errors/",
                 "sdk/dotnet-guest/tests/fixtures/managed-work-state-control/",
                 "sdk/dotnet-guest/tests/fixtures/http-abort-control/",
                 "sdk/dotnet-guest/tests/fixtures/managed-timer-state-control/")
        legacy = [path for path in tracked_paths(root) if not path.startswith(owned)]
        with patch("tools.security_inventory.tracked_paths", return_value=legacy):
            packages, records = inventory(root)
        self.assertEqual({item["path"] for item in records
                          if item["path"].startswith(owned) and item["coverage"] == "not-shipped-at-source-revision"},
                         {"sdk/dotnet-guest/probes/http-errors/HttpErrorsProbe.csproj",
                          "sdk/dotnet-guest/tools/http-errors/HttpErrors.csproj",
                          "sdk/dotnet-guest/tests/fixtures/managed-work-state-control/Control.csproj",
                          "sdk/dotnet-guest/tests/fixtures/http-abort-control/Control.csproj",
                          "sdk/dotnet-guest/tests/fixtures/managed-timer-state-control/Control.csproj"})
        self.assertIn(Package("NuGet", "Microsoft.NET.ILLink.Tasks", "10.0.0",
                              "sdk/dotnet-guest/probes/smoke/packages.lock.json"), packages)
        for prefix in owned:
            for extra in (prefix + "README.md", prefix + "unexpected.csproj", prefix + "packages.lock.json"):
                with self.subTest(extra=extra), \
                     patch("tools.security_inventory.tracked_paths", return_value=[*legacy, extra]), \
                     self.assertRaisesRegex(SecurityError, "unreviewed-or-missing-dependency-manifest"):
                    inventory(root)

    def test_c_unknown_dependency_url_or_source_commit_fails(self) -> None:
        for failure in ("extra", "url", "commit", "purl", "digest"):
            lock = self.c_fixture()
            if failure == "extra":
                lock["unreviewed"] = lock["nghttp2"]
            elif failure == "url":
                lock["h2"]["url"] = "https://mirror.invalid/h2-1.2.3.whl"
            elif failure == "commit":
                lock["nghttp2"]["commit"] = "main"
            elif failure == "purl":
                lock["protoc"]["purl"] = "pkg:github/protocolbuffers/protobuf@main"
            else:
                lock["nanopb"]["sha256"] = "unknown"
            self.write("dependencies.lock.json", lock)
            with self.subTest(failure=failure), self.assertRaises(SecurityError):
                c_packages(self.root, "dependencies.lock.json")

    def test_c_legacy_interface_allowance_is_bound_to_every_tree_byte(self) -> None:
        self.write("sdk/c/interface.h", "int fixture(void);\n")
        identities = [["sdk/c/interface.h", digest(b"int fixture(void);\n")]]
        entry = {"path": "sdk/c/dependencies.lock.json", "legacy_tree_sha256": [digest(json.dumps(identities, separators=(",", ":")).encode())]}
        self.assertTrue(legacy_c_tree(self.root, entry, {"sdk/c/interface.h"}))
        self.write("sdk/c/interface.h", "int changed(void);\n")
        with self.assertRaisesRegex(SecurityError, "unreviewed-legacy-c-tree"):
            legacy_c_tree(self.root, entry, {"sdk/c/interface.h"})
        self.assertFalse(legacy_c_tree(self.root, entry, {entry["path"]}))

    def test_c_bundled_runtime_cannot_disappear_or_hide_unreviewed_sources(self) -> None:
        for failure in ("missing", "empty", "duplicate", "name", "role", "commit", "url", "file", "digest"):
            lock = self.c_fixture()
            bundled = lock["nghttp2"]["bundled"]
            if failure == "missing":
                del lock["nghttp2"]["bundled"]
            elif failure == "empty":
                bundled.clear()
            elif failure == "duplicate":
                bundled.append(dict(bundled[0]))
            elif failure in ("name", "role", "commit", "url"):
                bundled[0][failure] = "unreviewed"
            elif failure == "file":
                bundled[0]["files"]["lib/unreviewed.c"] = "a" * 64
            else:
                bundled[0]["files"]["lib/sfparse.c"] = "unknown"
            self.write("dependencies.lock.json", lock)
            with self.subTest(failure=failure), self.assertRaises(SecurityError):
                c_packages(self.root, "dependencies.lock.json")

    def test_source_commits_use_osv_commit_queries_and_keep_attribution(self) -> None:
        package = Package("GIT", "https://github.com/fixture/source", "a" * 40, "sdk/c/dependencies.lock.json")
        requests = []
        def transport(payload: bytes) -> tuple[bytes, str]:
            requests.append(json.loads(payload))
            return b'{"results":[{"vulns":[{"id":"OSV-fixture-only","modified":"2026-09-19T00:00:00Z"}]}]}', format_datetime(datetime.now(timezone.utc), usegmt=True)
        findings, receipts = query_osv([package], transport)
        self.assertEqual(requests, [{"queries": [{"commit": "a" * 40}]}])
        self.assertEqual(findings[0].path, "sdk/c/dependencies.lock.json")
        self.assertEqual(receipts[0]["packages"], 1)

    def test_custom_resolved_graph_and_nuget_sources_select_dependency_scan(self) -> None:
        for path in ("sdk/go/dependencies.lock.json", "sdk/java-client/dependencies.lock.json", "sdk/c/dependencies.lock.json",
                     "sdk/dotnet/nuget.transport.config", "sdk/dotnet/global.json", "website/package-lock.json"):
            with self.subTest(path=path):
                self.assertTrue(is_manifest(path))

    def test_isolated_rust_fixture_requires_reviewed_manifest_and_its_own_lock(self) -> None:
        manifest = '[package]\nname="fixture"\nversion="0.0.0"\n[workspace]\n'
        lock = 'version=4\n[[package]]\nname="fixture"\nversion="0.0.0"\n'
        self.write("tools/fixture/Cargo.toml", manifest)
        self.write("tools/fixture/Cargo.lock", lock)
        entry = {"path": "tools/fixture/Cargo.toml", "lock": "tools/fixture/Cargo.lock",
                 "isolated": True, "manifest_sha256": digest(manifest.encode())}
        covered, record = cargo_inventory(self.root, entry)
        self.assertEqual(covered, {entry["path"], entry["lock"]})
        self.assertEqual(record["packages"], 1)
        self.assertEqual(record["coverage"], "RustSec")
        self.write(entry["path"], manifest + '[dependencies]\nunreviewed="1"\n')
        with self.assertRaisesRegex(SecurityError, "unreviewed-isolated-cargo-manifest"):
            cargo_inventory(self.root, entry)

    def test_rustsec_audits_every_tracked_lock_without_hiding_fixture_findings(self) -> None:
        paths = ["Cargo.lock", "tools/fixture/Cargo.lock"]
        for path in paths:
            self.write(path, 'version=4\n[[package]]\nname="fixture"\nversion="0.0.0"\n')
        observed = []
        def audit(payload, path, binary, database, identity, scratch):
            observed.append(path)
            return (["fixture-finding"] if path != "Cargo.lock" else []), {"lock_sha256": digest(payload), "packages": 1}
        with patch("tools.security_advisories.tracked_paths", return_value=[*paths, "docs/Cargo.lock.fixture"]), \
             patch("tools.security_advisories.verify_tool", return_value=self.root / "cargo-audit"), \
             patch("tools.security_advisories.fetch_rustsec", return_value=(self.root / "database", {"commit": "a" * 40})), \
             patch("tools.security_advisories.audit_lock", side_effect=audit):
            findings, receipt = rustsec(self.root, self.root, self.root)
        self.assertEqual(observed, paths)
        self.assertEqual(findings, ["fixture-finding"])
        self.assertEqual([row["path"] for row in receipt["locks"]], paths)
        with patch("tools.security_advisories.tracked_paths", return_value=[paths[1]]):
            with self.assertRaisesRegex(SecurityError, "missing-or-excessive-rust-lockfiles"):
                rustsec(self.root, self.root, self.root)


if __name__ == "__main__":
    unittest.main()
