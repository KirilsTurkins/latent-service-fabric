#!/usr/bin/env python3
"""Prepare a locked npm bundle without running downloaded package code.

npm overrides do not replace bundled dependencies. Install the complete
reviewed packages before npm executes, then authenticate the deterministic TAR
against package-lock.json. This is a derived distribution, not an upstream npm
release. All intermediate archives stay under ignored target/.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import io
import json
from pathlib import Path, PurePosixPath
import re
import ssl
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIMIT = 16 * 1024 * 1024
EXPANDED_LIMIT = 64 * 1024 * 1024
PROFILE = "npm-12.2.3-lsf-bundle-v10"
OUTPUT = ROOT / "target/website-package-manager" / (PROFILE + ".tar")
CACHE = OUTPUT.parent / "inputs"
NETWORK_TIMEOUT = 30.0
NETWORK_ATTEMPTS = 3


def integrity(raw: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("unexpected registry redirect")


def transient_transport(error: BaseException) -> bool:
    if isinstance(error, urllib.error.HTTPError):
        return False
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    # Protocol/certificate failures and HTTP responses never become retries.
    return isinstance(error, (ConnectionResetError, TimeoutError, ssl.SSLEOFError,
                              http.client.IncompleteRead, http.client.RemoteDisconnected))


def download(opener, url: str) -> bytes:
    deadline = time.monotonic() + NETWORK_TIMEOUT
    transferred = 0

    def remaining() -> float:
        value = deadline - time.monotonic()
        if value <= 0:
            raise TimeoutError("registry acquisition deadline")
        return min(value, NETWORK_TIMEOUT / NETWORK_ATTEMPTS)

    for attempt in range(NETWORK_ATTEMPTS):
        try:
            with opener.open(url, timeout=remaining()) as response:
                raw = bytearray()
                # HTTPResponse.read1 performs at most one underlying read. Keep
                # its socket timeout inside the original shared network budget.
                connection = response.fp.raw._sock
                while response.length != 0:
                    connection.settimeout(remaining())
                    allowance = LIMIT + 1 - transferred
                    if allowance <= 0:
                        raise ValueError("archive cumulative download bound")
                    part = response.read1(min(64 * 1024, allowance))
                    transferred += len(part)
                    raw.extend(part)
                    remaining()
                    if transferred > LIMIT:
                        raise ValueError("archive cumulative download bound")
                    if not part:
                        if response.length is not None and response.length > 0:
                            raise http.client.IncompleteRead(b"", response.length)
                        break
                remaining()
                return bytes(raw)
        except Exception as error:
            if isinstance(error, http.client.IncompleteRead):
                transferred += len(error.partial)
                if transferred > LIMIT:
                    raise ValueError("archive cumulative download bound") from error
            if (not transient_transport(error) or attempt + 1 == NETWORK_ATTEMPTS
                    or time.monotonic() >= deadline):
                raise
    raise AssertionError("unreachable registry acquisition")


def acquire(pin: dict, cache: Path, offline: bool) -> bytes:
    name, version = pin["name"], pin["version"]
    if ((name not in BUNDLE_PACKAGES and not re.fullmatch(r"[a-z][a-z0-9-]*", name))
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)):
        raise ValueError("invalid package identity")
    # Scoped tarball URLs use the leaf, but the cache key includes the scope.
    filename = f"{name.rsplit('/', 1)[-1]}-{version}.tgz"
    cached = cache / f"{name.replace('/', '-')}-{version}.tgz"
    if cached.exists():
        with cached.open("rb") as source:
            raw = source.read(LIMIT + 1)
    else:
        if offline:
            raise ValueError(f"offline input missing: {filename}")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        raw = download(opener, f"https://registry.npmjs.org/{name}/-/{filename}")
    if len(raw) > LIMIT or integrity(raw) != pin["integrity"]:
        raise ValueError(f"archive integrity/size mismatch: {filename}")
    cache.mkdir(parents=True, exist_ok=True)
    if not cached.exists():
        # A partial download must never become a valid cache input.
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temporary:
            temporary.write(raw)
            pending = Path(temporary.name)
        pending.replace(cached)
    return raw


def unpack(raw: bytes) -> dict[str, tuple[bytes, int]]:
    """Read authenticated tarballs into finite memory, never extract host paths."""
    files: dict[str, tuple[bytes, int]] = {}
    seen: set[str] = set()
    size = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for count, member in enumerate(archive, 1):
            name = member.name.rstrip("/")
            path = PurePosixPath(name)
            if (count > 6000 or not name or "\\" in name or path.is_absolute()
                    or any(part in {"", ".", ".."} for part in name.split("/"))
                    or path.parts[0] != "package" or name in seen):
                raise ValueError("invalid or duplicate archive path")
            seen.add(name)
            if member.isdir():
                continue
            if not member.isfile() or not 0 <= member.size <= 8 * 1024 * 1024:
                raise ValueError("unsupported archive member")
            size += member.size
            if size > EXPANDED_LIMIT:
                raise ValueError("expanded archive bound")
            source = archive.extractfile(member)
            if source is None:
                raise ValueError("missing member bytes")
            with source:
                value = source.read(member.size + 1)
            if len(value) != member.size:
                raise ValueError("truncated member")
            files[name] = value, 0o755 if member.mode & 0o111 else 0o644
    return files


def package(files: dict[str, tuple[bytes, int]], prefix: str = "package/") -> dict:
    return json.loads(files[prefix + "package.json"][0])


def repair_source(files: dict[str, tuple[bytes, int]], repair: dict) -> dict[str, tuple[bytes, int]]:
    """Apply one reviewed complete-file repair to authenticated upstream bytes."""
    profiles = {"braces": ("3.0.3", "braces-3.0.3-lsf-depth-v1"),
                "http-cache-semantics": ("4.3.0", "http-cache-semantics-4.3.0-lsf-cache-v1"),
                "deepmerge": ("4.3.1", "deepmerge-4.3.1-lsf-prototype-v1")}
    if (set(repair) != {"schema", "profile", "name", "version", "upstreamIntegrity", "files"}
            or repair["schema"] != 1 or repair["name"] not in profiles
            or (repair["version"], repair["profile"]) != profiles[repair["name"]]):
        raise ValueError("unreviewed source repair identity")
    manifest = package(files)
    expected = {"fill-range": "^7.1.1"} if repair["name"] == "braces" else {}
    if (manifest["name"] != repair["name"] or manifest["version"] != repair["version"]
            or manifest.get("dependencies", {}) != expected
            or manifest.get("optionalDependencies") or manifest.get("peerDependencies")
            or manifest.get("bundleDependencies") or manifest.get("bundledDependencies")
            or any(name.startswith("package/node_modules/") for name in files)
            or any(name in files for name in ("package/package-lock.json", "package/npm-shrinkwrap.json"))):
        raise ValueError("source repair package graph requires review")
    required = {"braces": {"lib/compile.js", "lib/expand.js", "lib/stringify.js", "lib/parse.js", "lib/utils.js"},
                "http-cache-semantics": {"index.js"},
                "deepmerge": {"index.js", "dist/cjs.js", "dist/umd.js"}}[repair["name"]]
    rows = repair["files"]
    if not isinstance(rows, list) or len(rows) != len(required):
        raise ValueError("source repair file coverage")
    result = files.copy()
    seen: set[str] = set()
    for row in rows:
        if (set(row) != {"path", "beforeSha256", "afterSha256", "edits"}
                or row["path"] not in required or row["path"] in seen
                or not all(isinstance(row[field], str) and re.fullmatch(r"[0-9a-f]{64}", row[field])
                           for field in ("beforeSha256", "afterSha256"))):
            raise ValueError("unreviewed source repair file")
        seen.add(row["path"])
        key = "package/" + row["path"]
        raw, mode = result[key]
        if hashlib.sha256(raw).hexdigest() != row["beforeSha256"]:
            raise ValueError("source repair preimage drift")
        edits = row["edits"]
        if not isinstance(edits, list) or not 0 < len(edits) <= 10:
            raise ValueError("source repair edit bound")
        text = raw.decode("utf-8")
        for edit in edits:
            if (set(edit) != {"before", "after", "count"}
                    or not all(isinstance(edit[field], str) and 0 < len(edit[field]) <= 8192 for field in ("before", "after"))
                    or edit["before"] == edit["after"] or type(edit["count"]) is not int
                    or not 0 < edit["count"] <= 4 or text.count(edit["before"]) != edit["count"]):
                raise ValueError("source repair edit drift")
            text = text.replace(edit["before"], edit["after"])
        patched = text.encode("utf-8")
        if patched == raw or hashlib.sha256(patched).hexdigest() != row["afterSha256"]:
            raise ValueError("source repair postimage drift")
        result[key] = patched, mode
    return result


def packed(files: dict[str, tuple[bytes, int]]) -> bytes:
    """Use the original deterministic, uncompressed USTAR format."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, (raw, mode) in sorted(files.items()):
            member = tarfile.TarInfo(name)
            member.size = len(raw)
            member.mode = mode
            member.mtime = member.uid = member.gid = 0
            archive.addfile(member, io.BytesIO(raw))
    return output.getvalue()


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


def repair_bundle(files: dict[str, tuple[bytes, int]], repair: dict, base: dict) -> dict[str, tuple[bytes, int]]:
    """Adapt npm consumers to the upstream tar stream and workspace matching APIs."""
    if (set(repair) != {"schema", "profile", "name", "version", "upstreamIntegrity", "files"}
            or repair["schema"] != 1 or repair["profile"] != "npm-12.2.3-lsf-consumer-compat-v2"
            or repair["name"] != base["name"] or repair["version"] != base["version"]
            or repair["upstreamIntegrity"] != base["integrity"]):
        raise ValueError("bundle repair identity")
    rows = repair["files"]
    if (not isinstance(rows, list) or len(rows) != len(BUNDLE_REPAIR_FILES)
            or {row.get("path") for row in rows} != BUNDLE_REPAIR_FILES):
        raise ValueError("bundle repair file coverage")
    output = files.copy()
    for row in rows:
        if (set(row) != {"path", "beforeSha256", "afterSha256", "edits"}
                or not all(isinstance(row[field], str) and re.fullmatch(r"[0-9a-f]{64}", row[field])
                           for field in ("beforeSha256", "afterSha256"))):
            raise ValueError("bundle repair file identity")
        key = "package/" + row["path"]
        raw, mode = files[key]
        if hashlib.sha256(raw).hexdigest() != row["beforeSha256"]:
            raise ValueError("bundle repair preimage drift")
        edits = row["edits"]
        if not isinstance(edits, list) or not 0 < len(edits) <= 11:
            raise ValueError("bundle repair edit bound")
        value = raw.decode("utf-8")
        for edit in edits:
            if (set(edit) != {"before", "after", "count"}
                    or not all(isinstance(edit[field], str) and 0 < len(edit[field]) <= 8192 for field in ("before", "after"))
                    or edit["before"] == edit["after"] or type(edit["count"]) is not int
                    or not 0 < edit["count"] <= 4 or value.count(edit["before"]) != edit["count"]):
                raise ValueError("bundle repair edit drift")
            value = value.replace(edit["before"], edit["after"])
        patched = value.encode("utf-8")
        if patched == raw or hashlib.sha256(patched).hexdigest() != row["afterSha256"]:
            raise ValueError("bundle repair postimage drift")
        output[key] = patched, mode
    return output


def without_project_initializer(files: dict) -> dict:
    """The website consumes existing locks. Never ship the interactive project generator."""
    manifest = package(files)
    dependency = "init-package-json"
    if (manifest.get("dependencies", {}).get(dependency) != "^9.0.0"
            or manifest.get("bundleDependencies", []).count(dependency) != 1):
        raise ValueError("unexpected npm project initializer")
    del manifest["dependencies"][dependency]
    manifest["bundleDependencies"].remove(dependency)
    for name, version in ((dependency, "9.0.0"), ("promzard", "4.0.0")):
        prefix = "package/node_modules/" + name + "/"
        original = package(files, prefix)
        if ((original.get("name"), original.get("version")) != (name, version)
                or any("/node_modules/" + name + "/" in path and not path.startswith(prefix) for path in files)):
            raise ValueError("unexpected bundled initializer dependency")
        files = {path: item for path, item in files.items() if not path.startswith(prefix)}
    path = "package/package.json"
    files[path] = (json.dumps(manifest, indent=2) + "\n").encode(), files[path][1]
    return files


def compose(base: bytes, patches: list[tuple[dict, bytes]], *, repair: dict | None = None,
            bundle_repair: dict | None = None, base_pin: dict | None = None) -> bytes:
    files = unpack(base)
    manifest = package(files)
    if manifest["name"] != "npm" or manifest["version"] != "12.2.3":
        raise ValueError("unexpected npm source")
    if any(name in files for name in ("package/package-lock.json", "package/npm-shrinkwrap.json")):
        raise ValueError("embedded npm lock requires separate review")
    names: set[str] = set()
    for pin, raw in patches:
        name = pin["name"]
        if name not in BUNDLE_PACKAGES or name in names:
            raise ValueError("unexpected bundle replacement")
        names.add(name)
        prefix = "package/node_modules/" + name + "/"
        # The new matcher has no previous copy. Every replacement must
        # start from exactly its root member, without shadow packages.
        present = [k for k in files if k.endswith("/node_modules/" + name + "/package.json")]
        if name == NEW_MEMBER:
            if pin["from"] is not None or present or any(k.startswith(prefix) for k in files):
                raise ValueError("unexpected existing matcher")
        else:
            if present != [prefix + "package.json"] or any(k.startswith(prefix + "node_modules/") for k in files):
                raise ValueError("shadowed replacement dependency graph requires review")
            old = package(files, prefix)
            if old["name"] != name or old["version"] != pin["from"]:
                raise ValueError("unexpected original bundled package")
        replacement = unpack(raw)
        new = package(replacement)
        expected = pin["dependencies"]
        if (new["name"] != name or new["version"] != pin["version"]
                or new.get("dependencies", {}) != expected
                or new.get("optionalDependencies") or new.get("peerDependencies")
                or new.get("bundleDependencies") or new.get("bundledDependencies")
                or any(key.startswith("package/node_modules/") for key in replacement)
                or "package/package-lock.json" in replacement or "package/npm-shrinkwrap.json" in replacement):
            raise ValueError("replacement package graph requires review")
        if name == "brace-expansion":
            # The authenticated npm archive already contains this exact dependency.
            # Do not resolve or install a new graph during source preparation.
            dependency = package(files, "package/node_modules/balanced-match/")
            if (old.get("dependencies") != expected
                    or dependency.get("name") != "balanced-match" or dependency.get("version") != "4.0.4"
                    or dependency.get("dependencies") or dependency.get("optionalDependencies")
                    or dependency.get("peerDependencies")):
                raise ValueError("replacement dependency graph requires review")
            if any(key.startswith(prefix + "node_modules/") for key in files):
                raise ValueError("shadowed replacement dependency requires review")
        if name == "postcss-selector-parser":
            if old.get("dependencies") != {"cssesc": "^3.0.0", "util-deprecate": "^1.0.2"} or any(key.startswith(prefix + "node_modules/") for key in files):
                raise ValueError("replacement dependency graph requires review")
            for dependency_name, version in (("cssesc", "3.0.0"), ("util-deprecate", "1.0.2")):
                dependency = package(files, "package/node_modules/" + dependency_name + "/")
                if (dependency.get("name") != dependency_name or dependency.get("version") != version
                        or dependency.get("dependencies") or dependency.get("optionalDependencies")
                        or dependency.get("peerDependencies") or dependency.get("bundleDependencies")
                        or dependency.get("bundledDependencies")):
                    raise ValueError("replacement dependency graph requires review")
            # Selector-parser 7.2 dropped the sole dependency on cssesc in this npm archive.
            files = {path: item for path, item in files.items() if not path.startswith("package/node_modules/cssesc/")}
        if name == "tar":
            # tar 8 ships its dependencies. npm drops these unused root
            # entries from the lock but would still unpack the old files.
            # The nested yallist 4 used by minipass-pipeline stays intact.
            for dependency, version in (("@isaacs/fs-minipass", "4.0.1"), ("chownr", "3.0.0"), ("yallist", "5.0.0")):
                root = "package/node_modules/" + dependency + "/"
                previous = package(files, root)
                if (previous.get("name"), previous.get("version")) != (dependency, version):
                    raise ValueError("unexpected tar dependency")
                files = {path: item for path, item in files.items() if not path.startswith(root)}
        if name == "http-cache-semantics" and repair is not None:
            if repair["upstreamIntegrity"] != pin["integrity"]:
                raise ValueError("source repair archive identity drift")
            replacement = repair_source(replacement, repair)
        files = {key: value for key, value in files.items() if not key.startswith(prefix)}
        for key, value in replacement.items():
            files[prefix + key.removeprefix("package/")] = value
    if names != BUNDLE_PACKAGES:
        raise ValueError("incomplete bundle replacement")
    if bundle_repair is not None:
        if base_pin is None or integrity(base) != base_pin["integrity"]:
            raise ValueError("bundle repair upstream identity")
        files = repair_bundle(without_project_initializer(files), bundle_repair, base_pin)
    return packed(files)


def library_material(pins: dict, acquired: list[tuple[dict, bytes]], *, offline: bool) -> tuple[dict, dict]:
    """Authenticate the three fixed repair documents and their upstream archives."""
    if set(pins) != {"schema", "profile", "base", "patches", "libraries", "repairs", "bundleRepair"}:
        raise ValueError("source repair profile fields")
    if not isinstance(pins["libraries"], list) or [pin.get("name") for pin in pins["libraries"]] != ["braces", "deepmerge"]:
        raise ValueError("source repair library selection")
    material = {pin["name"]: (pin, raw) for pin, raw in acquired}
    for library in pins["libraries"]:
        material[library["name"]] = library, acquire(library, CACHE, offline)
    repairs = {}
    if not isinstance(pins["repairs"], list) or len(pins["repairs"]) != 3:
        raise ValueError("source repair document coverage")
    for row in pins["repairs"]:
        if (set(row) != {"path", "sha256"} or row["path"] not in {"repairs/braces.json", "repairs/http-cache-semantics.json", "repairs/deepmerge.json"}
                or not isinstance(row["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])):
            raise ValueError("source repair document identity")
        with (HERE / row["path"]).open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError("source repair document drift")
        record = json.loads(raw)
        name = row["path"].removeprefix("repairs/").removesuffix(".json")
        if name in repairs or record["name"] != name or record["upstreamIntegrity"] != material[name][0]["integrity"]:
            raise ValueError("source repair upstream identity drift")
        repairs[name] = record
    if set(repairs) != {"braces", "http-cache-semantics", "deepmerge"}:
        raise ValueError("source repair coverage")
    libraries = {name: packed(repair_source(unpack(material[name][1]), repair)) for name, repair in repairs.items()}
    return libraries, repairs


def bundle_material(pins: dict) -> dict:
    row = pins["bundleRepair"]
    if (set(row) != {"path", "sha256"} or row["path"] != "repairs/npm-consumers.json"
            or not isinstance(row["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])):
        raise ValueError("bundle repair document identity")
    with (HERE / row["path"]).open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError("bundle repair document drift")
    return json.loads(raw)


def verify_library_locks(libraries: dict, repairs: dict) -> None:
    for directory in (ROOT / "website", ROOT / "examples/framework-compatibility"):
        lock = json.loads((directory / "package-lock.json").read_text(encoding="utf-8"))
        for name, raw in libraries.items():
            archive = "file:" + ("../" if directory == ROOT / "website" else "../../") + "target/website-package-manager/" + repairs[name]["profile"] + ".tar"
            selected = [row for path, row in lock["packages"].items() if path.rsplit("node_modules/", 1)[-1] == name]
            if not selected or any(row.get("version") != repairs[name]["version"] or row.get("resolved") != archive
                                   or row.get("integrity") != integrity(raw) or row.get("link") for row in selected):
                raise ValueError("prepared library differs from reviewed package lock")


def prepare(*, offline: bool = False, refresh: bool = False) -> str:
    pins = json.loads((HERE / "source.json").read_text(encoding="utf-8"))
    if pins.get("schema") != 1 or pins.get("profile") != PROFILE:
        raise ValueError("unsupported bundle source profile")
    acquired = [(pin, acquire(pin, CACHE, offline)) for pin in pins["patches"]]
    libraries, repairs = library_material(pins, acquired, offline=offline)
    raw = compose(acquire(pins["base"], CACHE, offline), acquired, repair=repairs["http-cache-semantics"],
                  bundle_repair=bundle_material(pins), base_pin=pins["base"])
    actual = integrity(raw)
    if not refresh:
        lock = json.loads((HERE / "package-lock.json").read_text(encoding="utf-8"))
        row = lock["packages"]["node_modules/npm"]
        expected_path = "file:../../target/website-package-manager/" + PROFILE + ".tar"
        if row.get("resolved") != expected_path or row.get("integrity") != actual:
            raise ValueError("prepared npm differs from reviewed package lock")
        verify_library_locks(libraries, repairs)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    outputs = {OUTPUT: raw, **{OUTPUT.parent / (repairs[name]["profile"] + ".tar"): value for name, value in libraries.items()}}
    for path, value in outputs.items():
        with tempfile.NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as temporary:
            temporary.write(value)
            pending = Path(temporary.name)
        pending.replace(path)
    return actual


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use only authenticated cached inputs")
    parser.add_argument("--refresh", action="store_true", help="Maintainer-only: prepare an unlocked candidate for explicit lock regeneration")
    args = parser.parse_args()
    actual = prepare(offline=args.offline, refresh=args.refresh)
    print(("UNLOCKED CANDIDATE: " if args.refresh else "Verified npm bundle: ") + actual)


if __name__ == "__main__":
    main()
