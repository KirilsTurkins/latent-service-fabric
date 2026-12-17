"""Exercise the actual candidate in isolated containers and stopped local volumes."""

from __future__ import annotations

import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import time
from types import SimpleNamespace

from tools.container_runtime.qualification import Drill

TOOLS = Path(__file__).resolve().parents[1]


def controller_context(directory, runtime, fixture):
    """The runtime receives no test code. Keep the synthetic public inputs in a separate image."""
    if not re.fullmatch(r"lsf-[a-z0-9-]{8,80}", runtime):
        raise ValueError("unexpected-qualification-runtime-name")
    directory.mkdir(mode=0o700)
    lab = directory / "lab"
    lab.mkdir(mode=0o755)
    for name in ("native_vm_counter.py", "native_vm_guest.py", "container_runtime/storage.py",
                 "container_runtime/qualification_counter_inside.py", "container_runtime/qualification_primitives.py"):
        shutil.copyfile(TOOLS / name, lab / Path(name).name)
    for name in ("configuration", "layout"):
        shutil.copyfile(TOOLS / "native_runtime" / (name + ".py"), directory / (name + ".py"))
    shutil.copyfile(fixture / "policy.json", lab / "policy.json")
    shutil.copytree(fixture / "counter", lab / "counter")
    (directory / "Dockerfile").write_text(f"""FROM {runtime}
USER 0:0
RUN install -d -m 0700 -o 10001 -g 10001 /srv/owner /srv/archive /srv/controller
COPY --chown=0:0 --chmod=0644 configuration.py layout.py /opt/lsf/runtime/native_runtime/
COPY --chown=0:0 lab /opt/lsf/controller/
RUN chmod -R u=rwX,go=rX /opt/lsf/controller
USER 10001:10001
ENTRYPOINT ["/usr/local/bin/python3", "-I", "/opt/lsf/controller/qualification_counter_inside.py"]
""", encoding="utf-8")


def mount(source, target, subpath="", *, readonly=False):
    value = f"type=volume,source={source},target={target}"
    if subpath:
        value += ",volume-nocopy,volume-subpath=" + subpath
    return ["--mount", value + (",readonly" if readonly else "")]


def verify_stop(status, output):
    if status != b"0":
        raise RuntimeError("counter-node-exit-status")
    records = [json.loads(line) for line in output.splitlines() if line.startswith(b"{")]
    stopped = [row for row in records if row.get("schemaVersion") == "latent.standalone.status.v1"
               and row.get("event") == "stopped"]
    if len(stopped) != 1 or stopped[0].get("clean") is not True or stopped[0].get("report", {}).get("clean") is not True:
        raise RuntimeError("counter-node-unclean-stop")


def verify_exclusion(diagnostic):
    if json.loads(diagnostic) != {"schemaVersion": "latent.container-failure.v1", "stage": "preflight",
                                  "reason": "container-state-is-owned-stop-the-existing-node", "ready": False}:
        raise RuntimeError("expected-container-ownership-refusal")


class CounterDrill(Drill):
    def exercise(self, runtime, controller):
        owner, archive, work = (self.volume(kind) for kind in ("owner", "archive", "controller"))
        initial = mount(owner, "/srv/owner")
        stopped = initial + mount(archive, "/srv/archive")
        scratch = mount(work, "/srv/controller")

        def roots(target, prefix="", *, writable=False, client=False):
            config = mount(target, "/etc/lsf", prefix + "config", readonly=not writable)
            if client:
                return config
            return config + mount(target, "/var/lib/lsf", prefix + "data") + mount(target, "/var/cache/lsf", prefix + "cache")

        def action(name, mounts, network="none"):
            helper = self.container("controller-" + name, [*mounts, *scratch, controller, name], network=network)
            return self.docker("start", "--attach", helper, timeout=160)[1]

        def live(name, target=owner, prefix=""):
            arguments = [*roots(target, prefix), runtime, "serve"]
            node = self.container("node-" + name, arguments, memory="2g")
            self.docker("start", node)
            action(name, roots(target, prefix, client=True), "container:" + node)
            if name == "commit":
                contender = self.container("contender", arguments, memory="2g")
                _, refusal = self.docker("start", "--attach", contender, codes=(1,), timeout=25)
                verify_exclusion(refusal)
            self.docker("stop", "--time", "20", node)
            status = self.docker("inspect", "--format", "{{.State.ExitCode}}", node)[1].strip()
            verify_stop(status, self.docker("logs", node)[1])

        offline = roots(owner, writable=True)
        action("allocate", initial)
        storage = json.loads(action("initialize", offline))
        if storage.get("passed") is not True or storage.get("filesystem") != "ext4":
            raise RuntimeError("supported-container-local-volume-required")
        live("publish")
        time.sleep(6)  # Offline inspection and each new owner acquire the durable admission clock lease.
        action("inspect", offline)
        time.sleep(6)
        live("deploy")
        action("activate", offline)
        time.sleep(6)
        live("create")
        time.sleep(6)
        live("commit")
        action("copy", stopped)
        time.sleep(6)
        live("verify", archive, "restored/")
        return {"schemaVersion": "latent.container-counter.v1", "storage": storage, "cleanStops": 5, "exclusiveOwner": True,
                "restoredCommandCount": 2, "committedValue": 7, "rejectionRetained": True, "minimumView": True,
                "remoteFilesystemQualified": False, "managedPlatformQualified": False}


def exercise(runtime: str, controller: str, output: Path):
    drill = CounterDrill(SimpleNamespace(output=output))
    try:
        return drill.exercise(runtime, controller)
    finally:
        drill.cleanup()


def qualify_candidate(args, root, policy, fixture):
    """Run only in candidate qualification. Published-release trust remains the installer default."""
    from tools.native_runtime import verify
    from tools.native_runtime.common import InstallError, require
    from tools.prepare_container_runtime import prepare_authenticated

    require(args.profile == "local-experimental-v1" and args.purpose == "candidate"
            and args.fixture_directory is None and args.fixture_helper is not None, "fresh-counter-candidate-required")
    trust = verify.PublisherTrust(policy, args.trusted_root, args.verifier, True)
    image = root / "container-image"
    receipt = prepare_authenticated(SimpleNamespace(version=args.version, output=image, release_directory=args.release_directory),
                                    trust)
    require(receipt["sourceCommit"] == args.commit, "container-candidate-source-mismatch")
    controller = root / "counter-controller"
    runtime = "lsf-counter-" + secrets.token_hex(12)
    controller_context(controller, runtime, fixture)
    names = []
    try:
        for directory, name in [(image, runtime), (controller, runtime + "-controller")]:
            result = subprocess.run(["docker", "build", "--quiet", "--tag", name, str(directory)],
                                    capture_output=True, timeout=360)
            require(result.returncode == 0, "counter-image-build-failed")
            names.append(name)
        observation = exercise(*names, root / "counter-results")
        identity = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", runtime],
                                           timeout=15, text=True).strip()
        require(bool(re.fullmatch(r"sha256:[0-9a-f]{64}", identity)), "counter-runtime-image-required")
        observation.update(runtimeImage=identity, archiveSha256=receipt["archive"]["sha256"],
                           sourceCommit=receipt["sourceCommit"])
        return observation
    except (RuntimeError, ValueError, subprocess.SubprocessError, OSError) as error:
        raise InstallError("container-counter-qualification-failed") from error
    finally:
        for name in reversed(names):
            result = subprocess.run(["docker", "image", "rm", name], capture_output=True, timeout=30)
            require(result.returncode == 0, "counter-image-cleanup-failed")
