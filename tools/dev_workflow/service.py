"""Linux supervisor owns one workspace node and a bounded private control socket."""
from __future__ import annotations

import ctypes
from pathlib import Path
import os
import selectors
import signal
import socket
import struct
import subprocess
import sys
import time

from tools.build_process_linux import OwnedProcess
from tools.native_runtime import checks, lifecycle
from tools.native_runtime.common import InstallError
from tools.native_runtime.layout import Layout, node_identity
from . import paths, process, state
from .common import DevError, MAX_LOG, decode, digest, encode, require
from .node_output import NodeOutput, check_port


def parent_death():
    parent = os.getppid()
    libc = ctypes.CDLL(None, use_errno=True)
    # The supervisor is single-threaded. Abrupt supervisor death kills its node.
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
        os._exit(125)


def socket_path(root: Path) -> Path:
    result = root / "control.sock"
    require(len(os.fsencode(result)) <= 100, "private-linux-home-path-too-long")
    return result


def guest_instance() -> dict:
    # A distro restart can replace its PID namespace without rebooting the shared
    # WSL kernel. Record both; a stale numeric PID is never an ownership proof.
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    init = Path("/proc/1/stat").read_text().rsplit(")", 1)[1].split()
    return {"bootId": boot, "pidNamespace": str(Path("/proc/self/ns/pid").stat().st_ino), "initStartTicks": init[19]}


def disconnected(root: Path) -> dict:
    prior = state.load(root, "lifecycle.json") if (root / "lifecycle.json").exists() else {"state": "stopped", "dataRetained": True}
    if prior["state"] in {"stopped", "purged"}:
        return prior
    previous = prior.get("guestInstance")
    if previous and previous != guest_instance():
        # No process from an old boot/PID namespace can survive here. Confirm
        # that a new controller has not already acquired this workspace.
        with state.lock(root, "supervisor.lock"), state.lock(root / "runtime", "run.lock"):
            prior.update(state="stopped", reaped=True, cleanShutdown=False,
                         failure="guest-restarted-inspect-operation-receipts", dataRetained=True)
            state.atomic(root, "lifecycle.json", prior)
        return prior
    raise DevError("supervisor-disconnected-cleanup-unknown", uncertain=True)


def resident_pages(data: bytes) -> dict:
    """Reduce Linux smaps_rollup to byte counts without exposing its address range."""
    names = {b"Rss:", b"Pss:", b"Anonymous:", b"Private_Clean:", b"Private_Dirty:",
             b"Shared_Clean:", b"Shared_Dirty:", b"Swap:"}
    fields = {}
    if len(data) > 16384:
        return {}
    for line in data.splitlines():
        parts = line.split()
        if not parts or parts[0] not in names:
            continue
        if (len(parts) != 3 or parts[0] in fields or parts[2] != b"kB"
                or not parts[1].isdigit() or len(parts[1]) > 15):
            return {}
        fields[parts[0]] = int(parts[1]) * 1024
    if fields.keys() != names:
        return {}
    private = fields[b"Private_Clean:"] + fields[b"Private_Dirty:"]
    shared = fields[b"Shared_Clean:"] + fields[b"Shared_Dirty:"]
    rss = fields[b"Rss:"]
    if (private + shared != rss or fields[b"Anonymous:"] > rss
            or not 0 < fields[b"Pss:"] <= rss):
        return {}
    return {"residentBytes": rss, "proportionalBytes": fields[b"Pss:"],
            "anonymousBytes": fields[b"Anonymous:"], "privateBytes": private,
            "sharedBytes": shared, "swapBytes": fields[b"Swap:"]}


def node_usage(owner) -> dict:
    """Sample our unreaped child. Never publish process IDs or raw procfs data."""
    if owner.exited():
        return {}
    try:
        with Path(f"/proc/{owner.process.pid}/status").open("rb") as stream:
            data = stream.read(16385)
        if len(data) > 16384 or owner.exited():
            return {}
        fields = {line.split(b":", 1)[0]: line.split()[1:] for line in data.splitlines()
                  if line.startswith((b"VmRSS:", b"VmHWM:", b"Threads:"))}
        if any(fields[key][1:] != [b"kB"] for key in (b"VmRSS", b"VmHWM")):
            return {}
        usage = {"rssBytes": int(fields[b"VmRSS"][0]) * 1024,
                 "peakRssBytes": int(fields[b"VmHWM"][0]) * 1024,
                 "threads": int(fields[b"Threads"][0])}
        try:
            with Path(f"/proc/{owner.process.pid}/smaps_rollup").open("rb") as stream:
                pages = resident_pages(stream.read(16385))
            if pages:
                usage["residentPages"] = pages
        except OSError:
            # Some installations restrict smaps independently of status.
            pass
        return {} if owner.exited() else usage
    except (OSError, KeyError, ValueError, IndexError):
        return {}


def request(root: Path, operation: str, *, timeout: float = 30) -> dict:
    require(operation in {"status", "logs", "usage", "down"}, "supervisor-command")
    paths.private_root(root)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout("supervisor-control-deadline")
            connection.settimeout(remaining)
            try:
                connection.connect(str(socket_path(root)))
                break
            except BlockingIOError:
                # Linux AF_UNIX may report EAGAIN rather than waiting for its
                # bounded listen queue. No command has been sent at this point.
                time.sleep(min(0.01, remaining))
        peer = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        require(struct.unpack("3i", peer)[1] == os.geteuid(), "supervisor-peer-owner")
        connection.sendall(encode({"operation": operation}))
        connection.shutdown(socket.SHUT_WR)
        data = bytearray()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout("supervisor-control-deadline")
            connection.settimeout(remaining)
            raw = connection.recv(min(65536, MAX_LOG * 2 + 1 - len(data)))
            if not raw:
                break
            data.extend(raw)
            require(len(data) <= MAX_LOG * 2, "supervisor-response-limit")
        return decode(bytes(data), MAX_LOG * 2)


def require_start(layout: Layout, original_after_refused_upgrade: bool) -> None:
    if original_after_refused_upgrade:
        lifecycle.require_local_start(layout, node_identity(layout), original_after_refused_upgrade=True)
    else:
        # The contributor source probe stages its own verified bytes without
        # claiming a native installation. Ordinary startup still checks preflight.
        lifecycle.require_settled_installation(layout)


def start(root: Path, helper: Path, *, original_after_refused_upgrade: bool = False) -> dict:
    from .common import MAX_START_SECONDS
    deadline = time.monotonic() + MAX_START_SECONDS
    layout = Layout.local(root / "runtime")
    try:
        require_start(layout, original_after_refused_upgrade)
    except InstallError as error:
        raise DevError("workspace-start-installation-state-refused") from error
    checks.preflight(layout)
    try:
        current = request(root, "status", timeout=2)
        require(current.get("state") == "ready", "existing-supervisor-not-ready")
        require(not original_after_refused_upgrade or current.get("originalAfterRefusedUpgrade") is True,
                "workspace-start-installation-state-refused")
        return current
    except (FileNotFoundError, ConnectionRefusedError):
        disconnected(root)
    # The durable record is diagnostic only; it never authorizes killing a PID.
    node_config = decode(paths.read(layout.node.parent, layout.node.name))
    check_port(node_config["bind"])
    wait_for_restart_lease(root, node_config)
    state.atomic(root, "lifecycle.json", {"state": "starting", "profile": node_config["securityProfile"],
                                         "guestInstance": guest_instance()})
    command = [sys.executable, "-I", "-B", str(helper), "supervise", str(root)]
    if original_after_refused_upgrade:
        command.append("--original-after-refused-upgrade")
    child = subprocess.Popen(command,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True, start_new_session=True, env=process.environment())
    while time.monotonic() < deadline:
        require(child.poll() is None, "workspace-supervisor-start-failed")
        try:
            result = request(root, "status", timeout=1)
            if result.get("state") == "ready":
                return result
            require(result.get("state") != "failed", "workspace-node-start-failed")
        except (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, socket.timeout):
            pass
        time.sleep(0.05)
    raise DevError("workspace-readiness-deadline-status-required", uncertain=True)


def restart_delay(previous: dict) -> float:
    """Credit time since confirmed reap only in the same boot and PID namespace.

    This is a scheduling hint. The runtime still enforces the persisted clock
    floor, including after a suspend, wall-clock change or damaged receipt.
    """
    when = previous.get("reapedAt")
    if (previous.get("cleanShutdown") is not True or not isinstance(when, dict)
            or any(type(when.get(field)) is not int or when[field] <= 0 for field in ("monotonic", "wall"))
            or previous.get("guestInstance") != guest_instance()):
        return 5
    # Only the previous authenticated node's setting bounds its lease.
    # A new configuration can never shorten the delay on an older receipt.
    lease = when.get("clockLeaseSeconds", 5)
    if type(lease) is not int or not 1 <= lease <= 5:
        return 5
    elapsed = min(time.monotonic_ns() - when["monotonic"], time.time_ns() - when["wall"])
    return max(0, lease * 1_000_000_000 - max(0, elapsed)) / 1_000_000_000


def restart_wait(root: Path, previous: dict) -> float:
    """An offline inspection can reserve a new lease after the last node stopped."""
    delay = restart_delay(previous)
    if delay >= 5:
        return delay
    # The floor can only extend the scheduling hint. Only the node validates
    # policy ownership and the ledger, and rejects rollback at actual startup.
    try:
        floor = decode(paths.read(root / "runtime/data/supply-chain", "floor.json", 4096), 4096)
    except (DevError, OSError):
        return 5
    if not isinstance(floor, dict) or type(floor.get("formatVersion")) is not int or floor["formatVersion"] != 1:
        return 5
    until = floor.get("restartNotBefore")
    if type(until) is not int or not 0 < until < 2**64:
        return 5
    remaining = until * 1_000_000_000 - time.time_ns()
    return max(delay, min(5_000_000_000, remaining) / 1_000_000_000)


def wait_for_restart_lease(root: Path, node_config: dict) -> None:
    if node_config["supplyChain"]["mode"] != "enforced" or not (root / "lifecycle.json").exists():
        return
    # The runtime persists a future clock ceiling. Its public configuration
    # bounds that lease to at most five seconds. Wait after confirmed process
    # cleanup; never edit the ledger, advance the clock or retry an effect.
    with state.lock(root, "supervisor.lock"), state.lock(root / "runtime", "run.lock"):
        previous = state.load(root, "lifecycle.json")
        require(previous["state"] == "stopped" and previous.get("reaped") is True,
                "confirm-stopped-owner-before-enforced-restart")
        delay = restart_wait(root, previous)
        deadline = time.monotonic() + delay
        while (remaining := deadline - time.monotonic()) > 0:
            time.sleep(min(0.1, remaining))


def supervise(root: Path, *, original_after_refused_upgrade: bool = False) -> int:
    paths.private_root(root)
    layout = Layout.local(root / "runtime")
    owner = OwnedProcess()
    selector = selectors.DefaultSelector()
    reaped = False
    output = None
    http_peer_owner = None
    event_peer_owner = None
    selected_socket = socket_path(root)
    with state.lock(root, "supervisor.lock"), state.lock(layout.prefix, "run.lock"):
        require_start(layout, original_after_refused_upgrade)
        node_config = decode(paths.read(layout.node.parent, layout.node.name))
        profile = node_config["securityProfile"]
        current = {"state": "starting", "profile": profile, "node": node_config["nodeId"], "guestInstance": guest_instance()}
        if original_after_refused_upgrade:
            current["originalAfterRefusedUpgrade"] = True
        if selected_socket.exists():
            require(selected_socket.is_socket() and selected_socket.lstat().st_uid == os.geteuid(), "unsafe-control-socket")
            selected_socket.unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(selected_socket))
        selected_socket.chmod(0o600)
        server.listen(1)
        server.setblocking(False)
        selector.register(server, selectors.EVENT_READ, "control")
        try:
            redactions = [item["token"] for item in node_config["credentials"]]
            if (root / "test-profile.json").exists():
                selected = state.load(root, "test-profile.json")
                selected_secrets = (selected.get("fixtures") or {}).get("secrets")
                if selected_secrets is not None:
                    from . import secret_fixture
                    require(profile == "local-experimental-v1"
                            and selected["configurationSha256"] == digest(paths.read(layout.node.parent, layout.node.name)),
                            "secret-fixture-node-configuration-changed")
                    redactions.extend(raw.decode("ascii") for raw in secret_fixture.values(root, selected_secrets))
                fixture = (selected.get("fixtures") or {}).get("http")
                if fixture is not None:
                    from .http_peer import Peer
                    require(root.name.startswith("test-") and profile == "local-experimental-v1"
                            and selected["configurationSha256"] == digest(paths.read(layout.node.parent, layout.node.name)),
                            "http-fixture-node-configuration-changed")
                    http_peer_owner = Peer(root, fixture, selector)
                    # Neither node diagnostics nor public fixture receipts may
                    # disclose the operator-injected provider credential.
                    secret = http_peer_owner.authorization.decode("ascii")
                    redactions.extend((secret, secret.removeprefix("Bearer ")))
                    current["fixtures"] = {"http": http_peer_owner.observation()}
                fixture = (selected.get("fixtures") or {}).get("events")
                if fixture is not None:
                    from .event_peer import Peer
                    require(root.name.startswith("test-") and profile == "local-experimental-v1"
                            and selected["configurationSha256"] == digest(paths.read(layout.node.parent, layout.node.name)),
                            "event-fixture-node-configuration-changed")
                    event_peer_owner = Peer(root, fixture, selector)
                    redactions.append(event_peer_owner.authorization.decode("ascii"))
                    current.setdefault("fixtures", {})["events"] = event_peer_owner.observation()
            binary = checks.current(layout) / "bin/latentd"
            owner.process = subprocess.Popen([str(binary), "serve", "--config", str(layout.node)],
                cwd=layout.data, env=process.environment(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True, start_new_session=True,
                preexec_fn=parent_death)
            output = NodeOutput(owner.process, redactions)
            # A different process can win the port after the bind check. Wait
            # for the owned listener, then authenticate within the same budget.
            deadline = time.monotonic() + 120
            current["providers"] = output.bound(node_config, owner.exited, deadline)
            current["readiness"] = checks.readiness(
                layout, timeout=deadline - time.monotonic(), exited=owner.exited)
            current["state"] = "ready"
            state.atomic(root, "lifecycle.json", current)
            # Correlate two private usage requests with this child lifetime.
            # The random value has no authority and never enters a report.
            process_instance = os.urandom(16).hex()
            stopping = False
            while not stopping:
                if owner.exited():
                    raise DevError("owned-node-exited")
                require(output.failure is None, "node-output-read-failed")
                if http_peer_owner is not None:
                    http_peer_owner.check()
                    current["fixtures"]["http"] = http_peer_owner.observation()
                if event_peer_owner is not None:
                    event_peer_owner.check()
                    current["fixtures"]["events"] = event_peer_owner.observation()
                for key, _events in selector.select(timeout=0.2):
                    if key.data == "http-fixture":
                        http_peer_owner.event(key, _events)
                        continue
                    if key.data == "event-fixture":
                        event_peer_owner.event(key, _events)
                        continue
                    connection, _address = server.accept()
                    with connection:
                        try:
                            connection.settimeout(2)
                            peer = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                            require(peer[1] == os.geteuid(), "supervisor-request-owner")
                            raw = bytearray()
                            while part := connection.recv(4097 - len(raw)):
                                raw.extend(part)
                                require(len(raw) <= 4096, "supervisor-request-byte-limit")
                            document = decode(bytes(raw), 4096)
                            require(set(document) == {"operation"}, "supervisor-request-fields")
                            operation = document["operation"]
                            require(operation in {"status", "logs", "usage", "down"}, "supervisor-command")
                        except (DevError, OSError):
                            # A partial/malformed controller connection owns no
                            # node process. In particular startup probes may
                            # time out while retained packages are verified.
                            continue
                        if http_peer_owner is not None:
                            http_peer_owner.check()
                            current["fixtures"]["http"] = http_peer_owner.observation()
                        if event_peer_owner is not None:
                            event_peer_owner.check()
                            current["fixtures"]["events"] = event_peer_owner.observation()
                        if operation == "usage":
                            result = node_usage(owner)
                            if result:
                                result["processInstance"] = process_instance
                        elif operation == "logs":
                            # Only the node's structured bounded diagnostics are returned.
                            result = {**current, "logs": output.logs()}
                        elif operation == "down":
                            stopping = True
                            if http_peer_owner is not None:
                                current["fixtures"]["http"] = http_peer_owner.close()
                            if event_peer_owner is not None:
                                current["fixtures"]["events"] = event_peer_owner.close()
                            os.kill(owner.process.pid, signal.SIGTERM)
                            until = time.monotonic() + 7
                            while not owner.exited() and time.monotonic() < until:
                                time.sleep(0.02)
                            owner.finish(time.monotonic() + 5)
                            reaped = True
                            output.finish()
                            current.update(state="stopped", reaped=True, dataRetained=True,
                                cleanShutdown=owner.process.returncode == 0 and output.clean_stop
                                    and (http_peer_owner is None or http_peer_owner.failure is None)
                                    and (event_peer_owner is None or event_peer_owner.failure is None))
                            if current["cleanShutdown"]:
                                current["reapedAt"] = {
                                    "monotonic": time.monotonic_ns(), "wall": time.time_ns(),
                                    "clockLeaseSeconds": node_config.get("supplyChain", {}).get("clockLeaseSeconds", 5),
                                }
                            if output.provider_shutdown is not None:
                                current["providerShutdown"] = output.provider_shutdown
                            if output.metrics is not None:
                                current["metrics"] = output.metrics
                            state.atomic(root, "lifecycle.json", current)
                            result = current
                        else:
                            result = current
                        try:
                            connection.sendall(encode(result))
                        except (BrokenPipeError, ConnectionResetError, socket.timeout):
                            # Keep a committed down disposition in the durable
                            # record even when its original response is lost.
                            pass
                        if stopping:
                            break
            return 0
        except BaseException as error:
            current["failure"] = (error.code if isinstance(error, DevError)
                                  else str(error) if isinstance(error, InstallError) else type(error).__name__)
            # Persist the failure code and, after draining, its public startup
            # stages. Raw node logs stay in the live supervisor only.
            state.atomic(root, "lifecycle.json", {**current, "state": "failed", "cleanup": "pending"})
            return 1
        finally:
            try:
                if http_peer_owner is not None:
                    current["fixtures"]["http"] = http_peer_owner.close()
                if event_peer_owner is not None:
                    current["fixtures"]["events"] = event_peer_owner.close()
                owner.finish(time.monotonic() + 5)
                reaped = True
                if output:
                    output.finish()
                    if current["state"] == "starting":
                        failure = output.startup_failure()
                        if failure is not None:
                            current["startupFailure"] = failure
            finally:
                owner.close()
                selector.close()
                server.close()
                selected_socket.unlink(missing_ok=True)
                if not reaped:
                    state.atomic(root, "lifecycle.json", {**current, "state": "uncertain", "cleanup": "unconfirmed"})
                elif current["state"] != "stopped":
                    state.atomic(root, "lifecycle.json", {**current, "state": "stopped", "reaped": True,
                        "cleanShutdown": False, "failure": current.get("failure", "node-or-supervisor-failed"), "dataRetained": True})
