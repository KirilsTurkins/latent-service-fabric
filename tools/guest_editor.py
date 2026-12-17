"""Regenerate local language-service inputs from a verified installed guest toolkit."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile

from tools import application_dependencies
from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.dev_workflow import paths
from tools.dev_workflow.common import require
from tools.guest_authoring_install import verified_project


class Workspace:
    """Tools run on fresh staging. No compiler reads a previous editor directory."""

    def __init__(self, payload, inputs, scratch: Path, data: Path, destination: Path):
        self.sdk = payload / "sdk"
        self.inputs = inputs
        self.application = inputs.application
        self.scratch, self.data, self.destination = scratch, data, destination
        self.work = scratch / "project"
        self.output = scratch / "output"
        self.output.mkdir()
        for name, raw in inputs.files.items():
            target = self.work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(raw)
        self.environment = build_environment(scratch)
        self.environment.update(PATH=str(self.sdk / "bin") + os.pathsep + os.defpath,
                                HOME=str(scratch), USERPROFILE=str(scratch), LC_ALL="C.UTF-8")
        self.closure = application_dependencies.prepare(
            inputs.dependency_root, self.work, self.output, inputs.language)

    def verify(self):
        if self.closure is not None:
            self.closure.check_unchanged()
        self.inputs.check_unchanged()

    def managed(self, include):
        from tools.dev_managed_tools import unpack
        return unpack(self.sdk, self.scratch / "managed", lambda: None, include=include)

    def execute(self, *args):
        return run_bounded_result(list(map(str, args)), self.work, self.environment, 120, 4 * 1024 * 1024)

    def generate(self, stage, tool, *args):
        result = self.execute(self.sdk / "bin" / tool, *args)
        if result.returncode:
            raise ValueError(f"{stage} failed\n" + result.stderr.decode(errors="replace")[:4096])
        return result.stdout

    def sources(self, suffix):
        return [self.application / name for name in sorted(self.inputs.files)
                if name.startswith("src/") and name.endswith(suffix)]


def editor_parent(owner: Path, descriptor: dict) -> Path:
    reserved = {".latent"}
    if descriptor["language"] == "typescript":
        reserved.add("tsconfig.json")
    require(all(paths.alias(name.split("/")[0]) not in reserved for name in
                [*descriptor["inputRoots"], descriptor["build"]["workingDirectory"]]),
            "editor-files-must-be-outside-inputs")
    parent = owner / ".latent" / "editor"
    for folder in (parent.parent, parent):
        if not os.path.lexists(folder):
            paths.new_directory(folder)
        with paths.directory(folder):
            pass
    paths.private_root(parent)
    return parent


def publish(data, destination):
    """Replace only this command's private output, never merge in old files."""
    marker = b"latent.dev.editor.v1\n"
    paths.write_new(data / ".generated", marker)
    previous = data.parent / "previous"
    if os.path.lexists(destination):
        paths.private_root(destination)
        require(paths.read(destination, ".generated", 64) == marker, "unowned-editor-directory")
        paths.publish_directory(destination, previous, "concurrent-editor-refresh")
    try:
        paths.publish_directory(data, destination, "concurrent-editor-refresh")
    except Exception:
        if previous.exists() and not os.path.lexists(destination):
            paths.publish_directory(previous, destination, "concurrent-editor-refresh")
        raise


def refresh(payload, inputs, descriptor, adapter):
    owner = inputs.dependency_root
    parent = editor_parent(owner, descriptor)
    destination = parent / inputs.language
    with tempfile.TemporaryDirectory(prefix="lsf-editor-") as private, \
            tempfile.TemporaryDirectory(prefix=".refresh-", dir=parent) as staging:
        data = Path(staging) / "data"
        paths.new_directory(data)
        workspace = Workspace(payload, inputs, Path(private), data, destination)
        entry, diagnostics = adapter.prepare(workspace)
        require((data / entry).is_file(), "missing-editor-entry")
        workspace.verify()
        publish(data, destination)
        if inputs.language == "typescript":
            adapter.connect(owner)
        return destination / entry, diagnostics


def command(project, language):
    try:
        if language == "c":
            from tools.c_guest import editor
        elif language == "java":
            from tools.java_guest import editor
        elif language == "dotnet":
            from tools.dotnet_guest import editor
        elif language == "typescript":
            from tools.typescript_guest import editor
        else:
            raise ValueError("unsupported-editor-language")
        captured = ("node_modules",) if language == "typescript" else ()
        entry, diagnostics = refresh(*verified_project(project, language, exclude_when_captured=captured), editor)
        print(json.dumps({"editor": str(entry), "language": language, "check":
                          "failed" if diagnostics else "generated" if diagnostics is None else "passed"}))
        if diagnostics:
            print(diagnostics, file=sys.stderr)
            return 1
        return 0
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
        print(f"Cannot prepare {language} editor files. {error}", file=sys.stderr)
        return 1
