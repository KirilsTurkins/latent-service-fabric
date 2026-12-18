"""A design-time project and a bounded Roslyn check, independent of NativeAOT."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as xml

from tools import dotnet_application_dependencies as nuget
from tools.dev_workflow.common import require
from tools.dotnet_guest import retirement, runtime
from tools.dotnet_guest.project import validate
from tools.dotnet_guest.resources import msbuild_literal
from tools.dotnet_guest.sdk import install
from tools.guest_compatibility_build import interface_names
from tools.guest_dependency_inputs import read_native
from tools.rust_capsule_project import ROOT


def references(workspace):
    """Select passive compile assets using exactly the reviewed target graph."""
    closure = workspace.closure
    if not closure:
        return []
    lock = closure.lock
    _, packages, artifacts = nuget.validate_selection(
        workspace.inputs.files, lock["selection"], nuget.native_json(read_native(closure, nuget.LOCK, nuget.MAX_NATIVE_JSON)),
        nuget.native_json(read_native(closure, nuget.ASSETS, nuget.MAX_NATIVE_JSON)), lock["artifacts"])
    result = []
    for package in packages:
        identity = package["package"] + "/" + package["version"]
        artifact = artifacts[identity]
        require(artifact["role"] == "application" and not package["executableAssets"],
                "editor-requires-passive-nuget-assets")
        targets = package["targets"]
        selected = targets.get("net10.0/wasi-wasm", targets.get("net10.0", {}))
        for name in sorted(selected.get("compile", {})):
            if Path(name).name == "_._":
                continue
            require(name.lower().endswith(".dll") and not name.lower().startswith("analyzers/"),
                    "editor-requires-compile-assemblies")
            content = (closure.work / artifact["mount"] / name).read_bytes()
            nuget.managed_image(content)
            target = workspace.data / "references" / identity / Path(name).name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(content)
            result.append(target)
    return result


def sources(workspace, world):
    # Execute only the installed generator. Its bytes and helper must agree
    # with those selected by the application's immutable SDK capture.
    for name in ("tools/dotnet_guest_bindings.py", "tools/dotnet_guest/async_exports.py"):
        require((ROOT / name).read_bytes() == workspace.inputs.files["vendor/lsf/" + name],
                "dotnet-editor-binding-generator-mismatch")
    wasm = workspace.sdk / "bin/wasm-tools"
    wit = workspace.work / "wit"
    graph = workspace.generate("declared-runtime-wit", wasm, "component", "wit", wit, "--json")
    declared = interface_names(json.loads(graph), world)["imports"]
    runtime.select(declared, [])
    host = SimpleNamespace(run=workspace.generate, wasm=wasm, commands=workspace)
    source, _ = retirement.prepare(host, wit, world, workspace.output / "retirement-port", declared)
    generated = workspace.data / "generated"
    workspace.environment.update(LSF_WIT_BINDGEN=str(workspace.sdk / "bin/wit-bindgen"), LSF_WASM_TOOLS=str(wasm))
    workspace.generate("bindings", "python", "-I", "-B", ROOT / "tools/dotnet_guest_bindings.py",
                       "c-sharp", source, "--world", world, "--runtime", "native-aot",
                       "--with-wit-results", "--out-dir", generated)
    facades = workspace.data / "lsf"
    install(workspace.work / "vendor/lsf/sdk/dotnet-guest", generated, facades)
    return sorted(generated.glob("*.cs")) + sorted(facades.glob("*.cs"))


def design_project(workspace, generated, assemblies):
    project = xml.Element("Project")
    # Set guards before the explicit SDK imports. Implicit Project Sdk=...
    # would already have imported parent Directory.Build.props at this point.
    properties = xml.SubElement(project, "PropertyGroup")
    settings = {name: "false" for name in (*nuget.IMPORT_GUARDS, "ImportDirectoryPackagesProps",
        "EnableDefaultItems", "EnableNETAnalyzers", "RunAnalyzers", "RunAnalyzersDuringBuild",
        "RunAnalyzersDuringLiveAnalysis", "UseSharedCompilation", "NuGetAudit")}
    settings.update(BaseIntermediateOutputPath="obj/", MSBuildProjectExtensionsPath="$(MSBuildThisFileDirectory)obj/",
                    BaseOutputPath="bin/", RestoreConfigFile="$(MSBuildThisFileDirectory)NuGet.Config",
                    RestorePackagesPath="$(MSBuildThisFileDirectory)packages/", TargetFramework="net10.0",
                    OutputType="Library", Nullable="enable", AllowUnsafeBlocks="true")
    for name, value in settings.items():
        xml.SubElement(properties, name).text = value
    xml.SubElement(project, "Import", Project="Sdk.props", Sdk="Microsoft.NET.Sdk")
    items = xml.SubElement(project, "ItemGroup")
    for path in workspace.sources(".cs"):
        include = Path(os.path.relpath(path, workspace.destination)).as_posix()
        xml.SubElement(items, "Compile", Include=msbuild_literal(include),
                       Link=msbuild_literal(path.relative_to(workspace.application).as_posix()))
    for path in generated:
        xml.SubElement(items, "Compile", Include=msbuild_literal(path.relative_to(workspace.data).as_posix()))
    for path in assemblies:
        ref = xml.SubElement(items, "Reference", Include=msbuild_literal(path.stem))
        xml.SubElement(ref, "HintPath").text = msbuild_literal(path.relative_to(workspace.data).as_posix())
        xml.SubElement(ref, "Private").text = "false"
    xml.SubElement(project, "Import", Project="Sdk.targets", Sdk="Microsoft.NET.Sdk")
    xml.indent(project)
    entry = "Capsule.Editor.csproj"
    xml.ElementTree(project).write(workspace.data / entry, encoding="utf-8")
    (workspace.data / "NuGet.Config").write_bytes(
        b"<configuration><packageSources><clear /></packageSources></configuration>\n")
    return entry


def prepare(workspace):
    project, _, _ = validate(workspace.inputs.files)
    assemblies = references(workspace)
    generated = sources(workspace, project["world"])
    entry = design_project(workspace, generated, assemblies)
    # Invoke the installed compiler directly. No restore, workload resolver,
    # MSBuild evaluation or analyzer discovery is needed to diagnose the handler.
    tools = workspace.managed(lambda path: path.startswith(("dotnet/host/", "dotnet/shared/Microsoft.NETCore.App/",
        "dotnet/packs/Microsoft.NETCore.App.Ref/")) or path == "dotnet/dotnet" or
        path.startswith("dotnet/sdk/") and "/Roslyn/bincore/" in path)
    root = tools / "dotnet"
    csc, = root.glob("sdk/10.*/Roslyn/bincore/csc.dll")
    framework, = root.glob("packs/Microsoft.NETCore.App.Ref/*/ref/net10.0")
    selected = sorted(framework.glob("*.dll")) + assemblies
    workspace.environment.update(DOTNET_ROOT=str(root), DOTNET_CLI_HOME=str(workspace.scratch),
                                 DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1", DOTNET_MULTILEVEL_LOOKUP="0")
    result = workspace.execute(root / "dotnet", "exec", csc, "-noconfig", "-nostdlib+", "-nologo", "-unsafe+",
                               "-nullable:enable", "-target:library", "-out:" + str(workspace.scratch / "Capsule.dll"),
                               *("-reference:" + str(path) for path in selected), *generated, *workspace.sources(".cs"))
    if result.returncode:
        return entry, (result.stdout + result.stderr).decode(errors="replace").replace(
            str(workspace.data), str(workspace.destination)) or "Roslyn check failed"
    return entry, ""
