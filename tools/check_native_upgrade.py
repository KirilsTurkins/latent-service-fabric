"""Cross-check two authenticated candidate packages and the selected VM artifacts offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from tools.native_release_gate import check_completed_vm
from tools.native_runtime import files, transition, verify
from tools.native_upgrade_candidate import predecessor_ref
from tools.native_runtime.common import InstallError, document, require


def check_container(result: dict, manifest: dict) -> None:
    require(isinstance(result, dict) and result.get("schemaVersion") == "latent.container-counter.v1"
            and result.get("sourceCommit") == manifest["sourceCommit"]
            and result.get("archiveSha256") == manifest["archive"]["sha256"]
            and isinstance(result.get("runtimeImage"), str) and re.fullmatch(r"sha256:[a-f0-9]{64}", result["runtimeImage"])
            and result.get("managedPlatformQualified") is False and result.get("remoteFilesystemQualified") is False,
            "exact-local-container-required")
    storage = result.get("storage")
    require(isinstance(storage, dict) and storage.get("uid") == 10001 and storage.get("filesystem") == "ext4"
            and storage.get("powerLossQualified") is False and storage.get("remoteFilesystemQualified") is False
            and all(storage.get(name) is True for name in ("passed", "atomicReplacementAndHeldReader",
                    "crossProcessLockExclusion", "fileAndDirectorySync", "hardlinks", "noFollow",
                    "interruptedWriterPreservesCurrent")), "local-container-storage-contract")
    require(result.get("cleanStops") == 5 and result.get("restoredCommandCount") == 2 and result.get("committedValue") == 7
            and all(result.get(field) is True for field in ("exclusiveOwner", "minimumView", "rejectionRetained")),
            "local-container-counter-recovery")


def authenticated_side(directory: Path, policy: Path, roots: Path, verifier: Path) -> tuple[dict, dict]:
    selected = document(files.read(policy, 8192, owners={0, os.geteuid()}))["version"]
    trust = verify.PublisherTrust(policy, roots, verifier, allow_candidate=True)
    with verify.release(directory, selected, trust) as verified:
        require(verified.authentication["policy"]["purpose"] == "candidate"
                and "developmentTest" not in verified.metadata, "ordinary-candidate-input-required")
        return verified.metadata, verified.authentication


def compare(prior: tuple[dict, dict], target: tuple[dict, dict], receipts: Path) -> dict:
    previous, first = prior
    manifest, second = target
    identity = {"version": previous["version"], "sourceCommit": previous["sourceCommit"],
                "archiveSha256": previous["archive"]["sha256"]}
    require(not verify.upgrade_version(previous["version"]) and verify.upgrade_version(manifest["version"])
            and manifest["version"].endswith(f"vm-pair.{manifest['sourceCommit'][:16]}.{identity['archiveSha256'][:16]}")
            and first["policy"]["sourceRef"] == predecessor_ref(identity)
            and first["policy"]["purpose"] == second["policy"]["purpose"] == "candidate"
            and previous["sourceCommit"] != manifest["sourceCommit"]
            and identity in manifest["compatibility"]["upgradeFrom"], "exact-declared-native-candidate-pair-required")
    guest = next((item["sha256"] for item in previous["files"] if item["path"] == "examples/counter/component.wasm"), None)
    if transition.first_state(identity, manifest):
        transition.check_engine(previous, manifest)
        require(guest is None, "stateless-predecessor-required")
    else:
        require(guest, "both-packaged-counters-required")
    require(any(item["path"] == "examples/counter/component.wasm" for item in manifest["files"]),
            "both-packaged-counters-required")
    pinned = document(files.read(Path(__file__).with_name("native-vm-profile.json")))
    profiles, boots = {}, set()
    for profile in ("local-experimental-v1", "external-capsule-v1"):
        data = files.read(receipts / (profile + ".json"), 262144)
        report = document(data, 262144)
        result = check_completed_vm(report, manifest, profile, "candidate")
        require(result["predecessor"] == identity and report.get("predecessorCounterSha256") == guest
                and all(report["image"].get(name) == pinned[name] for name in
                        ("architecture", "distribution", "imageUrl", "imageSha256")), "selected-native-guest-and-image-required")
        for field, proof in (("authentication", second), ("predecessorAuthentication", first)):
            # Local verification may legitimately use a newer trusted root or verifier.
            observed = report.get(field)
            require(isinstance(observed, dict) and all(observed.get(key) == proof[key]
                    for key in ("policy", "checksumsSha256", "attestationSha256"))
                    and all(observed.get(key) == report["authentication"][key]
                            for key in ("verifierSha256", "trustedRootSha256")), "vm-artifact-attestation-mismatch")
        if profile == "local-experimental-v1":
            check_container(report.get("containerCounter"), manifest)
            result["containerImage"] = report["containerCounter"]["runtimeImage"]
        boots.update((result["initialBootId"], result["rebootedBootId"]))
        profiles[profile] = {**result, "receiptSha256": hashlib.sha256(data).hexdigest()}
    require(len(boots) == 4, "distinct-profile-boots-required")
    return {"schemaVersion": "latent.native-upgrade-comparison.v1", "purpose": "candidate",
            "sourceCommit": manifest["sourceCommit"], "archiveSha256": manifest["archive"]["sha256"],
            "version": manifest["version"], "profiles": profiles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("prior", "target", "prior-policy", "target-policy", "receipts", "trusted-root", "verifier"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        prior = authenticated_side(args.prior, args.prior_policy, args.trusted_root, args.verifier)
        target = authenticated_side(args.target, args.target_policy, args.trusted_root, args.verifier)
        print(json.dumps(compare(prior, target, args.receipts), sort_keys=True))
    except (InstallError, KeyError, TypeError, IndexError, OSError, ValueError) as error:
        parser.error(str(error) if isinstance(error, InstallError) else "invalid-native-upgrade-input")


if __name__ == "__main__":
    main()
