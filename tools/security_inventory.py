"""Inventory resolved SDK/build dependencies without invoking package managers."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
import re
import tomllib
from urllib.parse import urlsplit

from tools.security_common import POLICY, SecurityError, decode_json, digest, read_file, require, tracked_paths
from tools.security_sdk_graphs import c_packages, go_packages, legacy_c_tree, legacy_manifest, maven_packages, nuget_packages

MANIFEST_NAMES = frozenset({
    "Cargo.toml", "Cargo.toml.in", "Cargo.lock", "Cargo.lock.in", "package.json", "package-lock.json", "npm-shrinkwrap.json",
    "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "go.mod", "go.sum", "go.work",
    "pyproject.toml", "Pipfile", "Pipfile.lock", "poetry.lock", "uv.lock", "setup.py", "setup.cfg",
    "requirements.txt", "requirements.in", "requirements.lock", "build.gradle", "build.gradle.kts",
    "pom.xml", "gradle.lockfile", "packages.lock.json", "packages.config", "Directory.Packages.props",
    "Gemfile", "Gemfile.lock", "composer.json", "composer.lock", "conanfile.txt", "conanfile.py",
    "vcpkg.json", "CMakeLists.txt", "Directory.Build.props", "Directory.Build.targets", "NuGet.Config", "nuget.config",
    "dependencies.lock.json",
})


@dataclass(frozen=True, order=True)
class Package:
    ecosystem: str
    name: str
    version: str
    path: str

    def public(self) -> dict:
        return asdict(self)


def is_manifest(path: str) -> bool:
    name = PurePosixPath(path).name
    return (name in MANIFEST_NAMES or name.endswith((".csproj", ".fsproj", ".vbproj", ".gradle", ".gradle.kts"))
            or (name == "global.json" and path.startswith(("sdk/dotnet/", "sdk/dotnet-guest/")))
            or (name.lower().startswith("nuget.") and name.lower().endswith(".config"))
            or (name.startswith("requirements") and name.endswith((".txt", ".in", ".lock"))))


def cargo_lock_packages(payload: bytes) -> list[dict]:
    packages = tomllib.loads(payload.decode()).get("package", [])
    require(isinstance(packages, list) and len(packages) > 0, "empty-cargo-lock")
    for package in packages:
        require(package.get("source", "") in {"", "registry+https://github.com/rust-lang/crates.io-index"},
                "unreviewed-cargo-registry-or-git-source")
    return packages


def cargo_inventory(repo: Path, entry: dict) -> tuple[set[str], dict]:
    manifest = tomllib.loads(read_file(repo, entry["path"]).decode())
    if entry["path"] == "Cargo.toml" and "bytes" in manifest.get("patch", {}).get("crates-io", {}):
        from tools.result_owner_bytes import verify
        # A missing whole vendor directory cannot hide a still-selected host
        # fork behind the historical optional-directory inventory rule.
        verify(repo)
    payload = read_file(repo, entry["lock"])
    packages = cargo_lock_packages(payload)
    covered = {entry["path"], entry["lock"]}
    names = {item["name"] for item in packages if "source" not in item}
    if entry.get("isolated") is True:
        # A staged manifest is copied to an otherwise empty Cargo project.
        staged = PurePosixPath(entry["path"]).name == "Cargo.toml.in"
        workspace = manifest.get("workspace", {} if staged else None)
        require(workspace == {}
                and digest(read_file(repo, entry["path"]).replace(b"\r\n", b"\n")) == entry["manifest_sha256"],
                "unreviewed-isolated-cargo-manifest")
        require(manifest["package"]["name"] in names, "isolated-package-missing-from-lock")
        members = []
    else:
        members = manifest["workspace"]["members"]
        require(isinstance(members, list) and 0 < len(members) <= 256, "invalid-cargo-members")
    for member in members:
        require(isinstance(member, str) and not any(char in member for char in "*?["), "unreviewed-workspace-glob")
        path = f"{member}/Cargo.toml"
        package = tomllib.loads(read_file(repo, path).decode())["package"]
        require(package["name"] in names, "workspace-member-missing-from-lock")
        covered.add(path)
    return covered, {"path": entry["path"], "coverage": "RustSec", "lock": entry["lock"],
                     "lock_sha256": digest(payload), "packages": len(packages), "members": len(members)}


def wasmtime_inventory(repo: Path, entry: dict, paths: list[str]) -> tuple[set[str], dict]:
    """Inventory the authenticated fork without treating its archive lock as a build root."""
    from tools import host_codec_wasmtime as bounded
    manifest, lock = bounded.PROVIDER + "/Cargo.toml", bounded.PROVIDER + "/Cargo.lock"
    require(entry == {"path": manifest, "kind": "bounded-wasmtime", "lock": lock,
                      "absent_when_directory_missing": bounded.PROVIDER},
            "unreviewed-bounded-wasmtime-inventory")
    try:
        checked = bounded.verify(repo)
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise SecurityError("unreviewed-bounded-wasmtime-source") from error
    expected = {bounded.PROVIDER + "/" + name for name in checked["files"]}
    require({path for path in paths if path.startswith(bounded.PROVIDER + "/")} == expected,
            "partial-or-unreviewed-bounded-wasmtime-source")
    return {manifest, lock}, {
        "path": manifest, "coverage": "OSV-authenticated-upstream-origin", "packages": 1,
        "name": checked["package"], "version": checked["version"],
        "recordSha256": checked["recordSha256"], "nativeCohort": checked["nativeCohort"],
        "upstreamArchiveSha256": checked["upstreamSha256"], "patchSha256": checked["patchSha256"],
        "buildLock": "Cargo.lock", "upstreamSourceLock": lock,
        "upstreamSourceLockSha256": checked["files"]["Cargo.lock"]["sha256"],
        "boundary": "The exact maintained source keeps its upstream advisory coordinate. "
                    "The root Cargo.lock selects actual build dependencies; the vendored lock is "
                    "maintained provenance with reviewed source patches. RustSec still audits every tracked lock intact."
    }


def reviewed_npm_derivation(repo: Path, entry: dict, manifest: dict, owner: dict) -> bool:
    """Recognize one byte-pinned build-tool derivation, never arbitrary file deps.

    The preparer authenticates the source archives and the resulting TAR. The
    scanner reads only data and still inventories every installed bundle member.
    Pinning the complete lock prevents omitted members from shrinking coverage.
    """
    profile = entry.get("derived_bundle")
    if profile is None:
        return False
    require(isinstance(profile, dict) and set(profile) == {
        "source_sha256", "builder_sha256", "lock_sha256", "integrity"
    }, "invalid-npm-derivation-policy")
    require(entry["path"] == "website/toolchain/package.json"
            and entry["lock"] == "website/toolchain/package-lock.json"
            and entry.get("bundled_package") == "npm", "unreviewed-npm-derivation")
    for path, field in (("website/toolchain/source.json", "source_sha256"),
                        ("website/toolchain/prepare.py", "builder_sha256"),
                        (entry["lock"], "lock_sha256")):
        require(digest(read_file(repo, path).replace(b"\r\n", b"\n")) == profile[field],
                "npm-derivation-input-drift")
    source = decode_json(read_file(repo, "website/toolchain/source.json"))
    require(source.get("schema") == 1 and source.get("profile") == "npm-12.2.3-lsf-bundle-v10"
            and source["base"]["name"] == "npm" and source["base"]["version"] == owner.get("version"),
            "npm-derivation-identity-drift")
    archive = "file:../../target/website-package-manager/npm-12.2.3-lsf-bundle-v10.tar"
    require(manifest.get("dependencies", {}).get("npm") == archive
            and owner.get("resolved") == archive and owner.get("integrity") == profile["integrity"]
            and re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", profile["integrity"]),
            "unlocked-npm-derivation")
    return True


def npm_packages(repo: Path, entry: dict) -> list[Package]:
    manifest = decode_json(read_file(repo, entry["path"]))
    lock = decode_json(read_file(repo, entry["lock"]))
    require(isinstance(lock, dict) and lock.get("lockfileVersion") in {2, 3}, "unsupported-npm-lock")
    resolved = lock.get("packages")
    require(isinstance(resolved, dict) and "" in resolved, "missing-npm-resolved-graph")
    for kind in ("dependencies", "devDependencies", "optionalDependencies"):
        require(manifest.get(kind, {}) == resolved[""].get(kind, {}), "npm-manifest-lock-drift")
        for name in manifest.get(kind, {}):
            require(f"node_modules/{name}" in resolved, "npm-direct-dependency-missing")
    bundled = entry.get("bundled_package")
    bundled_prefix = None
    derived = False
    libraries = reviewed_npm_libraries(repo, entry, manifest, lock)
    require(entry.get("derived_bundle") is None or bundled is not None, "npm-derivation-without-bundle")
    if bundled is not None:
        require(isinstance(bundled, str) and re.fullmatch(r"(?:@[a-z0-9-]+/)?[a-z0-9-]+", bundled),
                "invalid-reviewed-npm-bundle")
        owner = resolved.get(f"node_modules/{bundled}", {})
        location = urlsplit(owner.get("resolved", ""))
        derived = reviewed_npm_derivation(repo, entry, manifest, owner)
        require((derived or (manifest.get("dependencies", {}).get(bundled) == owner.get("version")
                             and location.scheme == "https" and location.hostname == "registry.npmjs.org"))
                and re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", owner.get("integrity", ""))
                and isinstance(owner.get("bundleDependencies"), list) and owner["bundleDependencies"],
                "unlocked-reviewed-npm-bundle")
        bundled_prefix = f"node_modules/{bundled}/node_modules/"
    packages = []
    for path, dependency in resolved.items():
        if not path:
            continue
        require(path.startswith("node_modules/") and not dependency.get("link"), "unsupported-npm-link")
        name = dependency.get("name") or path.rsplit("node_modules/", 1)[1]
        version = dependency.get("version", "")
        location = urlsplit(dependency.get("resolved", ""))
        # npm ships its dependencies inside its integrity-pinned tarball. Opt-in
        # ownership is explicit in the policy; every bundled version is scanned.
        bundled_source = (bundled_prefix is not None and path.startswith(bundled_prefix)
                          and dependency.get("inBundle") is True and not dependency.get("resolved"))
        derived_owner = derived and path == f"node_modules/{bundled}"
        library = libraries.get(name, [])
        candidates = library if isinstance(library, list) else [library]
        derived_library = (path.rsplit("node_modules/", 1)[-1] == name
                           and any(version == candidate["version"]
                                   and dependency.get("resolved") == candidate["resolved"]
                                   and dependency.get("integrity") == candidate["integrity"]
                                   for candidate in candidates))
        require(bundled_source or derived_owner or derived_library or (location.scheme == "https" and location.hostname == "registry.npmjs.org"),
                "unreviewed-npm-registry-or-source")
        require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", version) is not None,
                "unresolved-npm-version")
        packages.append(Package("npm", name, version, entry["lock"]))
    require(bool(packages), "empty-npm-dependency-graph")
    return packages


def reviewed_npm_libraries(repo: Path, entry: dict, manifest: dict, lock: dict) -> dict:
    """Admit only complete byte-pinned locks for the two maintained libraries.

    Package names and upstream versions remain in the advisory inventory. A
    separate verifier authenticates the upstream bytes and reconstructs each
    repair before a known advisory can be reported as source-remediated.
    """
    profile = entry.get("derived_libraries")
    if profile is None:
        return {}
    require(entry["path"] in {"website/package.json", "examples/framework-compatibility/package.json"}
            and entry["lock"] == entry["path"].replace("package.json", "package-lock.json")
            and isinstance(profile, dict) and set(profile) == {
                "source_sha256", "builder_sha256", "lock_sha256", "libraries"
            }, "invalid-npm-library-derivation-policy")
    for path, field in (("website/toolchain/source.json", "source_sha256"),
                        ("website/toolchain/prepare.py", "builder_sha256"),
                        (entry["lock"], "lock_sha256")):
        require(digest(read_file(repo, path).replace(b"\r\n", b"\n")) == profile[field],
                "npm-library-derivation-input-drift")
    rows = profile["libraries"]
    require(isinstance(rows, dict) and set(rows) == {"braces", "http-cache-semantics", "deepmerge"},
            "incomplete-npm-library-derivation")
    versions = {"braces": ("3.0.3", "braces-3.0.3-lsf-depth-v1"),
                "http-cache-semantics": ("4.3.0", "http-cache-semantics-4.3.0-lsf-cache-v1"),
                "deepmerge": ("4.3.1", "deepmerge-4.3.1-lsf-prototype-v1")}
    relative = "../" if entry["path"] == "website/package.json" else "../../"
    result = {}
    for name, row in rows.items():
        require(isinstance(row, dict) and set(row) == {"version", "profile", "integrity"}
                and (row["version"], row["profile"]) == versions[name]
                and re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", row["integrity"]) is not None,
                "unreviewed-npm-library-identity")
        archive = "file:" + relative + "target/website-package-manager/" + row["profile"] + ".tar"
        require(manifest.get("overrides", {}).get(name) == archive, "unlocked-npm-library-override")
        selected = [value for path, value in lock["packages"].items()
                    if path.rsplit("node_modules/", 1)[-1] == name]
        require(bool(selected) and all(value.get("version") == row["version"]
                and value.get("resolved") == archive and value.get("integrity") == row["integrity"]
                and not value.get("link") for value in selected), "unlocked-npm-library-derivation")
        result[name] = {**row, "resolved": archive}
    return result


def pypi_packages(repo: Path, path: str) -> list[Package]:
    text = read_file(repo, path).decode().replace("\\\r\n", " ").replace("\\\n", " ")
    packages = []
    for line in text.splitlines():
        line = re.sub(r"\s+--hash=sha256:[0-9a-f]{64}", "", line).strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9][A-Za-z0-9.+!-]*)", line)
        require(match is not None, "unresolved-python-requirement")
        name, version = match.groups()
        packages.append(Package("PyPI", re.sub(r"[-_.]+", "-", name).lower(), version, path))
    require(bool(packages), "empty-python-dependency-graph")
    return packages


def inventory(repo: Path, policy: Path = POLICY) -> tuple[list[Package], list[dict]]:
    configuration = decode_json(read_file(policy, "inventory.json"))
    require(configuration.get("schema") == 1, "invalid-inventory-policy")
    paths = tracked_paths(repo)
    covered, packages, records = set(), [], []
    for entry in configuration["manifests"]:
        path = entry["path"]
        require(path not in covered, "duplicate-inventory-path")
        optional_directory = entry.get("absent_when_directory_missing")
        if optional_directory is not None:
            require(optional_directory == str(PurePosixPath(path).parent) and optional_directory != ".",
                    "invalid-optional-inventory-directory")
            if not any(candidate == optional_directory or candidate.startswith(optional_directory + "/") for candidate in paths):
                records.append({"path": path, "coverage": "not-shipped-at-source-revision", "packages": 0})
                continue
        if entry["kind"] == "c-sources" and legacy_c_tree(repo, entry, set(paths)):
            records.append({"path": path, "coverage": "reviewed-no-external-packages", "packages": 0,
                            "boundary": "Exact reviewed legacy C interface tree, not a transport implementation."})
            continue
        payload = read_file(repo, path)
        if entry["kind"] == "cargo":
            cargo_paths, record = cargo_inventory(repo, entry)
            covered.update(cargo_paths)
            records.append(record)
            continue
        if entry["kind"] == "cargo-lock-template":
            # Only the local application name changes between captures. Audit all
            # original registry coordinates in the same lock used by qualification.
            require(PurePosixPath(path).name == "Cargo.lock.in"
                    and digest(payload.replace(b"\r\n", b"\n")) == entry["sha256"],
                    "unreviewed-cargo-lock-template")
            locked = cargo_lock_packages(payload)
            covered.add(path)
            records.append({"path": path, "coverage": "RustSec", "lock": path,
                            "lock_sha256": digest(payload), "packages": len(locked)})
            continue
        if entry["kind"] == "bounded-rustls":
            from tools.security_tls_provider import inventory_record
            origin, record = inventory_record(repo, entry, paths)
            packages.append(Package("crates.io", origin["name"], origin["version"], path))
            covered.update({path, entry["lock"]})
            records.append(record)
            continue
        if entry["kind"] == "bounded-wasmtime":
            cargo_paths, record = wasmtime_inventory(repo, entry, paths)
            packages.append(Package("crates.io", record["name"], record["version"], path))
            covered.update(cargo_paths)
            records.append(record)
            continue
        if entry["kind"] == "bounded-bytes":
            from tools.security_result_bytes import inventory_record
            origin, record = inventory_record(repo, entry, paths)
            packages.append(Package("crates.io", origin["name"], origin["version"], path))
            covered.add(path)
            records.append(record)
            continue
        if entry["kind"] == "npm":
            current = npm_packages(repo, entry)
            covered.add(entry["lock"])
        elif entry["kind"] == "pypi":
            current = pypi_packages(repo, path)
        elif entry["kind"] in {"go-locked", "maven-locked", "nuget-locked"}:
            if legacy_manifest(repo, entry, set(paths)):
                current = []
            else:
                reader = {"go-locked": go_packages, "maven-locked": maven_packages, "nuget-locked": nuget_packages}[entry["kind"]]
                current = [Package(ecosystem, name, version, entry["lock"])
                           for ecosystem, name, version in reader(repo, entry)]
                covered.add(entry["lock"])
                if entry["kind"] == "go-locked":
                    covered.add(entry["sum"])
                if entry["kind"] == "nuget-locked":
                    covered.update(item["path"] for item in entry.get("configuration", []))
        elif entry["kind"] == "nuget-aot-locked":
            from tools.security_native_aot import packages as native_aot_packages
            current = [Package(ecosystem, name, version, entry["lock"])
                       for ecosystem, name, version in native_aot_packages(repo, entry)]
            covered.add(entry["lock"])
            covered.update(item["path"] for item in entry["configuration"])
        elif entry["kind"] == "c-sources":
            current = [Package(ecosystem, name, version, path) for ecosystem, name, version in c_packages(repo, path)]
        elif entry["kind"] == "no-external-packages":
            require(digest(payload.replace(b"\r\n", b"\n")) == entry["sha256"], "unreviewed-sdk-manifest-change")
            current = []
        else:
            require(False, "unknown-inventory-kind")
        packages.extend(current)
        covered.add(path)
        records.append({"path": path, "coverage": "OSV" if current else "reviewed-no-external-packages",
                        "sha256": digest(payload), "packages": len(current)})
        if entry["kind"] == "c-sources":
            records[-1]["boundary"] = "OSV source-commit and PyPI queries; upstream native advisories need separate review."
    for entry in configuration.get("non_manifest_modules", []):
        path = entry["path"]
        require(digest(read_file(repo, path).replace(b"\r\n", b"\n")) == entry["sha256"], "unreviewed-manifest-lookalike")
        covered.add(path)
    discovered = {path for path in paths if is_manifest(path)}
    require(discovered == covered, "unreviewed-or-missing-dependency-manifest")
    from tools.security_actions import verify as verify_actions
    records.extend(verify_actions(repo, paths))
    control_path = "controls/.github/security/requirements.txt"
    control_packages = pypi_packages(policy, "requirements.txt")
    packages.extend(Package(item.ecosystem, item.name, item.version, control_path) for item in control_packages)
    records.append({"path": control_path, "coverage": "OSV-scanner-controls", "packages": len(control_packages),
                    "sha256": digest(read_file(policy, "requirements.txt"))})
    require(0 < len(packages) <= 5000, "sdk-package-count-limit")
    return sorted(set(packages)), records
