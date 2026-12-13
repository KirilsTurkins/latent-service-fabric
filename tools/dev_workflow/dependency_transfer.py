"""Verify or relocate a captured application using the controller's build inputs."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

from tools import application_dependencies as capture
from tools.application_dependency_store import DependencyError
from . import captured_inputs, dependencies, paths, project, resource_inputs, snapshot
from .common import DevError, digest, require, sha


def inspect(root: Path, expected: str | None):
    descriptor, original = project.load(root)
    binding = descriptor.get("dependencyInputs")
    require(binding, "reviewed-dependency-lock-required")
    if expected is not None:
        require(sha(expected) == binding["applicationLock"], "dependency-lock-identity-mismatch")
    resource_inputs.verify(root, descriptor)
    record, content = snapshot.observe(root, descriptor["inputRoots"], tuple(descriptor["exclude"]))
    require(digest(content["latent.project.json"]) == original
            and digest(content[capture.MANIFEST]) == binding["applicationManifest"]
            and digest(content[capture.LOCK]) == binding["applicationLock"], "dependency-source-changed")
    domain = record.get("capturedInputs")
    if domain is None:
        domain, _ = captured_inputs.observe(root)
    require(domain["manifestDigest"] == binding["applicationManifest"]
            and domain["lockDigest"] == binding["applicationLock"], "dependency-source-changed")
    lock = dependencies.capture_document(content[capture.LOCK])
    summary = {"schemaVersion": "latent.dev.dependencies.v1", "language": descriptor["language"],
               "recipeIdentity": project.trust_identity(descriptor), "snapshot": record["identity"],
               "capture": domain, "artifactCount": len(lock["artifacts"]),
               "nativeLockCount": len(lock["nativeLocks"]), "transformationCount": len(lock["transformations"]),
               "executableInputCount": len(binding["executableInputs"])}
    return summary, record, content


def transfer(root: Path, *, expected=None, expected_snapshot=None, destination: Path | None = None):
    try:
        summary, record, content = inspect(root, expected)
        snapshot.check_review(record, expected_snapshot)
        if destination is None:
            return {**summary, "copied": False}
        paths.absolute(destination)
        with paths.directory(destination.parent):
            target = paths.filesystem_path(destination)
            require(not os.path.lexists(target) and root.resolve() not in destination.resolve().parents,
                    "dependency-copy-needs-new-outside-directory")
            with tempfile.TemporaryDirectory(prefix=".transfer-", dir=paths.filesystem_path(destination.parent)) as work:
                staged = destination.parent / Path(work).name / "project"
                snapshot.materialize(staged, record, content)
                paths.filesystem_path(staged / "snapshot.json").unlink()
                if "capturedInputs" in record:
                    captured_inputs.copy(root, staged, record["capturedInputs"])
                del content
                observed = inspect(staged, summary["capture"]["lockDigest"])[0]
                require(observed == summary, "dependency-copy-identity-mismatch")
                require(not os.path.lexists(target), "dependency-copy-needs-new-outside-directory")
                os.rename(paths.filesystem_path(staged), target)
        return {**summary, "copied": True, "trustRequired": True}
    except DependencyError as error:
        raise DevError(str(error)) from None
