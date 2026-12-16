"""No network, package manager, compiler, container, or implicit service start."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys

from . import checks, files, lifecycle, verify
from .common import InstallError, require
from .configuration import EXTERNAL, LOCAL
from .layout import Layout, node_identity


def location(parser: argparse.ArgumentParser, *, required: bool = True) -> None:
    selection = parser.add_mutually_exclusive_group(required=required)
    selection.add_argument("--system", action="store_true")
    selection.add_argument("--directory", type=Path)


def release_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--release-directory", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--publisher-policy", type=Path, required=True)
    parser.add_argument("--trusted-root", type=Path, required=True)
    parser.add_argument("--verifier", type=Path, default=Path("/usr/bin/gh"))
    parser.add_argument("--allow-candidate", action="store_true", help="explicit CI/evaluation identity, never a release")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    verification = commands.add_parser("verify", help="authenticate a release and optionally compare an installation")
    release_arguments(verification)
    location(verification, required=False)
    install = commands.add_parser("install", help="stage and validate; start/enable only when explicitly requested")
    location(install)
    release_arguments(install)
    install.add_argument("--profile", choices=(LOCAL, EXTERNAL), required=True)
    install.add_argument("--trust-policy", type=Path)
    install.add_argument("--port", type=int, default=50051)
    install.add_argument("--acknowledge-experimental", action="store_true")
    install.add_argument("--start", action="store_true")
    install.add_argument("--enable", action="store_true")
    install.add_argument("--upgrade", action="store_true")
    install.add_argument("--approve-compiler-sha256")
    install.add_argument("--expect-transition-sha256", help="require the comparison from verify on this installation")
    install.add_argument("--resume", action="store_true")
    for name in ("preflight", "readiness", "status", "remove"):
        command = commands.add_parser(name)
        location(command)
        if name == "preflight":
            command.add_argument("--candidate-version")
            command.add_argument("--retained-state", action="store_true")
    state = commands.add_parser("prepare-state-roots", help="prepare private roots for explicit first state initialization")
    location(state)
    purge = commands.add_parser("purge", help="separate destructive action after removal")
    location(purge)
    purge.add_argument("--confirm-installation", required=True)
    run = commands.add_parser("run-local", help="replace this process with the foreground non-root node")
    run.add_argument("--directory", type=Path, required=True)
    run.add_argument("--original-after-refused-upgrade", action="store_true",
                     help="run the still-selected release after a refused retained-state preflight")
    return result


def dispatch(arguments: argparse.Namespace) -> dict:
    require(sys.platform == "linux", "native-installer-requires-linux")
    if arguments.command in {"verify", "install"}:
        trust = verify.PublisherTrust(arguments.publisher_policy, arguments.trusted_root,
                                      arguments.verifier, arguments.allow_candidate)
    if arguments.command == "verify":
        with verify.release(arguments.release_directory, arguments.version, trust) as release:
            result = {"schemaVersion": "latent.native-verification.v1", "publisherIdentitySha256": release.publisher,
                      "version": release.metadata["version"], "sourceCommit": release.metadata["sourceCommit"],
                      "archiveSha256": release.metadata["archive"]["sha256"], "authentication": release.authentication}
            if arguments.system or arguments.directory is not None:
                layout = Layout.server() if arguments.system else Layout.local(arguments.directory)
                result["transition"] = lifecycle.review(layout, release)
            return result
    layout = Layout.server() if getattr(arguments, "system", False) else Layout.local(arguments.directory)
    if arguments.command == "install":
        with verify.release(arguments.release_directory, arguments.version, trust) as release:
            return lifecycle.install(layout, release, profile=arguments.profile, policy=arguments.trust_policy,
                                     port=arguments.port, start=arguments.start, enable=arguments.enable,
                                     upgrade=arguments.upgrade, resume=arguments.resume,
                                     acknowledge=arguments.acknowledge_experimental,
                                     approved_compiler=arguments.approve_compiler_sha256,
                                     expected_transition=arguments.expect_transition_sha256)
    if arguments.command == "preflight":
        return checks.preflight(layout, arguments.candidate_version, retained_state=arguments.retained_state)
    if arguments.command == "readiness":
        return checks.readiness(layout)
    if arguments.command == "prepare-state-roots":
        return lifecycle.prepare_state_roots(layout)
    if arguments.command == "run-local":
        identity = node_identity(layout)
        with ExitStack() as stack:
            stack.enter_context(files.lock(layout.prefix / "install.lock"))
            running = stack.enter_context(files.lock(layout.prefix / "run.lock", timeout=0))
            lifecycle.require_local_start(layout, identity,
                                          original_after_refused_upgrade=arguments.original_after_refused_upgrade)
            checks.preflight(layout)
            executable = str(checks.current(layout) / "bin" / "latentd")
            os.set_inheritable(running, True)
            os.chdir(layout.data)
            os.execve(executable, [executable, "serve", "--config", str(layout.node)],
                      {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if arguments.command == "status":
        node_identity(layout)
        with files.lock(layout.prefix / "install.lock"):
            state = lifecycle.read_state(layout)
            require(state is not None, "installation-state-required")
            return {key: state[key] for key in ("schemaVersion", "installationId", "profile", "status", "currentVersion")}
    return lifecycle.remove(layout, purge=arguments.confirm_installation if arguments.command == "purge" else None)


def main() -> int:
    os.umask(0o077)
    arguments = parser().parse_args()
    try:
        result = dispatch(arguments)
    except InstallError as error:
        print(json.dumps({"schemaVersion": "latent.native-error.v1", "diagnostic": str(error)}), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError, EOFError):
        print('{"schemaVersion":"latent.native-error.v1","diagnostic":"native-installation-failed-check-protected-paths-and-local-prerequisites"}', file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0
