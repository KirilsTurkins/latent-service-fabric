"""Install the signed multi-key benchmark, keeping the shipped starter unchanged."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import time
from types import SimpleNamespace

from . import installed, machine
from .plan import file_id, PLAN, ROOT

STATE = PLAN["state"]


def build(path, contracts):
    from tools.native_counter import build as build_counter
    # Cargo and the linker independently size their pools from affinity.
    # Limit only fixture compilation, before starting either node or client.
    build_cpus = sorted(os.sched_getaffinity(0))[:PLAN["node"]["logical_cpus"]]
    with machine.affinity(build_cpus):
        build_counter(path, contracts.resolve(strict=True), sources=ROOT / "benchmarks/performance/counter")
    return path / "package"


def new_source(folder, installation):
    """Build and sign once. Each arm gets its own stopped copy of the same namespace."""
    release = installation.resolve(strict=True)
    helper = ROOT / "tools/native-fixture/target/release/latent-native-vm-fixture"
    package = build(folder / "build", ROOT / "target/release/examples/capsule_contracts")
    (folder / "signed").mkdir(mode=0o700)
    source = setup(folder / "signed", release, package, helper)
    return source, {"helper": file_id(helper), "component": file_id(package / "component.wasm")}


def sign(work, release, package, helper):
    from tools.native_counter import assets
    from tools.run_native_vm import check_public_fixture

    inputs = work / "inputs"
    shutil.copytree(release / "examples/echo", inputs / "examples/echo")
    (inputs / "examples/counter").mkdir()
    for name, source in assets(package).items():
        target = inputs / name
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source, target)
    signed = work / "signed"
    subprocess.run([helper, "--test-only", inputs, signed], timeout=120, check=True)
    check_public_fixture(signed / "counter", file_id(package / "component.wasm").split(":")[1])
    return signed


def reserve_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def setup(work, release, package, helper, *, with_echo=False):
    from tools import native_vm_guest as guest
    from tools.native_runtime import configuration
    from tools.native_runtime.layout import Layout
    from tools.native_vm_counter import Counter

    installed.private(work, True)
    signed = sign(work, release, package, helper)
    root = work / "r" / ("test-" + secrets.token_hex(12))
    layout = Layout.local(root / "runtime")
    layout.prefix.mkdir(mode=0o700, parents=True)
    root.chmod(0o700)
    configuration.provision(layout, (os.geteuid(), os.getegid()), configuration.LOCAL,
                            {"engine": {"compilerSha256": file_id(release / "bin/latent-aot-compiler")[7:]}},
                            None, reserve_port(), True)
    (layout.prefix / "run.lock").touch(mode=0o600, exist_ok=False)
    plan = {"localDirectory": str(layout.prefix), "inputDirectory": str(work),
            "counterFixture": str(signed / "counter"), "admissionPolicy": str(signed / "policy.json")}
    counter = Counter(plan, guest, release_directory=release)
    counter.example = package
    counter.configure()
    config = installed.read(layout.node)
    # Each retained commit reserves 24 KiB for audit and effect growth.
    # Fund the complete command window before timing either arm.
    config["state"]["store"]["maximumLogicalBytes"] = 64 * 1024**2
    limits = config["state"]["tenantQuotas"][0]["limits"]
    limits.update(resultBytes=48 * 1024**2, recoveryBytes=32 * 1024**2)
    config["cells"] = [{"class": "standard", "capacity": PLAN["node"]["cells"],
                        "maximumMemoryBytes": 67108864, "queueCapacity": STATE["max_outstanding"]}]
    counter.replace_node(config)
    for name in ("state", "state-checkpoint"):
        (layout.data / name).mkdir(mode=0o700)
    installed.write(root / "transaction-caller.json", installed.read(counter.client))
    installed.write(work / "operator.json", installed.read(counter.operator))
    fixture = SimpleNamespace(path=work, source=root, settings=config, node=layout.node, state=True)
    tools = release / "bin"

    def start():
        return installed.serve(tools / "latentd", tools / "latent", fixture,
                               enforce=False, cpus=None, client_cpus=None)

    with start():
        deployed = counter.publish()
        if with_echo:
            from . import client_fixture
            echo = release / "examples/echo"
            receipt = client_fixture.publish(echo, signed, counter)
            installed.write(root / "echo.json", {"publication": receipt["publication"]["id"],
                                                 "componentDigest": receipt["digest"]})
    # The admission clock protects restarts and stopped host inspection.
    # Preserve the floor. All provisioning precedes timing.
    time.sleep(6)
    hosts = counter.inspect(deployed)
    time.sleep(6)
    with start():
        counter.deploy(deployed, hosts)
        if with_echo:
            client_fixture.deploy(echo, receipt, counter)
    counter.replace_node(counter.active(deployed))
    time.sleep(6)
    quota = {"stateKeys": "64", "stateBytes": "4194304", "resultRows": str(STATE["maximum_result_rows"]),
             "resultBytes": str(limits["resultBytes"]), "effectRows": "96", "effectBytes": "4194304",
             "payloadBytes": "4194304", "recoveryBytes": str(limits["recoveryBytes"])}
    binding = guest.value(package / "transaction-binding.json")
    path = counter.record("namespace", {"stateSchema": binding["stateSchema"], "quota": quota})
    with start():
        result = counter.call("state", "create", *counter.authority(deployed), "--operation-id", "create-counter",
                              "--expected-generation", "0", "--configuration", path)
        if not result.get("auditAcknowledgement"):
            raise ValueError("missing audited creation receipt")
    installed.write(root / "last-deployment.json", {**deployed, "deployment": "native-counter"})
    time.sleep(6)
    return root


def prepare(server, deployed=None):
    fixture = server.fixture
    if deployed is None:
        deployed = fixture.deployed
    publication = deployed["publication"]
    live = installed.call(server.control, fixture, ["release", "lifecycle", "--publication", publication])["status"]
    if (live["eligibility"] != "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE"
            or live["record"]["componentDigest"] != deployed["componentDigest"]):
        raise ValueError("counter publication is no longer eligible")
    result = installed.call(server.control, fixture, ["--rpc-timeout-ms", "125000", "release", "prepare",
        "--publication", publication, "--lifecycle-generation", live["record"]["generation"],
        "--maximum-wait-ms", "120000"], timeout=130)
    if (result["componentDigest"] != deployed["componentDigest"] or result["prepared"] is not True
            or result["executionAuthorized"] is not False):
        raise ValueError("counter preparation failed")
