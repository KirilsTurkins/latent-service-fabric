"""Install and recheck the pinned WAC executable for Rust worker HTTP compositions."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tempfile
import time
import urllib.request

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_observation import file_identity
from tools.rust_capsule_project import checked_path, digest, read_file, read_json

VERSION = '0.11.0'
SIZE = 22_917_648
DIGEST = 'sha256:83259349b630f79a60490322b068e7ad2dba784720b0d467decccc0aecc743b5'
URL = 'https://github.com/bytecodealliance/wac/releases/download/v0.11.0/wac-cli-x86_64-unknown-linux-musl'
IDENTITY = {'name': 'rust-worker-http-composer', 'size': SIZE, 'digest': DIGEST}


def observed(runtime: Path) -> Path:
    path = checked_path(runtime / 'worker-http-composer/wac')
    if file_identity(path, IDENTITY['name'], SIZE) != IDENTITY:
        raise ValueError('rust-worker-http-composer-identity')
    return path


def download() -> bytes:
    deadline = time.monotonic() + 180
    raw = bytearray()
    request = urllib.request.Request(URL, headers={'User-Agent': 'LSF-Rust-SDK'})
    with urllib.request.urlopen(request, timeout=30) as response:
        while block := response.read(64 * 1024):
            if time.monotonic() > deadline or len(raw) + len(block) > SIZE:
                raise ValueError('rust-worker-http-composer-download-bound')
            raw.extend(block)
    return bytes(raw)


def install(runtime: Path, source: Path | None = None) -> Path:
    runtime = checked_path(runtime)
    if read_json(runtime / 'INSTALL-COMPLETE.json', 1024 * 1024).get('schemaVersion') != 'latent.rust.wasi-http.prepared-adapter.v1':
        raise ValueError('rust-worker-http-prepared-runtime-required')
    directory = checked_path(runtime / 'worker-http-composer')
    directory.mkdir(mode=0o700, exist_ok=True)
    if (directory / 'wac').exists():
        return observed(runtime)
    raw = read_file(checked_path(source), SIZE) if source is not None else download()
    if len(raw) != SIZE or digest(raw) != DIGEST:
        raise ValueError('rust-worker-http-composer-identity')
    with tempfile.NamedTemporaryFile(dir=directory) as prepared:
        prepared.write(raw)
        prepared.flush()
        os.fchmod(prepared.fileno(), 0o700)
        try:
            os.link(prepared.name, directory / 'wac')
        except FileExistsError:
            pass
    return observed(runtime)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True, help='Prepared Rust WASI HTTP runtime directory')
    parser.add_argument('--source', type=Path, help='Install a previously downloaded copy of the pinned binary')
    args = parser.parse_args(argv)
    install(args.runtime, args.source)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
