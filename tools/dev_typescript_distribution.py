"""Capture the maintained Node/TypeScript compiler with its exact npm lock."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import shutil

from tools.dev_managed_distribution import extract, pack
from tools.dev_workflow.common import require

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {"node": {"url": "https://nodejs.org/dist/v24.22.3/node-v24.22.3-linux-x64.tar.gz",
    "version": "24.22.3", "maximum": 58330843,
    "sha256": "sha256:061ec3e3062115705b56b51fa9cc330ab50d34b6969387d4e4b1a50c6809acc2"}}


def prepare(payload: Path, output: Path, download, *, runtime_inputs:Path|None=None) -> None:
    from tools.typescript_capsule import install
    archive = output / "node.archive"
    download(archive, SOURCES["node"])
    node = extract(archive, output / "node-source", "node", source=SOURCES["node"])
    original = dict(os.environ)
    try:
        os.environ["PATH"] = str(node / "bin") + os.pathsep + original["PATH"]
        installed = install(output / "typescript-dependencies")
        # npm launch aliases are unused: the owner selects exact JS entrypoints.
        # Materializing .bin would duplicate scripts with a different module root.
        retained = output / "typescript-tools"
        shutil.copytree(installed, retained, ignore=shutil.ignore_patterns(".bin", "logs"))
        roots={"node": node, "tools": retained}
        if runtime_inputs is not None:
            from tools.typescript_guest.runtime_bundle import validate,regular_files
            expected=validate(runtime_inputs)
            original_runtime=regular_files(runtime_inputs)
            selected=output/'typescript-runtime'
            shutil.copytree(runtime_inputs,selected)
            if validate(selected)!=expected or regular_files(selected)!=original_runtime:
                raise ValueError('typescript-runtime-bundle-changed-during-capture')
            roots['typescript-runtime']=selected
        pack(roots, payload / "sdk")
        if runtime_inputs is not None and regular_files(runtime_inputs)!=original_runtime:
            raise ValueError('typescript-runtime-bundle-source-changed-during-pack')
        notices = payload / "licenses/typescript"
        notices.mkdir(parents=True)
        if runtime_inputs is not None:
            shutil.copytree(selected/'licenses',notices/'source-owned-runtime')
        shutil.copyfile(node / "LICENSE", notices / "Node-LICENSE.txt")
        shutil.copyfile(installed / "package-lock.json", notices / "package-lock.json")
        (notices / "README.txt").write_text(
            "Exact dependency license and notice files remain in sdk/managed.zip.\n"
            "sdk/managed-inputs.json records every file; compilation uses no npm install or network resolver.\n",
            encoding="utf-8")
    finally:
        os.environ.clear()
        os.environ.update(original)


def tls_toolchain(output: Path, bindgen: Path, download, source: Path) -> tuple[Path, dict]:
    from tools import dev_managed_distribution as managed, guest_tls_library as tls
    from tools.dotnet_guest import composer
    from tools.rust_capsule_project import digest, read_file
    from tools.typescript_guest.tls_profile import composer_identity

    raw = read_file(source, 6 * 1024 * 1024)
    require(digest(raw) == tls.ARCHIVE, 'guest-tls-source-release-changed')
    staging = output / 'typescript-tls'
    binaries = staging / 'bin'
    binaries.mkdir(parents=True, mode=0o700)
    (staging / (tls.RELEASE + '.tar.bz2')).write_bytes(raw)
    shutil.copy2(bindgen, binaries / 'wit-bindgen')
    pin = composer.selection(ROOT / 'sdk/dotnet-guest')
    wac = {'url': pin['url'], 'version': pin['version'], 'sha256': pin['digest'], 'maximum': pin['size']}
    download(binaries / 'wac', wac)
    composer_identity(binaries / 'wac')
    (binaries / 'wac').chmod(0o700)
    archive = output / 'typescript-wasi-sdk.archive'
    download(archive, managed.SOURCES['wasi-sdk'])
    compiler = managed.extract(archive, output / 'typescript-target-compiler', 'wasi-sdk')
    compiler.rename(staging / 'wasi-sdk')

    pins = {'typescript-tls-composer': wac, 'wasi-sdk': managed.SOURCES['wasi-sdk'],
            'mbedtls': {'url': tls.URL, 'version': tls.RELEASE, 'sha256': tls.ARCHIVE, 'maximum': len(raw)}}
    return staging, pins


def prepare_tls(payload: Path, output: Path, download, source: Path) -> dict:
    staging, pins = tls_toolchain(output, payload / 'sdk/bin/wit-bindgen', download, source)
    # The optional compiler has its own archive. A plain TypeScript project
    # never decompresses Clang or the C sysroot when installing runtime tools.
    destination = payload / 'sdk/typescript-guest-tls'
    destination.mkdir(mode=0o700)
    pack({'typescript-tls': staging}, destination)
    return pins


def dependency_packages() -> list[dict]:
    lock = json.loads((ROOT / "sdk/typescript-guest/tools/package-lock.json").read_bytes())
    result = []
    for name, item in sorted(lock["packages"].items()):
        if not name:
            continue
        algorithm, separator, encoded = item.get("integrity", "").partition("-")
        require(separator and algorithm in {"sha512", "sha256"}, "locked-npm-integrity-required")
        result.append({"SPDXID": "SPDXRef-npm-" + hashlib.sha256(name.encode()).hexdigest(),
            "name": name.rsplit("node_modules/", 1)[-1], "versionInfo": item["version"],
            "downloadLocation": item["resolved"], "filesAnalyzed": False,
            "licenseDeclared": item.get("license", "NOASSERTION"), "licenseConcluded": "NOASSERTION",
            "copyrightText": "NOASSERTION", "checksums": [{"algorithm": algorithm.upper(),
                "checksumValue": base64.b64decode(encoded, validate=True).hex()}],
            "comment": "Declared pinned npm dependency; sdk/managed-inputs.json identifies the platform files actually redistributed."})
    return result
