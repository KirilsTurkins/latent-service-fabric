"""Verify the runtime recorded by the native installer on its owning Linux host."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .common import digest, require


@dataclass(frozen=True)
class Installation:
    installation_id: str
    metadata: dict
    manifest_sha256: str
    node: dict

    def require_disposable(self, layout) -> None:
        require(self.node["securityProfile"] == "local-experimental-v1"
                and self.node["dataDirectory"] == str(layout.data), "disposable-local-runtime-only")


def installed_manifest_digest(value: dict, authentication: dict) -> str:
    """Recover the signed release.json identity only for the publisher's canonical inventory."""
    from tools.native_runtime.common import encode as release_bytes
    manifest = digest(release_bytes(value))
    files = {value[key]["name"]: value[key]["sha256"] for key in ("archive", "bootstrap")}
    files["release.json"] = manifest[7:]
    checksums = "".join(f"{files[name]}  {name}\n" for name in sorted(files)).encode("ascii")
    require(authentication.get("method") == "github-artifact-attestation"
            and authentication.get("githubHostedRunnerRequired") is True
            and digest(checksums)[7:] == authentication.get("checksumsSha256"),
            "installed-client-release-inventory-mismatch")
    return manifest


def inspect(layout, current: Path, *, error: str = "current-disposable-runtime-required") -> Installation:
    """Keep the private node configuration and installation record inside the helper."""
    from tools.native_runtime import checks, lifecycle
    from tools.native_runtime.layout import service_identity

    identity = service_identity(layout)
    lifecycle.require_settled_installation(layout)
    installed = lifecycle.read_state(layout)
    require(installed is not None and installed["status"] == "installed"
            and current == layout.prefix / "releases" / installed["currentVersion"], error)
    release = installed["releases"][installed["currentVersion"]]
    metadata = release["metadata"]
    manifest = installed_manifest_digest(metadata, release["authentication"])
    lifecycle.verify_original_selection(layout, installed, identity)
    return Installation(installed["installationId"], metadata, manifest, checks.load(layout, identity))
