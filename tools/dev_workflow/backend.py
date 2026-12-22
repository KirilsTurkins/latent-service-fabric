"""Explicit transport adapters; requests never become a remote shell program."""
from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import re
import shlex
import sys

from . import paths, process, protocol
from .common import DevError, MAX_SNAPSHOT, decode, digest, encode, members, require, sha, work_units

HELPER = "/opt/latent-dev/helper.pyz"
GUEST_PYTHON = "/usr/local/bin/python3.13"
EXEC_HELPER = """import hashlib,os,pathlib,stat,sys
p,expected=sys.argv[1:3]
def verified():
    parts=pathlib.PurePosixPath(p).parts
    assert parts[0]=='/' and '..' not in parts
    d=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    for part in parts[1:-1]:
        n=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=d)
        os.close(d); d=n; s=os.fstat(d)
        assert s.st_uid in (0,os.geteuid()) and (s.st_mode&18==0 or s.st_uid==0 and s.st_mode&stat.S_ISVTX)
    f=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW,dir_fd=d); os.close(d); s=os.fstat(f)
    assert stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size<=16777216
    assert s.st_uid in (0,os.geteuid()) and s.st_mode&18==0
    with os.fdopen(os.dup(f),'rb') as stream:
        assert 'sha256:'+hashlib.file_digest(stream,'sha256').hexdigest()==expected
    return f
try:
    f=verified()
except (AssertionError,OSError,ValueError):
    sys.exit(126)
def check():
    n=verified()
    try:
        assert os.path.samestat(os.fstat(f),os.fstat(n))
    finally:
        os.close(n)
sys.path.insert(0,'/proc/self/fd/'+str(f)); sys.argv=[p,*sys.argv[3:]]
from tools.dev_workflow import helper
if sys.argv[1:]==['session']:
    if not hasattr(helper,'conversation'):
        sys.stdout.buffer.write(b'LSF0')
        sys.exit(0)
    raise SystemExit(helper.conversation(check))
raise SystemExit(helper.main())
"""


def guest_command(python: str, helper: str, expected: str, mode: str) -> list[str]:
    require(mode in {"rpc", "session", "create-user", "user-status", "remove-user"}, "helper-mode")
    # The selected Python may belong to an immutable delivered compiler inventory.
    # Isolation does not suppress bytecode; keep every helper mode read-only.
    return [python, "-I", "-B", "-c", EXEC_HELPER, helper, sha(expected), mode]


def ssh_path(value: str) -> str:
    """Quote one literal file for the OpenSSH configuration parser, even with spaces."""
    name = paths.absolute(Path(value)).as_posix()
    require(not any(char in name for char in ('"', "\\", "%", "${"))
            and not any(ord(char) < 32 for char in name), "ssh-path-must-be-literal")
    return '"' + name + '"'


def validate(value: dict) -> dict:
    members(value, {"kind", "helperSha256"}, {"distribution", "user", "python", "helper", "host", "port",
                                           "identityFile", "knownHosts", "ssh"})
    sha(value["helperSha256"])
    kind = value["kind"]
    require(kind in {"linux", "wsl2", "ssh"}, "unsupported-backend")
    if kind == "wsl2":
        require(set(value) == {"kind", "helperSha256", "distribution", "user"}, "wsl-backend-fields")
        require(re.fullmatch(r"LSF-Dev-[a-f0-9]{16}", value["distribution"])
                and re.fullmatch(r"lsfd-[a-f0-9]{12}", value["user"]), "unowned-wsl-target")
    elif kind == "linux":
        require(set(value) == {"kind", "helperSha256", "python", "helper"}, "linux-backend-fields")
        for key in ("python", "helper"):
            paths.absolute(Path(value[key]))
    else:
        require(set(value) == {"kind", "helperSha256", "host", "port", "user", "identityFile", "knownHosts", "ssh"},
                "ssh-backend-fields")
        require(isinstance(value["host"], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,200}", value["host"]),
                "ssh-host-must-be-explicit")
        require(isinstance(value["user"], str) and re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", value["user"]), "ssh-user")
        require(type(value["port"]) is int and 1 <= value["port"] <= 65535, "ssh-port")
        paths.absolute(Path(value["ssh"]))
        for key in ("identityFile", "knownHosts"):
            ssh_path(value[key])
    return value


def wsl_executable() -> str:
    require(os.name == "nt", "wsl-requires-windows")
    path = Path(os.environ["SystemRoot"]) / "System32/wsl.exe"
    require(path.is_file(), "wsl-not-installed-follow-windows-prerequisites")
    return str(path)


def command(config: dict, *, mode="rpc") -> list[str]:
    validate(config)
    # SSH transmits only this constant remote command. Untrusted data stays on stdin.
    require(mode == "rpc" or mode == "session" and config["kind"] in ("linux", "wsl2"), "helper-transport")
    guest = guest_command(GUEST_PYTHON, HELPER, config["helperSha256"], mode)
    if config["kind"] == "wsl2":
        return [wsl_executable(), "--distribution", config["distribution"], "--user", config["user"], "--exec", *guest]
    if config["kind"] == "linux":
        require(sys.platform == "linux", "direct-backend-requires-linux")
        return guest_command(config["python"], config["helper"], config["helperSha256"], mode)
    return [config["ssh"], "-F", "NUL" if os.name == "nt" else "/dev/null", "-T", "-a",
            "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "IdentitiesOnly=yes",
            "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
            "-o", "ProxyCommand=none", "-o", "ConnectTimeout=10", "-o", "ConnectionAttempts=1",
            "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2", "-o", "ControlMaster=no",
            "-o", "ControlPath=none", "-o", "UserKnownHostsFile=" + ssh_path(config["knownHosts"]),
            "-o", "GlobalKnownHostsFile=" + ("NUL" if os.name == "nt" else "/dev/null"),
            # -i drops a missing path and OpenSSH then tries its default identities.
            "-o", "IdentityAgent=none", "-o", "PreferredAuthentications=publickey",
            "-o", "IdentityFile=" + ssh_path(config["identityFile"]), "-p", str(config["port"]),
            config["user"] + "@" + config["host"], " ".join(shlex.quote(part) for part in guest)]


class Backend:
    def __init__(self, config: dict, workspace: str, cwd: Path):
        self.config, self.workspace, self.cwd = validate(config), workspace, cwd
        self.negotiated = False
        self.channel = None

    def call(self, operation: str, arguments: dict, *, timeout: int = 60, check=None) -> dict:
        if self.config["kind"] == "wsl2":
            from .wsl import verify_workspace
            verify_workspace(self.cwd.parent, self.workspace, self.config)
        if operation != "hello" and not self.negotiated:
            self.features = protocol.negotiate(self.call("hello", {}))["features"]
            self.negotiated = True
        if operation in protocol.OPTIONAL:
            require(operation in getattr(self, "features", ()), "update-backend-to-use-this-operation")
        request = protocol.request(operation, self.workspace, arguments)
        try:
            raw = encode(request)
            if self.channel is not None and check is None:
                from .helper_channel import OPERATIONS, MAXIMUM
                if (operation in OPERATIONS and not self.channel.failed and self.channel.remaining
                        and len(raw) <= MAXIMUM):
                    result = protocol.result(self.channel.call(raw, timeout), request)
                    work_units("framed-requests", 1, len(raw))
                    return result
            with ExitStack() as held:
                if self.config["kind"] == "ssh":
                    for key in ("identityFile", "knownHosts"):
                        path = Path(self.config[key])
                        try:
                            held.enter_context(paths.opened(path.parent, path.name))
                        except (DevError, OSError):
                            raise DevError("ssh-identity-or-host-file-unavailable") from None
                env = process.environment()
                if self.config["kind"] == "ssh" and sys.platform == "win32":
                    # Windows OpenSSH exits before reading even -F NUL without ProgramData.
                    # Use the private controller directory, never ambient system configuration.
                    env["ProgramData"] = str(self.cwd)
                completed = process.run(command(self.config), self.cwd, timeout=timeout, env=env,
                                        stdin=raw, maximum=4 * 1024 * 1024, check=check,
                                        graceful=12 if operation == "build" else 0)
            require(completed.returncode != 126, "helper-identity-mismatch-before-execution")
            require(completed.returncode == 0, "backend-helper-exit")
            result = protocol.result(decode(completed.stdout, 4 * 1024 * 1024), request)
            work_units("standalone-requests", 1, len(raw))
            return result
        except (DevError, OSError) as error:
            if isinstance(error, DevError) and error.code not in {"backend-helper-exit", "owned-process-failed",
                    "owned-process-command-deadline", "owned-process-command-output-limit"}:
                raise
            raise DevError("backend-transport-lost-status-required", uncertain=operation not in
                           {"hello", "doctor", "status", "logs", "recover", "preflight", "executable-approval-request"}) from None
