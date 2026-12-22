"""Short foreground conversation on the verified Linux or WSL helper.

One child, one selected workspace and one request in flight. Its lifetime is
the interactive command. Each RPC still has its own identity, checks, lock,
deadline and durable outcome. A lost transport can never replay a request.
"""
from __future__ import annotations

from contextlib import contextmanager
import subprocess
import threading
import time

from tools import build_process
from tools.build_process_signals import owned_cancellation
from . import process, protocol
from .common import DevError, decode, encode, require, work_units

MAXIMUM = 4 * 1024 * 1024
MAX_CALLS = 32
OPERATIONS = frozenset(("hello", "status", "up", "down", "deploy", "invoke", "test", "prepare-test"))
READY = b"LSF1"
LEGACY = b"LSF0"


def read_exact(source, length):
    data = bytearray()
    while len(data) < length:
        part = source.read(length - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def receive(source, first):
    size = int.from_bytes(first + read_exact(source, 3), "big")
    require(0 < size <= MAXIMUM, "helper-frame-length")
    return decode(read_exact(source, size), MAXIMUM)


def send(destination, raw):
    require(0 < len(raw) <= MAXIMUM, "helper-frame-length")
    view = memoryview(len(raw).to_bytes(4, "big") + raw)
    while view:
        count = destination.write(view)
        if not count:
            raise EOFError
        view = view[count:]
    destination.flush()


def serve(source, destination, verify, respond):
    destination.write(READY)
    destination.flush()
    workspace = None
    for _ in range(MAX_CALLS):
        first = source.read(1)
        if not first:
            return 0
        request = protocol.validate_request(receive(source, first))
        if workspace is None:
            require(request["operation"] == "hello", "helper-negotiation-required")
            workspace = request["workspace"]
        require(request["workspace"] == workspace and request["operation"] in OPERATIONS,
                "helper-session-scope")
        verify()
        send(destination, encode(respond(request)))
    return 0


class Channel:
    def __init__(self, owner, cancellation):
        self.owner, self.cancellation = owner, cancellation
        self.remaining = MAX_CALLS
        self.waiting = None
        self.failed = False

    def exchange(self, raw, timeout):
        """Keep pipe waits interruptible on both Windows and Linux."""
        pipe = self.owner.process
        result = []
        end = time.monotonic() + timeout

        def transfer():
            try:
                if raw is None:
                    result.append(read_exact(pipe.stdout, len(READY)))
                else:
                    send(pipe.stdin, raw)
                    result.append(receive(pipe.stdout, read_exact(pipe.stdout, 1)))
            except (OSError, EOFError, ValueError, DevError):
                return

        self.waiting = threading.Thread(target=transfer, name="lsf-helper-rpc", daemon=True)
        self.waiting.start()
        self.failed = True
        while self.waiting.is_alive():
            self.cancellation.check()
            delay = end - time.monotonic()
            if delay <= 0:
                raise DevError("owned-process-command-deadline")
            self.waiting.join(min(delay, 0.05))
        if not result:
            raise DevError("backend-helper-exit")
        self.waiting = None
        self.failed = False
        return result[0]

    def call(self, raw, timeout):
        self.remaining -= 1
        return self.exchange(raw, timeout)

    def close(self):
        child = self.owner.process
        if child is None:
            return
        if self.waiting is None:
            child.stdin.close()
            until = time.monotonic() + 2
            while not self.owner.exited() and time.monotonic() < until:
                time.sleep(0.01)
        self.owner.finish(time.monotonic() + 5)
        if self.waiting is not None:
            self.waiting.join(2)
            require(not self.waiting.is_alive(), "workspace-helper-pipe-not-retired")
            child.stdin.close()


@contextmanager
def connect(backend):
    from .backend import command
    from .wsl import verify_workspace
    if backend.config["kind"] == "wsl2":
        verify_workspace(backend.cwd.parent, backend.workspace, backend.config)
    env = process.environment()
    argv = build_process._validate(command(backend.config, mode="session"), backend.cwd, env, 60, MAXIMUM)
    with owned_cancellation() as cancellation:
        owner = build_process._new_owner()
        channel = Channel(owner, cancellation)
        try:
            with cancellation.defer():
                owner.spawn(argv, backend.cwd, env, time.monotonic() + 60, stdin=subprocess.PIPE)
            try:
                banner = channel.exchange(None, 60)
            except DevError:
                raise DevError("helper-identity-or-startup-failed") from None
            require(banner in (READY, LEGACY), "helper-handshake")
            work_units("session-starts", 1, 0)
            if banner == READY:
                # A fresh pipe always starts with its own protocol handshake.
                backend.negotiated = False
                backend.channel = channel
            yield
        finally:
            backend.channel = None
            with cancellation.defer():
                try:
                    channel.close()
                except BaseException:
                    raise DevError("workspace-session-cleanup-unconfirmed", uncertain=True) from None
                finally:
                    owner.close()
