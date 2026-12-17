"""Observe the Linux frontend's collected native libraries and retain their terms."""
from __future__ import annotations

import ast
import base64
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sysconfig

from tools.dev_workflow.common import digest, encode, require


def collect(output: Path) -> dict:
    root = output / "dist/latent-dev"
    # PyInstaller may deduplicate files with symlinks. Only links wholly inside
    # this newly built distribution may be materialized; the bundle has no links.
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            source = path.resolve(strict=True)
            require(source.is_relative_to(root) and source.is_file(), "frontend-link-outside-build")
            raw = source.read_bytes()
            path.unlink()
            path.write_bytes(raw)
    toc = output / "work/latent-dev/COLLECT-00.toc"
    require(toc.stat().st_size <= 4 * 1024 * 1024, "frontend-collection-limit")
    entries = ast.literal_eval(toc.read_text())
    require(isinstance(entries, tuple) and len(entries) == 1 and isinstance(entries[0], list),
            "frontend-collection-format")
    libraries, distro_libraries, packages = [], [], {}
    inventory = output / "python-inventory.json"
    value = json.loads(inventory.read_bytes())
    stdlib = Path(sysconfig.get_path("stdlib")).resolve()
    python_library = (Path(sysconfig.get_config_var("LIBDIR")) / sysconfig.get_config_var("LDLIBRARY")).resolve()
    for entry in entries[0]:
        require(isinstance(entry, tuple) and len(entry) == 3 and all(isinstance(x, str) for x in entry),
                "frontend-collection-entry")
        name, original, kind = entry
        if kind not in {"BINARY", "EXTENSION"}:
            require(kind in {"DATA", "EXECUTABLE", "SYMLINK"}, "frontend-collection-kind")
            continue
        source = Path(original).resolve(strict=True)
        destination = root / "_internal" / name
        require(source.is_file() and destination.is_file() and destination.resolve().is_relative_to(root),
                "frontend-native-library-path")
        checksum = digest(destination.read_bytes())
        require(digest(source.read_bytes()) == checksum, "frontend-native-library-changed")
        library = {"path": "bin/_internal/" + name, "sha256": checksum}
        if source == python_library or source.is_relative_to(stdlib / "lib-dynload"):
            library["owner"] = "CPython"
        elif source.is_relative_to("/usr/lib") or source.is_relative_to("/lib"):
            distro_libraries.append((library, Path(original), source))
        else:
            # A native extension from an exact frontend wheel is neither
            # CPython nor a distro library. Attribute only an identical RECORD
            # member of the already pinned/licensed frontend inventory.
            owner = wheel_owner(source, checksum, value["packages"])
            require(owner is not None, "frontend-native-library-owner-unknown")
            library["owner"] = owner
        libraries.append(library)
        require(len(libraries) <= 128, "frontend-native-inventory-limit")
    owner_index = package_owners([path for _, original, resolved in distro_libraries
                                  for path in (original, resolved)])
    for library, original, resolved in distro_libraries:
        owner = package_owner(original, resolved, owner_index)
        library["owner"] = owner
        if owner not in packages:
            require(len(packages) < 32, "frontend-native-inventory-limit")
            packages[owner] = package_terms(owner, output)
    require(libraries and packages, "frontend-native-inventory-empty")
    # Package copyright files refer to these distro-provided common texts.
    for source in sorted(Path("/usr/share/common-licenses").iterdir()):
        resolved = source.resolve(strict=True)
        require(resolved.is_relative_to("/usr/share/common-licenses") and resolved.is_file(),
                "frontend-common-license-path")
        shutil.copyfile(resolved, output / "licenses" / ("common-" + source.name + ".txt"))
    family, version = platform.libc_ver()
    require(family == "glibc" and version, "frontend-linux-glibc-required")
    observation = {"nativeLibraries": libraries, "nativePackages": list(packages.values()),
                   "hostRequirements": {"os": "linux", "architecture": "x86_64", "libc": family,
                                        "minimumLibcVersion": version},
                   "buildOsRelease": Path("/etc/os-release").read_text()}
    value.update(observation)
    inventory.write_bytes(encode(value))
    return observation



def wheel_owner(source: Path, checksum: str, packages: list) -> str | None:
    """Exact pinned-wheel RECORD attribution; no directory-based exception."""
    require(isinstance(packages, list) and len(packages) <= 32, "frontend-wheel-package-bound")
    owners = []
    for package in packages:
        require(isinstance(package, dict) and isinstance(package.get("name"), str)
                and isinstance(package.get("version"), str)
                and isinstance(package.get("wheelSha256"), str) and len(package["wheelSha256"]) == 64
                and isinstance(package.get("licenses"), list) and package["licenses"],
                "frontend-wheel-inventory-required")
        distribution = importlib.metadata.distribution(package["name"])
        require(distribution.version == package["version"], "frontend-wheel-version-changed")
        entries = distribution.files or []
        require(len(entries) <= 4096, "frontend-wheel-record-bound")
        for entry in entries:
            located = Path(distribution.locate_file(entry))
            if located.resolve() != source:
                continue
            recorded = entry.hash
            require(recorded is not None and recorded.mode == "sha256" and entry.size == source.stat().st_size,
                    "frontend-wheel-record-required")
            expected = base64.urlsafe_b64encode(bytes.fromhex(checksum.removeprefix("sha256:"))).rstrip(b"=").decode("ascii")
            require(recorded.value == expected, "frontend-wheel-record-digest-mismatch")
            owners.append(package["name"] + "==" + package["version"])
    require(len(owners) <= 1, "frontend-ambiguous-wheel-library-owner")
    return owners[0] if owners else None


def package_owners(candidates: list[Path]) -> dict[str, set[str]]:
    # One package database read for the complete, bounded native collection.
    paths = dict.fromkeys(str(path) for path in candidates)
    if not paths:
        return {}
    result = subprocess.run(["dpkg-query", "-S", "--", *paths], capture_output=True, timeout=30)
    # A missing alias can return status 1 alongside valid exact path matches.
    require(result.returncode in (0, 1), "frontend-native-package-owner-query-failed")
    owners: dict[str, set[str]] = {}
    for line in result.stdout.decode().splitlines():
        names, separator, path = line.partition(": ")
        if separator and path in paths:
            owners.setdefault(path, set()).update(names.split(", "))
    return owners


def package_owner(original: Path, resolved: Path, index: dict[str, set[str]]) -> str:
    for candidate in (original, resolved):
        owners = index.get(str(candidate))
        if owners is not None:
            require(len(owners) == 1, "frontend-ambiguous-library-owner")
            owner = next(iter(owners))
            require(re.fullmatch(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9][a-z0-9-]*)?", owner),
                    "frontend-invalid-library-owner")
            return owner
    require(False, "frontend-native-package-owner-missing")


def package_terms(name: str, output: Path) -> dict:
    version = subprocess.check_output(["dpkg-query", "-W", "-f=${Version}", name], timeout=10).decode()
    source = (Path("/usr/share/doc") / name.split(":")[0] / "copyright").resolve(strict=True)
    require(source.is_relative_to("/usr/share/doc") and source.is_file(), "frontend-native-license-path")
    raw = source.read_bytes()
    destination = "licenses/linux-" + name.replace(":", "-") + ".txt"
    (output / destination).write_bytes(raw)
    return {"name": name, "version": version, "licenseFile": destination, "licenseSha256": digest(raw)}
