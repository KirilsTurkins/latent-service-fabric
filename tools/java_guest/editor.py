"""Offline Java 25 editor classpath and source check, without Gradle or TeaVM."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil

from tools.dev_workflow.common import require
from tools.java_application_dependencies import classpath
from tools.java_capsule_project import ACTIVATION_PROFILES, FIBER_IO_PROFILE, selected_runtime_profile, validate
from tools.java_guest import bindings, facilities, sdk as guest_sdk
from tools.stage_runtime_wit import copy_wit_tree, dependencies


def pinned_classes(workspace, sdk, activation):
    # The Gradle cache also contains Gradle plugins and compiler services.
    # Admit only the explicitly pinned classes referenced by guest sources.
    rows = json.loads((sdk / "feasibility/dependencies.lock.json").read_bytes())["artifacts"]
    selected = {}
    for name in (("teavm-interop", "teavm-core") if activation else ("teavm-interop",)):
        row, = [r for r in rows if r["path"].startswith(f"org/teavm/{name}/") and r["path"].endswith(".jar")]
        selected[Path(row["path"]).name] = row
    tools = workspace.managed(lambda path: path.startswith("jdk/") or
                              (path.startswith("gradle-cache/") and Path(path).name in selected))
    jars = []
    for name, row in selected.items():
        jar, = (tools / "gradle-cache").rglob(name)
        raw = jar.read_bytes()
        require(len(raw) == row["size"] and hashlib.sha256(raw).hexdigest() == row["sha256"],
                "java-editor-sdk-jar-pin")
        target = workspace.data / name
        target.write_bytes(raw)
        jars.append(target)
    return tools / "jdk/bin/javac", jars


def generated_sources(workspace, sdk, project, profile):
    wit, staged = workspace.work / "wit", workspace.scratch / "wit"
    copy_wit_tree(wit, staged)
    for package in dependencies(wit, workspace.work / "vendor/lsf/wit/platform"):
        copy_wit_tree(package, staged / "deps" / package.name)
    output = workspace.scratch / "bindings"
    activation = profile in ACTIVATION_PROFILES
    bindings.generate(workspace.generate, staged, project["world"], output,
                      activation_profile=activation, fiber_io_profile=profile == FIBER_IO_PROFILE)
    root = workspace.data / "generated"
    folders = ["runtime", "facilities"]
    if activation:
        folders.append("fibers")
    if "server" in project:
        folders.append("server")
    for folder in folders:
        for path in (sdk / folder / "dev").rglob("*.java"):
            target = root / path.relative_to(sdk / folder)
            require(not target.exists(), "java-editor-sdk-collision")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    target = root / "dev/latent/generated/Bindings.java"
    target.parent.mkdir(parents=True)
    shutil.copyfile(output / target.name, target)
    guest_sdk.install(sdk, output, root)
    facilities.stage(sdk, output, root)
    facilities.stage_logging(sdk, output, root)
    return root


def prepare(workspace):
    project, _, _ = validate(workspace.inputs.files)
    profile = selected_runtime_profile(project)
    sdk = workspace.work / "vendor/lsf/sdk/java-guest"
    generated = generated_sources(workspace, sdk, project, profile)
    javac, jars = pinned_classes(workspace, sdk, profile in ACTIVATION_PROFILES)
    reviewed, _ = classpath(workspace.closure, workspace.data / "reviewed")
    jars.extend(reviewed)

    owner = workspace.inputs.dependency_root
    local = workspace.destination.relative_to(owner)
    entry = "Capsule.code-workspace"
    settings = {
        "java.import.gradle.enabled": False, "java.import.maven.enabled": False,
        "java.project.sourcePaths": [(workspace.application / "src").relative_to(owner).as_posix(),
                                     (local / "generated").as_posix()],
        "java.project.referencedLibraries": [(local / jar.relative_to(workspace.data)).as_posix() for jar in jars],
        "java.project.outputPath": (local / "classes").as_posix(),
    }
    (workspace.data / entry).write_text(json.dumps({
        "folders": [{"path": Path(os.path.relpath(owner, workspace.destination)).as_posix()}],
        "settings": settings}, indent=2) + "\n", encoding="utf-8")
    # javac gets exactly the selected sources. No discovery, application build
    # scripts, processor path, ambient CLASSPATH or implicit source compilation.
    empty = workspace.scratch / "empty"
    empty.mkdir()
    result = workspace.execute(javac, "-J-Dfile.encoding=UTF-8", "--release", "25", "-encoding", "UTF-8",
                               "-proc:none", "-implicit:none", "--source-path", empty, "--class-path",
                               os.pathsep.join(map(str, jars)), "-d", workspace.scratch / "classes",
                               *workspace.sources(".java"), *sorted(generated.rglob("*.java")))
    if result.returncode:
        return entry, (result.stderr + result.stdout).decode(errors="replace").replace(
            str(workspace.data), str(workspace.destination)) or "javac failed"
    return entry, ""
