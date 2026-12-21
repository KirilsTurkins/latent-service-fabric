"""Run a release registry harness on loopback with the pinned Linux test peer."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile

from tools.run_oci_registry_tests import FIXTURE, ready, tls_certificates

# /usr/local/bin/zot-linux-amd64-minimal from run_oci_registry_tests.IMAGE
ZOT = "13359b2882518625b2476198cdc2ae2ab03783a4df35d167a9f0976fc9ad90bb"


def configure(peer, root):
    if not peer.is_file() or peer.stat().st_size != 81797422:
        raise ValueError("expected the pinned minimal registry executable")
    target = root / "zot"
    with peer.open("rb") as source, target.open("xb") as dest:
        shutil.copyfileobj(source, dest)
    with target.open("rb") as staged:
        if hashlib.file_digest(staged, "sha256").hexdigest() != ZOT:
            raise ValueError("registry executable does not match the pinned image")
    target.chmod(0o700)
    tls_certificates(root)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = {
        "distSpecVersion": "1.1.1", "storage": {"rootDirectory": str(root / "storage"), "gc": False, "dedupe": False},
        "http": {"address": "127.0.0.1", "port": str(port),
                 "tls": {"cert": str(root / "server.pem"), "key": str(root / "server.key")},
                 "auth": {"htpasswd": {"path": str(FIXTURE)}, "failDelay": 0}},
        "log": {"level": "error"},
    }
    (root / "config.json").write_text(json.dumps(settings), encoding="ascii")
    return f"https://127.0.0.1:{port}"


@contextmanager
def running(peer, root):
    origin = configure(peer, root)
    with subprocess.Popen([root / "zot", "serve", root / "config.json"], cwd=root,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as child:
        try:
            ready(origin, root / "ca.pem", timeout=10)
            yield origin, child
        finally:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)


def exercise(args, root):
    with running(args.peer, root) as (origin, child):
        env = dict(os.environ, LSF_OCI_TEST_ORIGIN=origin, LSF_OCI_TEST_CA_DER=str(root / "ca.der"),
                   LSF_OCI_MEASURE_PACKAGE=str(args.package.resolve(strict=True)))
        command = [args.binary.resolve(strict=True), "--ignored", "--nocapture", "--test-threads=1"]
        for name in ("real_tls_registry_roundtrips_tag_race_auth_and_referrers",
                     "performance::benchmark_tls_registry_delivery"):
            if child.poll() is not None:
                raise RuntimeError("private registry ended early")
            result = subprocess.run([*command, "--exact", name], env=env, timeout=300,
                                    stdout=subprocess.PIPE, text=True)
            print(result.stdout, end="", flush=True)
            result.check_returncode()
            if "test result: ok. 1 passed" not in result.stdout:
                raise RuntimeError("missing registry test")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--peer", type=Path, required=True, help="zot-linux-amd64-minimal from the pinned test image")
    parser.add_argument("--binary", type=Path, required=True, help="release latent-oci registry integration test")
    parser.add_argument("--package", type=Path, required=True, help="local test-only SDK package directory")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lsf-registry-") as directory:
        exercise(args, Path(directory).resolve())


if __name__ == "__main__":
    main()
