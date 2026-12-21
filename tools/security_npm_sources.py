"""Independently verify maintained npm source repairs without executing them.

This scanner control does not import the project's archive builder. It reads
fresh authenticated upstream archives as data, checks complete-file preimages
and postimages, and reconstructs the exact deterministic distribution pinned by
every selected lock. Upstream package identities remain in all OSV queries.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath
from time import monotonic

from tools.security_common import POLICY, decode_json, digest, read_file, require


def integrity(raw: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("unexpected npm repair registry redirect")


def registry_archive(pin: dict) -> bytes:
    name, version = pin["name"], pin["version"]
    require((name in BUNDLE_PACKAGES or re.fullmatch(r"[a-z][a-z0-9-]*", name) is not None)
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is not None,
            "invalid-npm-repair-upstream-identity")
    leaf = name.rsplit("/", 1)[-1]
    url = f"https://registry.npmjs.org/{name}/-/{leaf}-{version}.tgz"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(url, timeout=30) as response:
        require(response.status == 200 and response.url == url, "npm-repair-upstream-unavailable")
        raw = response.read(16 * 1024 * 1024 + 1)
    require(len(raw) <= 16 * 1024 * 1024 and integrity(raw) == pin["integrity"],
            "npm-repair-upstream-integrity")
    return raw


def members(raw: bytes) -> dict[str, tuple[bytes, int]]:
    result, seen, size = {}, set(), 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for count, item in enumerate(archive, 1):
            name = item.name.rstrip("/")
            path = PurePosixPath(name)
            require(count <= 6000 and bool(name) and "\\" not in name
                    and not path.is_absolute() and path.parts[0] == "package"
                    and not any(part in {"", ".", ".."} for part in name.split("/"))
                    and name not in seen, "npm-repair-archive-path")
            seen.add(name)
            if item.isdir():
                continue
            require(item.isfile() and 0 <= item.size <= 8 * 1024 * 1024,
                    "npm-repair-archive-member")
            size += item.size
            require(size <= 64 * 1024 * 1024, "npm-repair-expanded-bound")
            stream = archive.extractfile(item)
            require(stream is not None, "npm-repair-missing-member")
            with stream:
                value = stream.read(item.size + 1)
            require(len(value) == item.size, "npm-repair-truncated-member")
            result[name] = value, 0o755 if item.mode & 0o111 else 0o644
    return result


def manifest(files: dict, name: str, version: str, dependencies: dict, prefix="package/") -> dict:
    value = decode_json(files[prefix + "package.json"][0])
    require(value.get("name") == name and value.get("version") == version
            and value.get("dependencies", {}) == dependencies
            and not any(value.get(field) for field in (
                "optionalDependencies", "peerDependencies", "bundleDependencies", "bundledDependencies")),
            "npm-repair-package-graph")
    if prefix == "package/":
        require(not any(key.startswith("package/node_modules/") for key in files)
                and not any(key in files for key in ("package/package-lock.json", "package/npm-shrinkwrap.json")),
                "npm-repair-hidden-package-graph")
    return value


def source_repair(files: dict, repair: dict, pin: dict) -> dict:
    expected = {"braces": {"lib/utils.js", "lib/compile.js", "lib/expand.js", "lib/stringify.js", "lib/parse.js"},
                "http-cache-semantics": {"index.js"},
                "deepmerge": {"index.js", "dist/cjs.js", "dist/umd.js"},
                "minimatch": {"dist/commonjs/index.js", "dist/esm/index.js"},
                "glob": {"dist/commonjs/walker.js", "dist/esm/walker.js"}}
    require(set(repair) == {"schema", "profile", "name", "version", "upstreamIntegrity", "files"}
            and repair["schema"] == 1 and repair["name"] == pin["name"]
            and repair["version"] == pin["version"] and repair["upstreamIntegrity"] == pin["integrity"]
            and isinstance(repair["files"], list), "npm-repair-document-identity")
    rows = repair["files"]
    require(len(rows) == len(expected[pin["name"]])
            and {row["path"] for row in rows} == expected[pin["name"]], "npm-repair-file-coverage")
    output = files.copy()
    for row in rows:
        require(set(row) == {"path", "beforeSha256", "afterSha256", "edits"}
                and all(isinstance(row[field], str) and re.fullmatch(r"[0-9a-f]{64}", row[field])
                        for field in ("beforeSha256", "afterSha256")), "npm-repair-file-identity")
        key = "package/" + row["path"]
        raw, mode = files[key]
        require(digest(raw) == row["beforeSha256"], "npm-repair-preimage-drift")
        edits = row["edits"]
        require(isinstance(edits, list) and 0 < len(edits) <= 10, "npm-repair-edit-bound")
        text = raw.decode("utf-8")
        for edit in edits:
            require(set(edit) == {"before", "after", "count"}
                    and all(isinstance(edit[field], str) and 0 < len(edit[field]) <= 8192
                            for field in ("before", "after"))
                    and edit["before"] != edit["after"] and type(edit["count"]) is int
                    and 0 < edit["count"] <= 4 and text.count(edit["before"]) == edit["count"],
                    "npm-repair-edit-drift")
            text = text.replace(edit["before"], edit["after"])
        patched = text.encode("utf-8")
        require(patched != raw and digest(patched) == row["afterSha256"], "npm-repair-postimage-drift")
        output[key] = patched, mode
    return output


# Only the fixed npm member set can add scoped downloads. This table
# limits the names independently of source.json and package metadata.
BUNDLE_PACKAGES = {
    "ip-address", "undici", "brace-expansion", "http-cache-semantics",
    "postcss-selector-parser", "tar", "minimatch", "glob", "path-scurry",
    "lru-cache", "@isaacs/nonrecursive-glob-match", "@npmcli/package-json",
    "@npmcli/map-workspaces",
}
NEW_MEMBER = "@isaacs/nonrecursive-glob-match"


BUNDLE_REPAIR_FILES = {
    "lib/commands/init.js",
    "node_modules/pacote/lib/dir.js",
    "node_modules/pacote/lib/fetcher.js",
    "lib/utils/tar.js",
    "lib/commands/stage/download.js",
    "node_modules/node-gyp/lib/install.js",
    "node_modules/libnpmdiff/lib/tarball.js",
    "node_modules/libnpmdiff/lib/untar.js",
    "node_modules/@npmcli/map-workspaces/lib/index.js",
}


def bundle_source_repair(files: dict, repair: dict, base: dict) -> dict:
    """Independently reconstruct the fixed npm bundle without executing it."""
    require(set(repair) == {"schema", "profile", "name", "version", "upstreamIntegrity", "files"}
            and repair["schema"] == 1 and repair["profile"] == "npm-12.2.3-lsf-consumer-compat-v2"
            and repair["name"] == base["name"] and repair["version"] == base["version"]
            and repair["upstreamIntegrity"] == base["integrity"], "npm-bundle-repair-identity")
    rows = repair["files"]
    require(isinstance(rows, list) and len(rows) == len(BUNDLE_REPAIR_FILES)
            and {row.get("path") for row in rows} == BUNDLE_REPAIR_FILES, "npm-bundle-repair-coverage")
    output = files.copy()
    for row in rows:
        require(set(row) == {"path", "beforeSha256", "afterSha256", "edits"}
                and all(isinstance(row[field], str) and re.fullmatch(r"[0-9a-f]{64}", row[field])
                        for field in ("beforeSha256", "afterSha256")), "npm-bundle-repair-file-identity")
        key = "package/" + row["path"]
        raw, mode = files[key]
        require(digest(raw) == row["beforeSha256"], "npm-bundle-repair-preimage")
        edits = row["edits"]
        require(isinstance(edits, list) and 0 < len(edits) <= 11, "npm-bundle-repair-edit-bound")
        value = raw.decode("utf-8")
        for edit in edits:
            require(set(edit) == {"before", "after", "count"}
                    and all(isinstance(edit[field], str) and 0 < len(edit[field]) <= 8192
                            for field in ("before", "after"))
                    and edit["before"] != edit["after"] and type(edit["count"]) is int
                    and 0 < edit["count"] <= 4 and value.count(edit["before"]) == edit["count"],
                    "npm-bundle-repair-edit")
            value = value.replace(edit["before"], edit["after"])
        patched = value.encode("utf-8")
        require(patched != raw and digest(patched) == row["afterSha256"], "npm-bundle-repair-postimage")
        output[key] = patched, mode
    return output


def distribution(files: dict) -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, (raw, mode) in sorted(files.items()):
            item = tarfile.TarInfo(name)
            item.size, item.mode = len(raw), mode
            item.mtime = item.uid = item.gid = 0
            archive.addfile(item, io.BytesIO(raw))
    return output.getvalue()


def verify_sources(repo: Path, packages: list, configuration: dict, fetch=registry_archive) -> list[dict]:
    """Produce receipts only after every selected source/lock byte is verified."""
    selected = [entry for entry in configuration["manifests"]
                if (entry.get("derived_bundle") or entry.get("derived_libraries"))
                and any(package.path == entry["lock"] for package in packages)]
    if not selected:
        return []
    policy = decode_json(read_file(POLICY, "npm-source-repairs.json"))
    require(set(policy) == {"schema", "source_sha256", "builder_sha256", "repairs", "bundle_repair"}
            and policy["schema"] == 1 and set(policy["repairs"]) == {"braces", "http-cache-semantics", "deepmerge"},
            "npm-repair-policy")
    for path, field in (("website/toolchain/source.json", "source_sha256"),
                        ("website/toolchain/prepare.py", "builder_sha256")):
        require(digest(read_file(repo, path).replace(b"\r\n", b"\n")) == policy[field],
                "npm-repair-control-input-drift")
    source = decode_json(read_file(repo, "website/toolchain/source.json"))
    require(set(source) == {"schema", "profile", "base", "patches", "libraries", "repairs", "bundleRepair"}
            and source["schema"] == 1 and source["profile"] == "npm-12.2.3-lsf-bundle-v10"
            and isinstance(source["patches"], list) and len(source["patches"]) == len(BUNDLE_PACKAGES)
            and isinstance(source["libraries"], list)
            and [pin.get("name") for pin in source["libraries"]] == ["braces", "deepmerge"], "npm-repair-source-profile")
    pins = source["patches"] + source["libraries"]
    require({pin["name"] for pin in source["patches"]} == BUNDLE_PACKAGES,
            "npm-repair-upstream-coverage")
    material = {}
    for pin in pins:
        raw = fetch(pin)
        require(integrity(raw) == pin["integrity"], "npm-repair-upstream-integrity")
        files = members(raw)
        dependencies = (pin["dependencies"] if pin["name"] in BUNDLE_PACKAGES else
                        {"fill-range": "^7.1.1"} if pin["name"] == "braces" else {})
        manifest(files, pin["name"], pin["version"], dependencies)
        material[pin["name"]] = files
    receipts = []
    require(isinstance(source["repairs"], list) and len(source["repairs"]) == 3, "npm-repair-document-coverage")
    for name, reviewed in policy["repairs"].items():
        require(set(reviewed) == {"version", "profile", "repair_sha256", "integrity", "advisories"},
                "npm-repair-policy-fields")
        path = f"website/toolchain/repairs/{name}.json"
        raw = read_file(repo, path).replace(b"\r\n", b"\n")
        require(len(raw) <= 65536 and digest(raw) == reviewed["repair_sha256"]
                and {"path": f"repairs/{name}.json", "sha256": reviewed["repair_sha256"]} in source["repairs"],
                "npm-repair-document-drift")
        repair = decode_json(raw)
        pin = next(pin for pin in pins if pin["name"] == name)
        require((repair["version"], repair["profile"]) == (reviewed["version"], reviewed["profile"]),
                "npm-repair-reviewed-identity")
        material[name] = source_repair(material[name], repair, pin)
        derived = integrity(distribution(material[name]))
        require(derived == reviewed["integrity"], "npm-repair-distribution-drift")
        receipts.append({"name": name, "version": pin["version"], "profile": repair["profile"],
                         "upstream_integrity": pin["integrity"], "derived_integrity": derived,
                         "repair_sha256": digest(raw), "files": len(repair["files"]), "locks": [],
                         "advisories": reviewed["advisories"]})
    base = source["base"]
    require(base["name"] == "npm" and base["version"] == "12.2.3", "npm-repair-bundle-identity")
    raw = fetch(base)
    require(integrity(raw) == base["integrity"], "npm-repair-upstream-integrity")
    bundle = members(raw)
    owner = decode_json(bundle["package/package.json"][0])
    require(owner["name"] == base["name"] and owner["version"] == base["version"]
            and not any(path in bundle for path in ("package/package-lock.json", "package/npm-shrinkwrap.json")),
            "npm-repair-bundle-graph")
    reviewed = policy["bundle_repair"]
    require(set(reviewed) == {"profile", "repair_sha256"}
            and reviewed["profile"] == "npm-12.2.3-lsf-consumer-compat-v2", "npm-bundle-repair-policy")
    repair_path = "website/toolchain/repairs/npm-consumers.json"
    repair_raw = read_file(repo, repair_path).replace(b"\r\n", b"\n")
    require(len(repair_raw) <= 65536 and digest(repair_raw) == reviewed["repair_sha256"]
            and source["bundleRepair"] == {"path": "repairs/npm-consumers.json", "sha256": reviewed["repair_sha256"]},
            "npm-bundle-repair-document")
    for pin in source["patches"]:
        name = pin["name"]
        prefix = f"package/node_modules/{name}/"
        members_found = [key for key in bundle if key.endswith("/node_modules/" + name + "/package.json")]
        if name == NEW_MEMBER:
            require(pin["from"] is None and not members_found and not any(k.startswith(prefix) for k in bundle),
                    "npm-repair-unexpected-existing-matcher")
        else:
            require(members_found == [prefix + "package.json"]
                    and not any(k.startswith(prefix + "node_modules/") for k in bundle),
                    "npm-repair-shadowed-bundle-dependency")
            old = decode_json(bundle[prefix + "package.json"][0])
            require(old["name"] == name and old["version"] == pin["from"], "npm-repair-original-bundle-member")
        if name == "tar":
            # tar 8 is self-contained. Only remove the three obsolete root
            # packages. The nested yallist 4 dependency must be retained.
            for dep, version, requirements in (("@isaacs/fs-minipass", "4.0.1", {"minipass": "^7.0.4"}),
                                               ("chownr", "3.0.0", {}), ("yallist", "5.0.0", {})):
                root = "package/node_modules/" + dep + "/"
                manifest(bundle, dep, version, requirements, root)
                bundle = {k: v for k, v in bundle.items() if not k.startswith(root)}
        if name == "brace-expansion":
            require(old.get("dependencies") == {"balanced-match": "^4.0.2"}
                    and not any(key.startswith(prefix + "node_modules/") for key in bundle),
                    "npm-repair-shadowed-bundle-dependency")
            manifest(bundle, "balanced-match", "4.0.4", {}, "package/node_modules/balanced-match/")
        if name == "postcss-selector-parser":
            require(old.get("dependencies") == {"cssesc": "^3.0.0", "util-deprecate": "^1.0.2"}
                    and not any(key.startswith(prefix + "node_modules/") for key in bundle),
                    "npm-repair-shadowed-bundle-dependency")
            for dependency_name, version in (("cssesc", "3.0.0"), ("util-deprecate", "1.0.2")):
                manifest(bundle, dependency_name, version, {}, "package/node_modules/"+dependency_name+"/")
            bundle = {path: item for path, item in bundle.items() if not path.startswith("package/node_modules/cssesc/")}
        bundle = {key: value for key, value in bundle.items() if not key.startswith(prefix)}
        bundle.update({prefix + key.removeprefix("package/"): value for key, value in material[name].items()})
    # The installer-only distribution replaces the init command and drops
    # both the dependency and all payloads, including its transitive module.
    require(owner.get("dependencies", {}).get("init-package-json") == "^9.0.0"
            and owner.get("bundleDependencies", []).count("init-package-json") == 1,
            "npm-initializer-declaration")
    owner["dependencies"].pop("init-package-json")
    owner["bundleDependencies"].remove("init-package-json")
    key = "package/package.json"
    bundle[key] = (json.dumps(owner, indent=2) + "\n").encode(), bundle[key][1]
    for name, version in (("init-package-json", "9.0.0"), ("promzard", "4.0.0")):
        prefix = f"package/node_modules/{name}/"
        source_entry = decode_json(bundle[prefix + "package.json"][0])
        require(source_entry.get("name") == name and source_entry.get("version") == version,
                "npm-initializer-identity")
        bundle = {k: v for k, v in bundle.items() if not k.startswith(prefix)}
        require(not any(f"/node_modules/{name}/" in path for path in bundle), "npm-initializer-shadow")
    bundle = bundle_source_repair(bundle, decode_json(repair_raw), base)
    bundle_integrity = integrity(distribution(bundle))
    for entry in selected:
        lock = decode_json(read_file(repo, entry["lock"]))
        profile = entry.get("derived_bundle") or entry["derived_libraries"]
        require(digest(read_file(repo, entry["lock"]).replace(b"\r\n", b"\n")) == profile["lock_sha256"],
                "npm-repair-lock-drift")
        if entry.get("derived_bundle"):
            require(not any(path.rsplit("node_modules/", 1)[-1] in {"init-package-json", "promzard"}
                            for path in lock["packages"]), "npm-initializer-lock")
            require(bundle_integrity == profile["integrity"]
                    and lock["packages"]["node_modules/npm"]["integrity"] == bundle_integrity,
                    "npm-repair-bundle-distribution-drift")
            # Each official version is inventoried as shipped. The compatibility
            # edits contain no source-based advisory acknowledgements.
            for pin in source["patches"]:
                name = pin["name"]
                rows = [(key, value) for key, value in lock["packages"].items()
                        if key.rsplit("node_modules/", 1)[-1] == name]
                require(len(rows) == 1 and rows[0][0] == f"node_modules/npm/node_modules/{name}"
                        and rows[0][1].get("version") == pin["version"] and rows[0][1].get("inBundle") is True
                        and rows[0][1].get("dependencies", {}) == pin["dependencies"]
                        and not rows[0][1].get("resolved"), "npm-bundle-repair-lock-identity")
            for receipt in receipts:
                if receipt["name"] == "http-cache-semantics":
                    receipt["locks"].append(entry["lock"])
            continue
        for receipt in receipts:
            pinned = profile["libraries"][receipt["name"]]
            rows = [row for path, row in lock["packages"].items()
                    if path.rsplit("node_modules/", 1)[-1] == receipt["name"]]
            require(pinned["integrity"] == receipt["derived_integrity"] and bool(rows)
                    and all(row.get("integrity") == receipt["derived_integrity"] for row in rows),
                    "npm-repair-library-distribution-drift")
            receipt["locks"].append(entry["lock"])
    return receipts


def resolve_findings(findings: list, observations: list[dict], receipts: list[dict]) -> tuple[list, list]:
    """Resolve an exact reviewed advisory revision only for verified fixed bytes."""
    observed = {(row["package"]["name"], row["package"]["version"], row["package"]["path"], row["id"], row["modified"])
                for batch in observations for row in batch.get("advisories", [])}
    fixed = set()
    for receipt in receipts:
        for advisory in receipt["advisories"]:
            require(set(advisory) == {"id", "modified"}, "npm-repair-advisory-policy")
            for path in receipt["locks"]:
                identity = (receipt["name"], receipt["version"], path, advisory["id"], advisory["modified"])
                if identity in observed:
                    fixed.add((advisory["id"], path, f"npm:{receipt['name']}@{receipt['version']}"))
    remaining, remediated = [], []
    for item in findings:
        key = (item.finding, item.path, item.package)
        (remediated if item.scanner == "osv" and key in fixed else remaining).append(item)
    return remaining, remediated
