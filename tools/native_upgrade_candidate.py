"""Exact, nonpublishing package identities for candidate-to-candidate VM upgrades."""

from __future__ import annotations

from dataclasses import dataclass
import re

from tools.native_runtime import verify
from tools.native_runtime.common import require


@dataclass(frozen=True)
class Upgrade:
    run: str
    commit: str
    version: str
    archive: str

    @classmethod
    def parse(cls, selection: str, target: str) -> Upgrade:
        parts = selection.split(":")
        require(len(parts) == 4, "upgrade-requires-run-commit-version-archive")
        run, commit, version, archive = parts
        require(re.fullmatch(r"[1-9][0-9]{0,14}", run) and verify.SOURCE.fullmatch(commit)
                and verify.SOURCE.fullmatch(target) and commit != target
                and verify.SHA256.fullmatch(archive), "exact-distinct-upgrade-artifacts-required")
        require(not verify.upgrade_version(verify.version(version)), "ordinary-native-predecessor-required")
        return cls(run, commit, version, archive)

    def identity(self) -> dict:
        return {"version": self.version, "sourceCommit": self.commit, "archiveSha256": self.archive}

    def package_version(self, workspace: str, target: str) -> str:
        # Distinguish VM packages built between releases without reusing an existing
        # version for different bytes. Bind the identity to both sides of the pair.
        require(verify.SOURCE.fullmatch(target) and self.commit != target, "distinct-package-source-required")
        require(not verify.upgrade_version(verify.version(workspace)), "reserved-native-candidate-version")
        separator = "." if "-" in workspace else "-"
        return verify.version(f"{workspace}{separator}vm-pair.{target[:16]}.{self.archive[:16]}")

    def policy(self, commit: str, reference: str) -> dict:
        require(commit == self.commit and reference == "refs/heads/development",
                "development-candidate-predecessor-required")
        return verify.publisher_policy({
            "schemaVersion": "latent.native-publisher-policy.v1", "repository": verify.REPOSITORY,
            "workflow": verify.CANDIDATE_WORKFLOW, "sourceRef": reference, "sourceCommit": self.commit,
            "version": self.version, "purpose": "candidate",
        }, self.version, True)
