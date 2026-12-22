"""Exact, nonpublishing package identities for candidate-to-candidate VM upgrades."""

from __future__ import annotations

from dataclasses import dataclass
import re

from tools.native_runtime import transition, verify
from tools.native_runtime.common import require


# A disposable ref to the unmodified stateless tag can renew an expired VM
# artifact. It is never a release publisher or a source for the ordinary pair.
REHEARSAL = "refs/heads/phase4/rehearse-alpha5-1217"


# Push-built VM input from the exact beta.1 release commit. The published
# archive for real upgrades has its own identity in compatibility.json.
PERFORMANCE_REHEARSAL = {
    "version": transition.PROJECT_VERSION,
    "sourceCommit": "72f02e3405c504370c7175750ec996f8f0dee578",
    "archiveSha256": "2894cc5269e923b7083063e11df3b06b6bba77526429fd483f2471f3b904ebb1",
}


def predecessor_ref(identity: dict) -> str:
    if (identity["version"], identity["sourceCommit"]) == (transition.STATELESS_VERSION, transition.STATELESS_COMMIT):
        return REHEARSAL
    if identity in (transition.PROJECT_REHEARSAL, PERFORMANCE_REHEARSAL):
        return "refs/heads/release"
    return "refs/heads/development"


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
        require(commit == self.commit and reference == predecessor_ref(self.identity()),
                "development-candidate-predecessor-required")
        return verify.publisher_policy({
            "schemaVersion": "latent.native-publisher-policy.v1", "repository": verify.REPOSITORY,
            "workflow": verify.CANDIDATE_WORKFLOW, "sourceRef": reference, "sourceCommit": self.commit,
            "version": self.version, "purpose": "candidate",
        }, self.version, True)
