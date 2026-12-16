#!/usr/bin/env python3
"""Real committed-effect conformance with one pinned, disposable TLS JetStream."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import uuid

from provider_test_images import image as provider_image
from run_oci_registry_tests import command, certificates
from nats_test_support import PASSWORD
from nats_deferred_support import DeferredClient as Client

ROOT = Path(__file__).resolve().parents[1]
IMAGE = provider_image("NATS")
LABEL = "io.latent.nats-conformance"


def authorization(standalone_token):
    if type(standalone_token) is not bool:
        raise ValueError("explicit fixture authentication mode required")
    if standalone_token:
        # This isolated broker has a public test token. Native policy still
        # selects the approved topic; the token itself is not a guest grant.
        return {"token": PASSWORD}
    return {"users": [
        {"user":"operator", "password":PASSWORD, "permissions":{"publish":["$JS.API.>", "lsf.trigger.a"], "subscribe":["_INBOX.ADMIN.>"]}},
        {"user":"publisher", "password":PASSWORD, "permissions":{"publish":["lsf.deferred.allowed", "$JS.API.STREAM.INFO.DURABLE"], "subscribe":["_INBOX.LSF.>"]}},
        {"user":"observer", "password":PASSWORD, "permissions":{"publish":["$JS.API.STREAM.INFO.INBOX", "$JS.API.CONSUMER.INFO.INBOX.INPUT"], "subscribe":["_INBOX.LSF.>"]}},
    ]}


def close(name, token, identity):
    found = subprocess.run(["docker", "inspect", name], capture_output=True, text=True, timeout=15)
    if found.returncode:
        if not any(s in found.stderr.lower() for s in ("no such object", "no such container")):
            raise RuntimeError("cannot verify owned NATS cleanup")
        return
    info = json.loads(found.stdout)[0]
    if info["Config"].get("Labels", {}).get(LABEL) != token or (identity and info["Id"] != identity):
        raise RuntimeError("refusing to remove a container with different ownership")
    command(["docker", "rm", "--force", info["Id"]])


def test_command(manifest, suite="deferred_events"):
    if suite not in ("deferred_events",):
        raise RuntimeError("unknown NATS conformance suite")
    if manifest is None:
        return ["cargo", "test", "--locked", "--all-features", "-p", "latent-nats", "--test", suite,
                "real_deferred_", "--", "--ignored", "--nocapture", "--test-threads=1"]
    if manifest.stat().st_size > 32 * 1024 * 1024:
        raise RuntimeError("Cargo test manifest exceeds its finite limit")
    executables = set()
    with manifest.open(encoding="utf-8") as source:
        for line in source:
            if len(line) > 131072:
                raise RuntimeError("Cargo manifest line exceeds its finite limit")
            item = json.loads(line)
            if item.get("reason") == "compiler-artifact" and item.get("target", {}).get("name") == suite and item.get("profile", {}).get("test") and item.get("executable"):
                executables.add(item["executable"])
    if len(executables) != 1:
        raise RuntimeError("Cargo manifest must identify one NATS test harness")
    executable = Path(executables.pop()).resolve()
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
    if not executable.is_file() or not executable.is_relative_to(target):
        raise RuntimeError("NATS test harness must reside in this Cargo target directory")
    return [str(executable), "real_deferred_", "--ignored", "--nocapture", "--test-threads=1"]


def run(args, directory):
    certificates(directory)
    token=uuid.uuid4().hex
    name="lsf-nats-deferred-"+token
    remote="/tmp/"+name
    identity,remote_created=None,False
    try:
        port=4222
        network=["--publish","127.0.0.1::4222"]
        if args.cargo_container:
            port=int(command(["docker","exec",args.cargo_container,"python3","-c",
                "import socket; s=socket.socket(); s.bind(('127.0.0.1',0)); print(s.getsockname()[1])"]))
            network=["--network","container:"+args.cargo_container]
        config={"server_name":"lsf-conformance","port":port,"max_connections":32,"max_subscriptions":32,
            "max_payload":65536,"write_deadline":"1s",
            "jetstream":{"store_dir":"/data","max_memory_store":16777216,"max_file_store":16777216},
            "tls":{"cert_file":"/fixtures/server.pem","key_file":"/fixtures/server.key","handshake_first":True},
            "authorization":authorization(args.standalone_token)}
        (directory/"nats.conf").write_text(json.dumps(config),encoding="ascii")
        (directory/"nats.conf").chmod(0o644)
        identity=command(["docker","run","--detach","--name",name,"--label",f"{LABEL}={token}",*network,
            "--memory","256m","--memory-swap","256m","--cpus","1","--pids-limit","64","--read-only","--cap-drop","ALL",
            "--security-opt","no-new-privileges","--tmpfs","/data:rw,nosuid,nodev,size=33554432",
            "--log-driver","local","--log-opt","max-size=64k","--log-opt","max-file=1","--log-opt","compress=false",
            "--mount",f"type=bind,source={directory},target=/fixtures,readonly",IMAGE,"--config","/fixtures/nats.conf"])
        if args.cargo_container:
            command(["docker","exec",args.cargo_container,"mkdir","-m","700",remote]);remote_created=True
            for source,target in [(directory/"ca.pem","ca.pem"),(directory/"ca.der","ca.der"),(ROOT/"tools/nats_test_support.py","nats_test_support.py"),(ROOT/"tools/nats_deferred_support.py","control.py")]:
                command(["docker","cp",str(source),f"{args.cargo_container}:{remote}/{target}"])
            token_mode = "1" if args.standalone_token else "0"
            command(["docker","exec","-e",f"LSF_NATS_TEST_TOKEN_AUTH={token_mode}",args.cargo_container,
                     "python3",remote+"/control.py",str(port),remote+"/ca.pem","setup"],timeout=40)
            launch=["docker","exec","-w",args.workspace,"-e",f"LSF_NATS_TEST_PORT={port}","-e",f"LSF_NATS_TEST_CA={remote}/ca.der",
                "-e",f"LSF_NATS_TEST_PEM={remote}/ca.pem","-e",f"LSF_NATS_TEST_CONTROL={remote}/control.py",
                "-e",f"LSF_NATS_TEST_TOKEN_AUTH={token_mode}",args.cargo_container]
            env=None
        else:
            info=json.loads(command(["docker","inspect",identity]))[0]
            mapping=info["NetworkSettings"]["Ports"]["4222/tcp"]
            if len(mapping)!=1 or mapping[0]["HostIp"]!="127.0.0.1": raise RuntimeError("NATS fixture requires one loopback mapping")
            port=int(mapping[0]["HostPort"])
            Client(port,directory/"ca.pem",token_auth=args.standalone_token).prepare()
            launch=[]
            env=dict(os.environ,LSF_NATS_TEST_PORT=str(port),LSF_NATS_TEST_CA=str(directory/"ca.der"),
                LSF_NATS_TEST_PEM=str(directory/"ca.pem"),LSF_NATS_TEST_CONTROL=str(ROOT/"tools/nats_deferred_support.py"),
                LSF_NATS_TEST_TOKEN_AUTH="1" if args.standalone_token else "0")
        return subprocess.run([*launch,*test_command(args.test_manifest, args.suite)],cwd=ROOT,env=env,timeout=300).returncode
    finally:
        close(name,token,identity)
        if remote_created:
            cleanup="from pathlib import Path; import shutil,sys; p=Path(sys.argv[1]); assert p.parent==Path('/tmp') and p.name=='lsf-nats-deferred-'+sys.argv[2] and p.resolve()==p and not p.is_symlink(); shutil.rmtree(p)"
            command(["docker","exec",args.cargo_container,"python3","-c",cleanup,remote,token])
        print("Removed owned NATS server, bounded stream storage and TLS files",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cargo-container", help="existing bounded Linux test container")
    parser.add_argument("--workspace", default="/phase3-current")
    parser.add_argument("--test-manifest", type=Path, help="reuse the built workspace test harness in CI")
    parser.add_argument("--suite", choices=("deferred_events",), default="deferred_events")
    parser.add_argument("--standalone-token", action="store_true",
                        help="exercise the existing standalone token credential on the private broker")
    args = parser.parse_args()
    if args.cargo_container and args.test_manifest:
        parser.error("a local Cargo manifest cannot address another container's filesystem")
    target = ROOT / "target"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nats-deferred-", dir=target) as temporary:
        directory = Path(temporary).resolve()
        if not directory.is_relative_to(target.resolve()) or directory.is_symlink():
            raise RuntimeError("invalid temporary NATS test root")
        return run(args, directory)


if __name__ == "__main__":
    def interrupt(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    sys.exit(main())
