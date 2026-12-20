"""Prepare the reviewed toolkit selection and original assets. Never tag, upload or publish."""
from __future__ import annotations

import argparse
import io
import os
from pathlib import Path
import shutil
import tempfile
import zipfile

from tools import dev_candidate, transaction_build_matrix, transaction_installed_matrix
from tools.dev_workflow import bundle, candidate_inputs as inputs, candidate_release as release, candidate_runs, paths
from tools.dev_workflow.common import DevError, decode, digest, encode, require
from tools.native_runtime.common import InstallError
from tools.prepare_dev_packaged_probe import TRUSTED_ROOT_SHA, VERIFIERS

ROOT = Path(__file__).resolve().parents[1]


def member(archive: zipfile.ZipFile, name: str, maximum: int) -> bytes:
    entries = [item for item in archive.infolist() if item.filename == name]
    require(len(entries) == 1 and 0 < entries[0].file_size <= maximum, "toolkit-zip-member-required")
    with archive.open(entries[0]) as stream:
        raw = stream.read(maximum + 1)
    require(len(raw) == entries[0].file_size, "toolkit-zip-size-mismatch")
    return raw


def check_notices(archive: zipfile.ZipFile, project: dict, names=("LICENSE", "NOTICE")) -> None:
    require(release.terms(*(member(archive, name, 65536) for name in names)) == project,
            "different-distribution-license-or-notice")


def starter(directory: Path, trust: inputs.Authority, approved: dict, project: dict) -> None:
    raw = paths.read(directory, release.STARTER, release.MAX_STARTER)
    bundle.verify_inventory(raw, paths.read(directory, "attestation.json", 1048576), approved["developer"],
                            trust.roots, trust.verifier, trust.verifier_digest, subject=release.STARTER)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        check_notices(archive, project)
        main = member(archive, "__main__.py", 4096)
        require("tools/dev_workflow/candidate_release.py" in archive.namelist()
                and approved["developer"]["sourceCommit"].encode() in main
                and repr(VERIFIERS["linux"]).encode() in main
                and digest(member(archive, "trusted_root.jsonl", 262144)) == "sha256:" + TRUSTED_ROOT_SHA,
                "release-aware-starter-required")


def developer(directory: Path, trust: inputs.Authority, product: inputs.Product, project: dict,
              matrix: dict, installed: dict) -> str | None:
    selected = trust.authenticate(directory, product)
    archive = selected["archive"]
    entries = {item["path"]: item["sha256"] for item in selected["files"]}
    for name, key in (("licenses/LSF.txt", "sha256"), ("licenses/LSF-NOTICE.txt", "noticeSha256")):
        require(name in selected["licenses"] and entries[name] == "sha256:" + project[key],
                "different-developer-license-or-notice")
    # Inspect only bounded named payloads. Do not extract or execute a frontend,
    # compiler, client, helper or install script in the release workspace.
    with paths.opened(directory, archive["name"]) as fd, os.fdopen(fd, "rb", closefd=False) as stream:
        with zipfile.ZipFile(stream) as contents:
            check_notices(contents, project, ("licenses/LSF.txt", "licenses/LSF-NOTICE.txt"))
            if product.directory == "clients":
                raw = member(contents, "external-clients.json", 65536)
                require(digest(raw) == entries["external-clients.json"]
                        and decode(raw)["clients"] == installed["clientSelections"],
                        "different-installed-client-selection")
    if product.profile == inputs.TRANSACTION:
        require(archive["sha256"] == matrix["languages"][product.language]["toolBundle"],
                "different-transaction-compiler")
    if product.directory in {"linux", "windows"}:
        return entries["helper.pyz"]
    return None


def runtime(directory: Path, trust: inputs.Authority, approved: dict, project: dict, installed: dict) -> None:
    manifest = trust.runtime(directory, approved["runtime"])
    require(manifest == installed["direct"]["manifest"], "different-installed-test-node")
    metadata = decode(paths.read(directory, "release.json", 1048576), 1048576)
    require("sha256:" + metadata["archive"]["sha256"] == installed["direct"]["runtime"],
            "different-installed-test-archive")
    files = {row["path"]: row["sha256"] for row in metadata["files"]}
    require(files.get("LICENSE") == project["sha256"] and files.get("NOTICE") == project["noticeSha256"],
            "different-native-license-or-notice")
    raw = paths.read(directory, "lsf-install.pyz", 16 * 1024 * 1024)
    with zipfile.ZipFile(io.BytesIO(raw)) as installer:
        check_notices(installer, project)


def stage_files(directory: Path, assets: Path, limits: dict) -> dict:
    role = directory.name
    require({item.name for item in directory.iterdir()} == set(limits), "unexpected-toolkit-files")
    records = []
    for name in sorted(limits):
        asset = release.asset_name(role, name)
        checksum, size = paths.digest_file(directory, name, limits[name])
        target = assets / asset
        require(not os.path.lexists(target), "duplicate-toolkit-asset")
        (directory / name).rename(target)
        records.append({"name": name, "asset": asset, "size": size, "sha256": checksum[7:]})
    return {"policy": "runtime" if role == "native" else "developer", "files": records}


def assemble(work: Path, verifier: Path, approved: dict, matrix: dict, observed: dict) -> dict:
    run = int(matrix["run"])
    source = approved["developer"]["sourceCommit"]
    version = approved["developer"]["version"]
    schedules = observed["schedules"]
    installed = schedules["linux"]
    candidates = installed["candidates"]
    require(candidates["developer"] == run and matrix["checkout"] == source
            and all(row["candidates"] == candidates for row in schedules.values()),
            "installed-inputs-must-match-selected-candidates")
    project = release.terms(paths.read(ROOT, "LICENSE", 65536), paths.read(ROOT, "NOTICE", 65536))
    roots = paths.read(ROOT, "packaging/dev/qualification-trusted-root.jsonl", 262144)
    require(digest(roots) == "sha256:" + TRUSTED_ROOT_SHA, "independent-trust-root-changed")
    paths.write_new(work / "trusted_root.jsonl", roots)
    paths.write_new(work / "developer-policy.json", encode(approved["developer"]))
    trust = inputs.Authority(verifier, paths.digest_file(verifier.parent, verifier.name, 134217728)[0],
                             work / "trusted_root.jsonl", version)
    tools = dev_candidate.successful_run(verifier, work, str(run), approved["developer"])
    node = dev_candidate.successful_run(verifier, work, str(candidates["runtime"]), approved["runtime"])
    products = release.products(version)
    archives = candidate_runs.select(tools, products.values(), node, starter=True)
    output = work / "review"
    paths.new_directory(output)
    paths.new_directory(output / "assets")
    limits = release.file_limits(version)
    bundles, helpers = {}, set()
    # The installer can include exact transfer estimates only after verifying
    # every other role. Its hash is itself covered by the signed selection.
    ordered = sorted(archives.items(), key=lambda pair: pair[0] == "setup") if release.has_launcher(version) else archives.items()
    for role, artifact in ordered:
        directory = work / role
        dev_candidate.download(verifier, directory, artifact)
        if role == "setup":
            starter(directory, trust, approved, project)
            if release.has_launcher(version):
                from tools import lsf_wheel
                estimates = {name: sum(row['size'] for row in group['files']) for name, group in bundles.items()}
                lsf_wheel.write(directory, directory / release.STARTER, approved,
                                estimates=estimates, developer_run=run, native_run=candidates["runtime"])
        elif role == "native":
            runtime(directory, trust, approved, project, installed)
        else:
            product = products[role]
            helper = developer(directory, trust, product, project, matrix, installed)
            if helper:
                helpers.add(helper)
        bundles[role] = stage_files(directory, output / "assets", limits[role])
    require(len(helpers) == 1, "different-selected-helpers")
    result = {"schemaVersion": release.SCHEMA, "purpose": release.PURPOSE, "version": version,
              "sourceCommit": source, "developerRun": run, "nativeRun": candidates["runtime"],
              "qualificationRun": observed["run"], "policies": approved, "bundles": bundles,
              "linuxVerifier": release.verifier_reference(VERIFIERS["linux"]), "license": project,
              "boundary": "Candidate signatures are retained. The test node is only for disposable development."}
    release.check_selection(result, approved, project, VERIFIERS["linux"])
    raw = encode(result)
    require(len(raw) <= release.MAX_SELECTION, "developer-selection-size-limit")
    paths.write_new(output / release.SELECTION, raw)
    return {"sourceCommit": source, "selectionSha256": digest(raw), "bundles": len(bundles),
            "assets": sum(len(item["files"]) for item in bundles.values()), "published": False}


def inspect_review(directory: Path, version: str, expected: str) -> dict:
    """Compare a transported review directory against an independently supplied selection digest."""
    from tools import native_release_gate as gate

    folder = paths.absolute(directory.absolute())
    with paths.directory(folder):
        require(gate.review_names(folder) == {release.SELECTION, "assets"}, "complete-review-directory-required")
        raw = gate.review_read(folder / release.SELECTION, release.MAX_SELECTION)
        require(digest(raw) == expected, "different-review-selection")
        selection = decode(raw, release.MAX_SELECTION)
        gate.reviewed_toolkit(selection, version, gate.review_read(ROOT / "LICENSE", 65536),
                              gate.review_read(ROOT / "NOTICE", 65536))
        # The selection defines a closed filename set, role constraints and
        # individual size bounds. No bundle code or signatures are executed.
        with paths.directory(folder / "assets"):
            gate.toolkit_files(folder / "assets", selection)
    return {"schemaVersion": "latent.developer-offline-review.v1", "version": version,
            "bundles": len(selection["bundles"]), **gate.toolkit_summary(selection, expected),
            "verification": "selection-and-file-digests", "published": False}


def prepare(args) -> dict:
    """Start from either an independent review or its exact approved result."""
    if args.reviewed_sha256 is not None:
        from tools.native_release_gate import approved_toolkit

        require(args.version and all(value is None for value in (args.source_commit, args.policies,
                args.developer_run, args.qualification_run)), "reviewed-selection-requires-only-version-and-digest")
        if getattr(args, "inspect", None) is not None:
            require(args.output is None, "inspection-is-read-only")
            return inspect_review(args.inspect, args.version, args.reviewed_sha256)
        selected = approved_toolkit(ROOT, args.version, args.reviewed_sha256)
        return stage(args.output, selected["policies"], selected["developerRun"], selected["qualificationRun"],
                     expected=args.reviewed_sha256)
    require(getattr(args, "inspect", None) is None, "inspection-requires-reviewed-sha256-and-version")
    require(not args.version and args.policies and args.source_commit and args.developer_run
            and args.qualification_run, "candidate-policies-source-and-both-runs-required")
    approved = inputs.policies(args.policies.absolute(), args.source_commit, runtime=True)
    return stage(args.output, approved, args.developer_run, args.qualification_run)


def stage(destination: Path, approved: dict, developer_run: int, qualification_run: int,
          *, expected: str | None = None) -> dict:
    output = paths.absolute(destination.absolute())
    require(not os.path.lexists(output), "new-review-directory-required")
    require(not output.resolve().is_relative_to(ROOT), "review-directory-outside-checkout-required")
    gh = shutil.which("gh")
    require(gh, "install-github-cli-first")
    verifier = Path(gh).resolve(strict=True)
    matrix = transaction_build_matrix.collect(developer_run, approved["developer"]["sourceCommit"])
    observed = transaction_installed_matrix.installed(qualification_run, matrix)
    with paths.directory(output.parent), tempfile.TemporaryDirectory(
            prefix=".toolkit-", dir=output.parent) as temp:
        work = Path(temp)
        paths.private_root(work)
        result = assemble(work, verifier, approved, matrix, observed)
        if expected is not None:
            require(result["selectionSha256"] == expected, "restaged-toolkit-differs-from-reviewed-selection")
        paths.publish_directory(work / "review", output, "new-review-directory-required")
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source-commit", help="exact qualified developer and test-node source")
    mode.add_argument("--reviewed-sha256", help="restage or inspect a reviewed selection using its sha256: digest")
    parser.add_argument("--version", help="release version for the approved selection")
    parser.add_argument("--policies", type=Path, help="independently reviewed candidate policies")
    parser.add_argument("--developer-run", type=int)
    parser.add_argument("--qualification-run", type=int, help="successful packaged workflow for all hosts")
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--output", type=Path, help="new directory outside the checkout")
    destination.add_argument("--inspect", type=Path, help="inspect a complete review directory offline without publishing")
    args = parser.parse_args()
    try:
        result = prepare(args)
    except (DevError, InstallError) as error:
        parser.error(str(error))
    except (ValueError, KeyError, TypeError, IndexError, OSError, zipfile.BadZipFile):
        parser.error("Check the installed schedules, exact candidate artifacts and available space.")
    print(encode(result).decode(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
